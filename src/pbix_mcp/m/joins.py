"""Joins as Power Query evaluates them locally (pivot-studio #105, covid batch, audit J): Table.NestedJoin and
Table.Join with JoinKind.* and JoinAlgorithm.*, Table.ExpandTableColumn (with Power Query's rewrite of an expansion
straight over a nested join into a flat join), Table.RemoveRowsWithErrors and Table.SelectRowsWithErrors.

Key equality is value equality (null equals null, 1 equals 1.0, 1 isn't "1", text is case-sensitive, NaN equals
nothing). Rule ids (J1-J24) are the audit's; each comment says what the engine does, never how its code reads.
"""
from __future__ import annotations

from typing import Any, Callable, Optional

from . import ast
from .table_ops import (SortedTable, _as_table, _bucket, _cast, _error, _expand_cell, _expand_record_column,
                        _is_number, _kind_name, _refs, carry_keys, lax_compare, normalized, sort_order, table_keys,
                        translates, unordered)
from .tables import row_record
from .values import (ANY, CellError, ErrorRow, Function, LazyTable, MError, MType, ReadErrorRow, Record, Table, force,
                     keep_row)

# J2: JoinKind's M numbers (LeftSemi and RightSemi exported too).
INNER, LEFT_OUTER, RIGHT_OUTER, FULL_OUTER, LEFT_ANTI, RIGHT_ANTI, LEFT_SEMI, RIGHT_SEMI = range(8)
# J12: JoinAlgorithm's.
DYNAMIC, PAIRWISE_HASH, SORT_MERGE, LEFT_HASH, RIGHT_HASH, LEFT_INDEX, RIGHT_INDEX = range(7)
_INDEX_BATCH = 25                                  # J12: an index join asks the other side for 25 keys at a time

_LEFT_NULLABLE = (RIGHT_OUTER, FULL_OUTER, RIGHT_ANTI, RIGHT_SEMI)     # J14: table1's columns can be null
_RIGHT_NULLABLE = (LEFT_OUTER, FULL_OUTER, LEFT_ANTI, LEFT_SEMI)      # J14: table2's columns can be null
_SCALAR = ("null", "logical", "number", "text", "date", "datetime", "datetimezone", "time", "duration")


def _equal(a: Any, b: Any) -> bool:
    from .evaluate import _equal as equal
    return equal(a, b)


# --- arguments --------------------------------------------------------------------------------------------------------

def _enum(value: Any, size: int, message: str, default: int) -> int:
    """J3/J12: null is the default; a number equal (by value) to one of the enum's is it; else ``message``."""
    value = force(value)
    if value is None:
        return default
    if not _is_number(value):
        raise _cast(value, "Number")
    for n in range(size):
        if value == n:
            return n
    raise _error(message, value)


def _join_kind(value: Any, default: int) -> int:
    return _enum(value, 8, "The specified join kind isn't valid.", default)


def _key_columns(table: Table, key: Any) -> list[int]:
    """J4: a text or a list of texts (a lone value is a one-item list); each a column of ``table``; repeats allowed."""
    return [table.index(name) for name in _key_names(key)]


def _key_names(key: Any) -> list[str]:
    key = force(key)
    out = []
    for item in key if isinstance(key, list) else [key]:
        item = force(item)
        if not isinstance(item, str):
            raise _cast(item, "Text")
        out.append(item)
    return out


def _comparers(value: Any, count: int) -> Optional[list[Any]]:
    """J10: null is none; a list's first ``count`` items (a null item, or a short list, is the default) must be
    functions. Any list at all makes local evaluation fail when the rows are read (``_refuse``)."""
    value = force(value)
    if value is None:
        return None
    if not isinstance(value, list):
        raise _cast(value, "List")
    for item in value[:count]:
        item = force(item)
        if item is not None and not isinstance(item, Function):
            raise _cast(item, "Function")
    return value


def _refuse(comparers: Optional[list[Any]]) -> None:
    if comparers is not None:                     # J10: only a folding source or a Table.View handler takes them
        raise _error("Local evaluation of Table.Join or Table.NestedJoin with key equality comparers is not "
                     "supported.")


# --- the flat join (J9, J12) ------------------------------------------------------------------------------------------

def _row(rows: list[list[Any]], i: int) -> list[Any]:
    row = rows[i]
    if isinstance(row, ErrorRow):                 # reading a row that is an error fails the join there
        raise row.error
    return row


def _keyer(rows: list[list[Any]], cols: list[int]) -> Callable[[int], list[Any]]:
    def key(i: int) -> list[Any]:
        row = _row(rows, i)                       # the row is read even with no key columns (review 2026-12-01, A-N8)
        return [force(row[j]) for j in cols]
    return key


class _Group:
    __slots__ = ("left", "right", "left_seen", "right_seen")

    def __init__(self) -> None:
        self.left: list[int] = []
        self.right: list[int] = []
        self.left_seen = self.right_seen = False


class _Groups:
    """Rows grouped by key with value equality, groups in first-seen order."""

    def __init__(self) -> None:
        self._buckets: dict[tuple, list[tuple[list[Any], _Group]]] = {}
        self.order: list[_Group] = []

    def find(self, key: list[Any], add: bool) -> Optional[_Group]:
        bucket = self._buckets.setdefault(tuple(_bucket(v) for v in key), [])
        for other, group in bucket:
            if all(_equal(a, b) for a, b in zip(key, other)):
                return group
        if not add:
            return None
        group = _Group()
        bucket.append((key, group))
        self.order.append(group)
        return group


Pairs = list[tuple[Optional[int], Optional[int]]]


def _hash_join(nl: int, nr: int, lkey: Callable, rkey: Callable, kind: int, read_left: bool = True,
               read_right: bool = True) -> Pairs:
    """J9: the prologue reads a left row then a right row (only the sides asked for) into first-seen key groups
    until a side ends; then each group's left rows by its right rows, the unfinished side streamed against the
    groups, and the outer rows of groups never matched last."""
    groups = _Groups()
    li = ri = 0
    l_open = r_open = True
    l_read: Optional[bool] = False if read_left else None
    r_read: Optional[bool] = False if read_right else None
    while l_open and r_open:
        if read_left:
            if li < nl:
                g = groups.find(lkey(li), True)
                assert g is not None
                g.left.append(li)
                g.left_seen = True
                li += 1
                l_read = True
            else:
                l_open = False
        if not read_right:
            continue
        if ri < nr:                                # read even when the left side just ended this round
            g = groups.find(rkey(ri), True)
            assert g is not None
            g.right.append(ri)
            g.right_seen = True
            ri += 1
            r_read = True
        else:
            r_open = False
    left_outer, right_outer = kind in (LEFT_OUTER, FULL_OUTER), kind in (RIGHT_OUTER, FULL_OUTER)
    side: Optional[str]
    if (l_read is False and not right_outer) or (r_read is False and not left_outer) or (l_open and r_open):
        side = None
    elif l_open:
        side = "L"
    else:
        side = "R"
    right_null = left_outer and side == "L"
    left_null = right_outer and side == "R"
    out: Pairs = []
    for g in groups.order:
        for a in (g.left or ([None] if left_null else [])):
            for b in (g.right or ([None] if right_null else [])):
                out.append((a, b))
    if side == "L":
        for i in range(li, nl):
            g = groups.find(lkey(i), False)
            if g is not None:
                g.left_seen = True
            if g is not None and g.right:
                out.extend((i, b) for b in g.right)
            elif left_outer:
                out.append((i, None))
    elif side == "R":
        for i in range(ri, nr):
            g = groups.find(rkey(i), False)
            if g is not None:
                g.right_seen = True
            if g is not None and g.left:
                out.extend((a, i) for a in g.left)
            elif right_outer:
                out.append((None, i))
    if left_outer and side != "L":
        for g in groups.order:
            if not g.right_seen:
                out.extend((a, None) for a in g.left)
    if right_outer and side != "R":
        for g in groups.order:
            if not g.left_seen:
                out.extend((None, b) for b in g.right)
    return out


def _anti_semi(nl: int, nr: int, lkey: Callable, rkey: Callable, kind: int) -> Pairs:
    """J9: every key of the other side first, then the selecting side in its own order, kept when its key is
    (semi) or isn't (anti) among them."""
    left = kind in (LEFT_ANTI, LEFT_SEMI)
    semi = kind in (LEFT_SEMI, RIGHT_SEMI)
    other = _Groups()
    for i in range(nr if left else nl):
        other.find((rkey if left else lkey)(i), True)
    out: Pairs = []
    for i in range(nl if left else nr):
        found = other.find((lkey if left else rkey)(i), False) is not None
        if found == semi:
            out.append((i, None) if left else (None, i))
    return out


def _strict_compare(a: Any, b: Any) -> int:
    """J30: SortMerge compares keys strictly: two values of different kinds (null against a value too), or a list,
    record, table or function, fail as the ``<`` operator does; values of one kind compare as a sort does."""
    from .values import kind_of
    ka, kb = kind_of(a), kind_of(b)
    if ka != kb or ka in ("list", "record", "table", "function", "type"):
        raise _error(f"We cannot apply operator < to types {_kind_name(ka)} and {_kind_name(kb)}.",
                     Record.of({"Operator": "<", "Left": a, "Right": b}))
    return lax_compare(a, b)


def _sort_merge(nl: int, nr: int, lkey: Callable, rkey: Callable, kind: int) -> Pairs:
    """J12 SortMerge: both sides are taken as sorted by key; runs of equal keys (by the sort's comparison) are
    joined as a pairwise hash inner join; a lower run is outer (kept with nulls) or dropped."""
    left_outer, right_outer = kind in (LEFT_OUTER, FULL_OUTER), kind in (RIGHT_OUTER, FULL_OUTER)

    def compare(a: list[Any], b: list[Any]) -> int:
        for x, y in zip(a, b):
            c = _strict_compare(x, y)
            if c:
                return c
        return 0

    def run(n: int, key: Callable, at: int) -> tuple[Optional[list[Any]], list[int], int]:
        if at >= n:
            return None, [], at
        first = key(at)
        rows = [at]
        at += 1
        while at < n and compare(key(at), first) == 0:
            rows.append(at)
            at += 1
        return first, rows, at

    out: Pairs = []
    k1, run1, li = run(nl, lkey, 0)
    k2, run2, ri = run(nr, rkey, 0)
    while (k1 is not None or right_outer) and (k2 is not None or left_outer) and (k1 is not None or k2 is not None):
        c = 1 if k1 is None else -1 if k2 is None else compare(k1, k2)
        if c == 0:
            pairs = _hash_join(len(run1), len(run2), lambda i: lkey(run1[i]), lambda i: rkey(run2[i]), INNER)
            out.extend((run1[a], run2[b]) for a, b in pairs)          # type: ignore[index]
            k1, run1, li = run(nl, lkey, li)
            k2, run2, ri = run(nr, rkey, ri)
        elif c < 0:
            if left_outer:
                out.extend((a, None) for a in run1)
            k1, run1, li = run(nl, lkey, li)
        else:
            if right_outer:
                out.extend((None, b) for b in run2)
            k2, run2, ri = run(nr, rkey, ri)
    return out


def _index_join(nl: int, nr: int, lkey: Callable, rkey: Callable, kind: int, index_left: bool) -> Pairs:
    """J12 LeftIndex/RightIndex: the index side read whole into key groups; then, 25 keys at a time in first-seen
    order, those keys' rows pairwise-hash joined with the other side's rows whose key is one of them (the other
    side re-read per batch)."""
    groups = _Groups()
    keys: list[tuple[list[Any], _Group]] = []     # each group kept, not found again: a NaN key never finds itself
    for i in range(nl if index_left else nr):     # (its own group, matching nothing; review 2026-12-01, A-S1)
        key = (lkey if index_left else rkey)(i)
        g = groups.find(key, True)
        assert g is not None
        if not g.left:
            keys.append((key, g))
        g.left.append(i)
    out: Pairs = []
    for start in range(0, len(keys), _INDEX_BATCH):
        batch = [k for k, _ in keys[start:start + _INDEX_BATCH]]
        buffered = [i for _, g in keys[start:start + _INDEX_BATCH] for i in g.left]
        other_key = rkey if index_left else lkey
        others = [i for i in range(nr if index_left else nl)
                  if any(all(_equal(a, b) for a, b in zip(other_key(i), k)) for k in batch)]
        if index_left:
            pairs = _hash_join(len(buffered), len(others), lambda i: lkey(buffered[i]), lambda i: rkey(others[i]), kind)
            out.extend((None if a is None else buffered[a], None if b is None else others[b]) for a, b in pairs)
        else:
            pairs = _hash_join(len(others), len(buffered), lambda i: lkey(others[i]), lambda i: rkey(buffered[i]), kind)
            out.extend((None if a is None else others[a], None if b is None else buffered[b]) for a, b in pairs)
    return out


def _flat(left: Table, lcols: list[int], right: Table, rcols: list[int], kind: int, algorithm: int = DYNAMIC) -> Pairs:
    lrows, rrows = left.rows, right.rows
    lkey, rkey = _keyer(lrows, lcols), _keyer(rrows, rcols)
    nl, nr = len(lrows), len(rrows)
    if kind >= LEFT_ANTI:                          # only Dynamic takes these (J12)
        return _anti_semi(nl, nr, lkey, rkey, kind)
    if algorithm == SORT_MERGE:
        return _sort_merge(nl, nr, lkey, rkey, kind)
    if algorithm in (LEFT_INDEX, RIGHT_INDEX):
        return _index_join(nl, nr, lkey, rkey, kind, algorithm == LEFT_INDEX)
    return _hash_join(nl, nr, lkey, rkey, kind, algorithm != RIGHT_HASH, algorithm != LEFT_HASH)


def _flat_types(left: Table, right_types: list[MType], kind: int) -> list[MType]:
    """J14: the flat join's types: table1's nullable when a row can lack it, table2's likewise."""
    lt = [t.with_nullable() if kind in _LEFT_NULLABLE else t for t in left.types]
    rt = [t.with_nullable() if kind in _RIGHT_NULLABLE else t for t in right_types]
    return lt + rt


def _flat_row(left: Table, a: Optional[int], right: Table, rcols: list[Optional[int]], b: Optional[int]) -> list[Any]:
    lcells = [None] * len(left.columns) if a is None else list(left.rows[a])
    rrow = None if b is None else right.rows[b]
    return lcells + [None if rrow is None or j is None else rrow[j] for j in rcols]


# --- Table.NestedJoin (J1-J11) ----------------------------------------------------------------------------------------

class _Right:
    """J11: table2 given as a function is invoked (no arguments) when its rows are first needed; its key columns
    are checked then (``cols``). The query's own holder (the group join, J14, the type) invokes it once and keeps the
    table, with no re-entry guard (J28); a LeftOuter read makes a holder of its own each time (J27), which calls a
    re-entrant read a cyclic reference."""

    def __init__(self, value: Any, names: list[str], guard: bool = False):
        self.value, self.names, self.guard = value, names, guard
        self.table: Optional[Table] = value if isinstance(value, Table) else None
        self.busy = False

    def current(self) -> Any:
        """What a query rewritten from this one is given: the table once invoked, else still the function."""
        return self.value if self.table is None else self.table

    def get(self) -> Table:
        if self.table is None:
            if self.busy and self.guard:
                raise _error("A cyclic reference was encountered during evaluation.")
            self.busy = True
            try:
                t = _as_table(self.value.invoke([]))
            finally:
                self.busy = False
            self.table = t
        return self.table

    def cols(self) -> list[int]:
        t = self.get()
        return [t.index(n) for n in self.names]


def _primary_key(keys: list[tuple[list[int], bool]]) -> Optional[list[int]]:
    """J26: the table's primary key, else its first key, else none."""
    for cols, primary in keys:
        if primary:
            return cols
    return keys[0][0] if keys else None


class NestedJoinTable(LazyTable):
    """A Table.NestedJoin result: a Table.ExpandTableColumn of its new column straight over it is a flat join (J14);
    a Table.SelectRows or Table.Sort straight over it may run below it (J25, J29)."""

    def __init__(self, left: Table, lcols: list[int], right: Any, names: list[str], kind: int, name: str,
                 comparers: Optional[list[Any]]):
        self.left, self.lcols, self.kind, self.name, self.comparers = left, lcols, kind, name, comparers
        self.names = names
        self.right = _Right(right, names)
        super().__init__(self._read, lambda: [*left.columns, name], self._types)
        if kind in (INNER, LEFT_OUTER, LEFT_SEMI):             # J5: table1's keys survive these kinds
            self.table_keys = lambda: table_keys(left)

    @property
    def rows(self) -> list[list[Any]]:  # type: ignore[override]
        if self.kind == LEFT_OUTER:                            # J27: every read is a fresh enumeration
            return self._read().rows
        return self._get().rows

    def _nested_type(self) -> MType:
        t = self.right.get()
        return MType("table", False, None, tuple(zip(t.columns, t.types)))

    def _row(self) -> dict:
        """The joined row's type, as the query builder normalises a function over it with (QEB 44-58)."""
        from .table_ops import cheap_row
        return cheap_row(self.left, {self.name: MType("table")})   # table2 isn't called for its type (J11, J27)

    def _types(self) -> list[MType]:                # J5: table1's types unchanged, the new column table2's type
        return [*self.left.types, self._nested_type()]

    def row_count_unread(self) -> Optional[int]:
        """J5: a LeftOuter's row count is table1's, known without reading a row."""
        return len(self.left.rows) if self.kind == LEFT_OUTER else None

    def _again(self, left: Table) -> "NestedJoinTable":
        return NestedJoinTable(left, self.lcols, self.right.current(), self.names, self.kind, self.name,
                               self.comparers)

    def select_rows_below(self, condition: Function) -> Optional[Table]:
        """J25: over Inner, LeftOuter, LeftAnti and LeftSemi, the condition's leading conjuncts (split breadth-first
        on ``and``) that read only table1's columns filter table1 below the join; the rest filter above it."""
        if self.kind not in (INNER, LEFT_OUTER, LEFT_ANTI, LEFT_SEMI):
            return None
        parts = _split(condition, self.left.columns, row=self._row())
        if parts is None or not parts[0]:
            return None
        before, after = parts
        from .table_ops import _select_rows
        joined: Table = self._again(_select_rows(self.left, condition.rebody(_and(before))))  # type: ignore[attr-defined]
        return _select_rows(joined, condition.rebody(_and(after))) if after else joined  # type: ignore[attr-defined]

    def add_column_below(self, name: str, generator: Function, column_type: Any) -> Optional[Table]:
        """J31: a translatable generator reading only table1's columns is added to table1 below the join (the new
        column then a table1 column the group join reads, J8d), the columns put back in place; one that is exactly
        the nested column is a second nested join of the same join under the new name."""
        from .tables import _add_column
        node = generator.node
        if node is None or len(node.parameters) != 1 or translates(generator, self._row()) is None:
            return None
        param, body, w = node.parameters[0].name, node.body, len(self.left.columns)
        if _reads_only(body, param, self.left.columns):
            return _reorder(self._again(_add_column(self.left, name, generator, column_type)), [*range(w), w + 1, w])
        if isinstance(body, ast.FieldAccess) and not body.optional and body.name == self.name and (
                body.target is None or isinstance(body.target, ast.Identifier) and body.target.name == param):
            return NestedJoinTable(self, self.lcols, self.right.current(), self.names, self.kind, name, self.comparers)
        return None

    def sort_below(self, criteria: Any, order: list[tuple[Any, bool]]) -> Optional[Table]:
        """J29: a LeftOuter sorted only by table1's columns is table1 sorted, then joined."""
        if self.kind != LEFT_OUTER:
            return None
        for key, _ in order:
            if isinstance(key, int):
                if key >= len(self.left.columns):
                    return None
            elif isinstance(key, tuple) or _split(key, self.left.columns, whole=True, row=self._row()) is None \
                    or _split(key, self.left.columns, whole=True) is None:   # the key runs as written below
                return None
        return self._again(SortedTable(self.left, criteria, order))

    def _read(self) -> Table:
        _refuse(self.comparers)
        return self._index_rows() if self.kind == LEFT_OUTER else self._group_rows()

    def _index_rows(self) -> Table:
        """J7: one row per table1 row in its order; its key cells read now; the nested table is table2's rows whose
        keys equal it, in table2's order, read (and failing) only when it is read; no match is an empty table."""
        left = self.left
        right = _Right(self.right.current(), self.names, guard=True)       # J27: this read's own
        rows = []
        for i in range(len(left.rows)):
            try:                                   # J7: the row and its key cells are read when this row is read
                row = _row(left.rows, i)
                key = [force(row[j]) for j in self.lcols]
            except MError as e:
                rows.append(ReadErrorRow(e, len(left.columns) + 1))
                continue
            rows.append([*row, _matches(right, key)])
        return Table([*left.columns, self.name], rows, [ANY] * (len(left.columns) + 1))

    def _group_rows(self) -> Table:
        """J8: the flat join (J9) grouped (Global, first seen) by table1's identity -- its primary or first key
        (J26), else a row index -- and every scalar-typed table1 column (J8d; type any is not scalar); table2's
        unmatched rows share the all-null group (J8b); a table1 row whose flat row has no table2 side gets a nested
        table of one all-null row (J8c). Each group takes its first row's table1 cells."""
        left = self.left
        right = self.right.get()
        pairs = _flat(left, self.lcols, right, self.right.cols(), self.kind)
        ident = _primary_key(table_keys(left))
        grouping = [j for j, t in enumerate(left.types) if (ident is not None and j in ident) or t.kind in _SCALAR]
        groups = _Groups()
        found: list[tuple[Optional[int], list[Optional[int]]]] = []
        index: dict[int, int] = {}
        for a, b in pairs:
            cells = [None] * len(grouping) if a is None else [force(left.rows[a][j]) for j in grouping]
            key = cells if ident is not None else [a, *cells]
            g = groups.find(key, True)
            assert g is not None
            if id(g) not in index:
                index[id(g)] = len(found)
                found.append((a, []))
            found[index[id(g)]][1].append(b)
        width = len(right.columns)
        rows = []
        for a, bs in found:
            cells = [None] * len(left.columns) if a is None else list(left.rows[a])
            nested = [[None] * width if b is None else list(right.rows[b]) for b in bs]
            rows.append([*cells, Table(list(right.columns), nested, list(right.types))])
        return Table([*left.columns, self.name], rows, [ANY] * (len(left.columns) + 1))


def _reorder(t: Table, order: list[int]) -> Table:
    """A projection putting ``t``'s column ``order[i]`` at ``i`` (a rewrite putting the columns back), keys too."""
    def read() -> Table:
        return Table([t.columns[i] for i in order], [keep_row(r, [r[i] for i in order]) for r in t.rows],
                     [t.types[i] for i in order])
    out = LazyTable(read, lambda: [t.columns[i] for i in order], lambda: [t.types[i] for i in order])
    out.reorder_of = (t, order)                    # type: ignore[attr-defined]  # an expansion passes through (J34)
    return carry_keys(out, t, [order.index(i) for i in range(len(order))])


def _split(fn: Any, columns: list[str], whole: bool = False,
           row: Optional[dict] = None) -> Optional[tuple[list[Any], list[Any]]]:
    """J25/J29: a one-parameter M function whose body translates (else None), as its breadth-first ``and``
    conjuncts: the leading ones whose every row read is a field of ``columns`` (a whole-row use counts only as
    Table.RowCount's or List.Count's argument), then the rest. ``whole``: None unless every conjunct is before."""
    node = getattr(fn, "node", None)
    if not isinstance(fn, Function) or node is None or len(node.parameters) != 1 or not hasattr(fn, "rebody"):
        return None
    norm = normalized(fn, row)                     # the builder splits the normalized body (MN1-MN19)
    if norm is None or norm.parameters[0].name != node.parameters[0].name:
        return None
    param = norm.parameters[0].name
    if _refs(norm.body, param) is None:            # untranslatable: one opaque whole-row conjunct, never before
        return None
    queue, conjuncts = [norm.body], []
    while queue:
        n = queue.pop(0)
        if isinstance(n, ast.Binary) and n.op == "and":
            queue += [n.left, n.right]
        else:
            conjuncts.append(n)
    before: list[Any] = []
    after: list[Any] = []
    for c in conjuncts:
        (before if not after and _reads_only(c, param, columns) else after).append(c)
    if whole and (after or not before):
        return None
    return before, after


def _function_name(node: Any) -> Any:
    """The library name an invocation calls: a name, or the constant the normalizer compiled it to (MN1)."""
    from .normalize import Const
    if isinstance(node, ast.Identifier):
        return node.name
    if isinstance(node, Const) and isinstance(node.value, Function) and node.value.node is None:
        return node.value.name
    return None


def _reads_only(node: Any, param: str, columns: list[str]) -> bool:
    if isinstance(node, ast.FieldAccess) and (node.target is None or isinstance(node.target, ast.Identifier)
                                              and node.target.name == param and not node.target.predefined):
        return node.name in columns
    if isinstance(node, ast.Identifier):
        return node.name != param or node.predefined
    if isinstance(node, ast.Invoke) and _function_name(node.function) in ("Table.RowCount", "List.Count"):
        return all(_reads_only(a, param, columns) or isinstance(a, ast.Identifier) and a.name == param
                   for a in node.arguments)
    return all(_reads_only(c, param, columns) for c in node.children())


def _and(parts: list[Any]) -> Any:
    out = parts[0]
    for p in parts[1:]:
        out = ast.Binary("and", out, p)
    return out


def _matches(right: _Right, key: list[Any]) -> Table:
    def read() -> Table:
        t = right.get()
        cols = right.cols()
        kept = [list(_row(t.rows, i)) for i in range(len(t.rows))
                if all(_equal(force(t.rows[i][j]), k) for j, k in zip(cols, key))]
        return Table(list(t.columns), kept, list(t.types))
    return LazyTable(read, lambda: right.get().columns, lambda: right.get().types)


def _nested_join(table1: Any, key1: Any, table2: Any, key2: Any, new_name: Any, join_kind: Any = None,
                 comparers: Any = None) -> Table:
    """J1-J4, J10, J11: the checks at the call, in Power Query's order; the rows are read later."""
    left = _as_table(table1)
    new_name = force(new_name)
    if not isinstance(new_name, str):
        raise _cast(new_name, "Text")
    join_kind, comparers = force(join_kind), force(comparers)
    if join_kind is not None and not _is_number(join_kind):
        raise _cast(join_kind, "Number")
    if comparers is not None and not isinstance(comparers, list):
        raise _cast(comparers, "List")
    kind = _join_kind(join_kind, LEFT_OUTER)                       # J3, before every key check
    lcols = _key_columns(left, key1)                               # J4a
    key2 = force(key2)
    key2_items = key2 if isinstance(key2, list) else [key2]
    table2 = force(table2)
    if not isinstance(table2, Function):                           # J4b (a function waits for the read: J11)
        table2 = _as_table(table2)
        _key_columns(table2, key2)
    if len(lcols) != len(key2_items):                              # J4c
        raise _error("A join operation requires the same number and type of columns for each key.", list(key2_items))
    names: list[str] = []
    for item in key2_items:                                        # J4d
        item = force(item)
        if not isinstance(item, str):
            raise _cast(item, "Text")
        if item in names:
            raise _error(f"The field '{item}' already exists in the record.", Record.of({"Name": item, "Value": None}))
        names.append(item)
    if new_name in left.columns:                                   # J4e
        raise _error(f"The column '{new_name}' already exists in the table.")
    return NestedJoinTable(left, lcols, table2, names, kind, new_name, _comparers(comparers, len(lcols)))


# --- Table.Join (J12) -------------------------------------------------------------------------------------------------

def _join(table1: Any, key1: Any, table2: Any, key2: Any, join_kind: Any = None, algorithm: Any = None,
          comparers: Any = None) -> Table:
    left, right = _as_table(table1), _as_table(table2)
    join_kind, algorithm, comparers = force(join_kind), force(algorithm), force(comparers)
    for v in (join_kind, algorithm):
        if v is not None and not _is_number(v):
            raise _cast(v, "Number")
    if comparers is not None and not isinstance(comparers, list):
        raise _cast(comparers, "List")
    kind = _join_kind(join_kind, INNER)                            # Table.Join's default is Inner
    algo = _enum(algorithm, 7, "The specified join algorithm isn't valid.", DYNAMIC)
    supported = {DYNAMIC: range(8), LEFT_INDEX: (INNER, LEFT_OUTER), RIGHT_INDEX: (INNER, RIGHT_OUTER)}
    if kind not in supported.get(algo, range(4)):
        raise _error("The specified join algorithm doesn't support the specified join kind.", algorithm)
    lcols, rcols = _key_columns(left, key1), _key_columns(right, key2)
    checked = _comparers(comparers, len(lcols))
    if len(lcols) != len(rcols):
        raise _error("A join operation requires the same number and type of columns for each key.", force(key2))
    shared = [left.columns[i] for i, j in zip(lcols, rcols) if left.columns[i] == right.columns[j]]
    overlap = [c for c in left.columns if c in right.columns and (kind != INNER or c not in shared)]
    if overlap:
        raise _error(f'A join operation cannot result in a table with duplicate column names ("{overlap[0]}").',
                     MType("table", False, None, tuple(zip(right.columns, right.types))))
    extra = [j for j, c in enumerate(right.columns) if c not in left.columns]   # a shared key column is table1's
    if isinstance(left, NestedJoinTable) and left.kind == LEFT_OUTER and len(left.left.columns) not in lcols:
        # J33: a LeftOuter nested join as the left side joins its table1 first, then nests over the joined rows
        inner = _join(left.left, [left.columns[i] for i in lcols], right, [right.columns[j] for j in rcols],
                      join_kind, algorithm, comparers)
        nested = NestedJoinTable(inner, left.lcols, left.right.current(), left.names, LEFT_OUTER, left.name,
                                 left.comparers)
        w, width = len(left.left.columns), len(inner.columns)
        return _reorder(nested, [*range(w), width, *range(w, width)])

    def read() -> Table:
        _refuse(checked)
        pairs = _flat(left, lcols, right, rcols, kind, algo)
        return Table([*left.columns, *(right.columns[j] for j in extra)],
                     [_flat_row(left, a, right, list(extra), b) for a, b in pairs], [])

    def types() -> list[MType]:
        all_types = _flat_types(left, list(right.types), kind)
        return all_types[:len(left.columns)] + [all_types[len(left.columns) + j] for j in extra]
    out = LazyTable(read, lambda: [*left.columns, *(right.columns[j] for j in extra)], types)
    out.table_keys = lambda: _join_keys(table_keys(left), lcols, table_keys(right), rcols, kind,  # type: ignore
                                        [left.columns.index(c) if c in left.columns else len(left.columns) + extra.index(j)
                                 for j, c in enumerate(right.columns)])
    return out


def _join_keys(lkeys: list, lcols: list[int], rkeys: list, rcols: list[int], kind: int, rmap: list[int]) -> list:
    """J26: Table.Join's keys. When table1 has a key on exactly its join columns, table2's keys (primary only for
    Inner), and the other way round (only one stays primary); else, when both have keys, every pair combined."""
    def same(cols: list[int], join: list[int]) -> bool:
        return len(cols) == len(join) and all(c in join for c in cols)
    out: list[tuple[list[int], bool]] = []
    pr = pl = -1
    if any(same(c, lcols) for c, _ in lkeys):
        for cols, primary in rkeys:
            if primary and kind == INNER:
                pr = len(out)
            out.append(([rmap[c] for c in cols], primary and kind == INNER))
    if any(same(c, rcols) for c, _ in rkeys):
        for cols, primary in lkeys:
            if primary and kind == INNER:
                pl = len(out)
            out.append((list(cols), primary and kind == INNER))
    if out:
        if pr != -1 and pl != -1:
            out[pl] = (out[pl][0], False)
        return out
    return [([*lc, *(rmap[c] for c in rc)], lp and rp and kind == INNER) for lc, lp in lkeys for rc, rp in rkeys]


# --- Table.ExpandTableColumn (J13-J19) --------------------------------------------------------------------------------

def _expand_table_column(table: Any, column: Any, column_names: Any, new_names: Any = None) -> Table:
    """J13: Table.ExpandRecordColumn over Table.ExpandListColumn; J14 over a nested join's new column, a flat join."""
    t, column, column_names, new_names = _as_table(table), force(column), force(column_names), force(new_names)
    if not isinstance(column, str):
        raise _cast(column, "Text")
    if not isinstance(column_names, list):
        raise _cast(column_names, "List")
    if new_names is not None and not isinstance(new_names, list):
        raise _cast(new_names, "List")
    at = t.index(column)                           # Table.ExpandListColumn's check, an argument evaluated first
    if new_names is not None and len(new_names) != len(column_names):          # J15: no detail
        raise MError("Expression.Error", "We expected newColumnNames to have the same number of items as columnNames.")
    # E1-E7's checks (field and new names, repeats, clashes) on the table's shape alone, no row read (J17).
    shape = _expand_record_column(Table(list(t.columns), [], [ANY] * len(t.columns)), column, column_names, new_names)
    names = shape.columns[at:at + len(shape.columns) - len(t.columns) + 1]
    fields = _texts_of(column_names)
    if isinstance(t, NestedJoinTable) and column == t.name:
        return _flat_expand(t, fields, names)
    inner, order = getattr(t, "reorder_of", (None, None))
    if isinstance(inner, NestedJoinTable) and order[at] == len(inner.left.columns):
        # J34: a projection over a nested join passes the expansion to it, then projects again with the fields
        # in the expanded column's place (columns after it in the inner table shift by fields - 1)
        nested, extra = order[at], len(fields) - 1
        def moved(c: int) -> int:
            return c + extra if c > nested else c
        new = [moved(order[i]) if i < at else nested + i - at if i <= at + extra else moved(order[i - extra])
               for i in range(len(order) + extra)]
        return _reorder(_flat_expand(inner, fields, names), new)
    return _generic_expand(t, at, fields, names)


def _texts_of(items: list[Any]) -> list[str]:
    return [force(v) for v in items]


def _flat_expand(nj: NestedJoinTable, fields: list[str], names: list[str]) -> Table:
    """J14: the flat join of table1 (read unordered) and table2 with the same kind, Dynamic, then re-sorted by
    table1's sort when that is known; table1's columns, then each field's table2 column, a null column (type null)
    when table2 lacks it."""
    left = nj.left
    resort = sort_order(left)                     # LeftQuery.SortOrder, through the steps that keep it
    source = unordered(left)                      # LeftQuery.Unordered()
    columns = [*left.columns, *names]

    def read() -> Table:
        _refuse(nj.comparers)
        right = nj.right.get()
        rcols: list[Optional[int]] = [right.columns.index(f) if f in right.columns else None for f in fields]
        right = unordered(right)                  # table2 is read unordered too
        pairs = _flat(source, nj.lcols, right, nj.right.cols(), nj.kind)
        return Table(list(columns), [_flat_row(source, a, right, rcols, b) for a, b in pairs], [])

    def types() -> list[MType]:
        right = nj.right.get()
        known = dict(zip(right.columns, right.types))
        rtypes = [known[f] if f in known else MType("null", True) for f in fields]
        return _flat_types(left, rtypes, nj.kind)
    flat = LazyTable(read, lambda: list(columns), types)

    def keys() -> list[tuple[list[int], bool]]:   # J26: the flat join's keys, then the projection to the fields
        right = nj.right.get()
        w1, w2 = len(left.columns), len(right.columns)
        joined = _join_keys(table_keys(source), nj.lcols, table_keys(right), nj.right.cols(), nj.kind,
                            [w1 + j for j in range(w2)])
        where = {w1 + right.columns.index(f): w1 + i for i, f in reversed(list(enumerate(fields))) if f in right.columns}
        out = []
        for cols, primary in joined:
            new = [c if c < w1 else where.get(c) for c in cols]
            if None not in new:
                out.append((new, primary))
        return out
    flat.table_keys = keys                         # type: ignore[attr-defined]
    if resort is not None:
        return SortedTable(flat, *resort)
    return flat


def _generic_expand(t: Table, at: int, fields: list[str], names: list[str]) -> Table:
    """J16-J19: per row, in order: null is one row of nulls; a list, one row per item; anything else is read as a
    table, one row per nested row; empty is one row of nulls. A cell that is an error or not a table fails the
    whole read there (J16, J19). Then each item's fields (E1-E7)."""
    columns = [*t.columns[:at], *names, *t.columns[at + 1:]]

    def read() -> Table:
        rows = []
        for i in range(len(t.rows)):
            r = _row(t.rows, i)
            cell = force(r[at])
            if cell is None:
                items: list[Any] = [None]
            elif isinstance(cell, list):
                items = cell or [None]
            elif isinstance(cell, Table):
                items = [row_record(cell, nr) for nr in cell.rows] or [None]
            else:
                raise _cast(cell, "Table")
            for item in items:
                rows.append([*r[:at], *_expand_cell(item, fields), *r[at + 1:]])
        return Table(list(columns), rows, [])

    def types() -> list[MType]:                    # J18: the row type made nullable, then E6
        column_type = t.types[at] if at < len(t.types) else ANY     # read with the types only (A-N4)
        known = dict(column_type.fields or ()) if column_type.kind == "table" else {}
        new = [known[f].with_nullable() if f in known else ANY for f in fields]
        return [*t.types[:at], *new, *t.types[at + 1:]]
    return LazyTable(read, lambda: list(columns), types)


# --- Table.RemoveRowsWithErrors, Table.SelectRowsWithErrors (J20-J24) -------------------------------------------------

def _error_columns(t: Table, columns: Any) -> list[int]:
    """J21: null is every column; else a list of names checked now (repeats allowed, {} checks no cell)."""
    columns = force(columns)
    if columns is None:
        return list(range(len(t.columns)))
    if not isinstance(columns, list):
        raise _cast(columns, "List")
    return _key_columns(t, columns) if columns else []


def _readable(row: list[Any]) -> list[Any]:
    """The row, once read outside the catch: a row whose read fails (J7's key error) fails here."""
    if isinstance(row, ReadErrorRow):
        raise row.error
    return row


def _has_error(row: list[Any], cols: list[int]) -> bool:
    return any(isinstance(row[j], CellError) for j in cols)


def _remove_rows_with_errors(table: Any, columns: Any = None) -> Table:
    """J22/J23: a row is dropped when it is itself an error or a checked cell is one (an error inside a list,
    record or table cell isn't read); an error enumerating the input isn't caught."""
    t = _as_table(table)
    cols = _error_columns(t, columns)

    def read() -> Table:
        kept = [list(r) for r in t.rows if not isinstance(_readable(r), ErrorRow) and not _has_error(r, cols)]
        return Table(list(t.columns), kept, list(t.types))
    return carry_keys(LazyTable(read, lambda: t.columns, lambda: t.types), t)     # J26: the input's keys


def _select_rows_with_errors(table: Any, columns: Any = None) -> Table:
    """J24: the complement on the same reader: a row that is itself an error, or has an error in a checked cell, is
    selected (the row is read inside the catch); a selected error row stays one."""
    t = _as_table(table)
    cols = _error_columns(t, columns)

    def read() -> Table:
        kept = [r if isinstance(r, ErrorRow) else list(r) for r in t.rows
                if isinstance(_readable(r), ErrorRow) or _has_error(r, cols)]
        return Table(list(t.columns), kept, list(t.types))
    return carry_keys(LazyTable(read, lambda: t.columns, lambda: t.types), t)


def _fn(name: str, call: Callable[..., Any], lo: int, hi: int) -> Function:
    return Function(name, call, lo, hi)


JOINS: dict[str, Any] = {
    "Table.NestedJoin": _fn("Table.NestedJoin", _nested_join, 5, 7),
    "Table.Join": _fn("Table.Join", _join, 4, 7),
    "Table.ExpandTableColumn": _fn("Table.ExpandTableColumn", _expand_table_column, 3, 4),
    "Table.RemoveRowsWithErrors": _fn("Table.RemoveRowsWithErrors", _remove_rows_with_errors, 1, 2),
    "Table.SelectRowsWithErrors": _fn("Table.SelectRowsWithErrors", _select_rows_with_errors, 1, 2),
    "JoinKind.Inner": INNER, "JoinKind.LeftOuter": LEFT_OUTER, "JoinKind.RightOuter": RIGHT_OUTER,
    "JoinKind.FullOuter": FULL_OUTER, "JoinKind.LeftAnti": LEFT_ANTI, "JoinKind.RightAnti": RIGHT_ANTI,
    "JoinKind.LeftSemi": LEFT_SEMI, "JoinKind.RightSemi": RIGHT_SEMI,
    "JoinAlgorithm.Dynamic": DYNAMIC, "JoinAlgorithm.PairwiseHash": PAIRWISE_HASH,
    "JoinAlgorithm.SortMerge": SORT_MERGE, "JoinAlgorithm.LeftHash": LEFT_HASH, "JoinAlgorithm.RightHash": RIGHT_HASH,
    "JoinAlgorithm.LeftIndex": LEFT_INDEX, "JoinAlgorithm.RightIndex": RIGHT_INDEX,
}
