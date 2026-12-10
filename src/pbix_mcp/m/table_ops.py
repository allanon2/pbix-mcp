"""Tier 2 of the library, continued: ordering, de-duplicating, buffering, numbering, counting, expanding, filtering,
grouping and building a table (Table.Sort with Order.*, Table.Distinct, Table.Buffer with BufferMode.*,
Table.AddIndexColumn, Table.RowCount, Table.ExpandRecordColumn, Table.SelectRows, Table.Group with GroupKind.*,
Table.FromColumns), as Power Query evaluates them.

Two of Power Query's query rewrites below a sort are kept: a Table.SelectRows directly over a Table.Sort filters before
sorting (so the introsort sees only the kept rows, which decides the tie order), and a global Table.Group directly over
one reads the unsorted rows, through nested sorts too (the groups come out in the unsorted first-seen order). A
Table.Buffer between stops both, and so does a sort by a computed key (neither a column read nor a constant): Power
Query sorts that by a hidden added column under a projection that no filter, group or distinct is moved across.
The rewritten tables know their columns and types without reading rows, as Power Query's types are known.

Two comparisons, as Power Query has them. A sort orders values with the *lax* comparison: values of different kinds
order by their kind (null, time, date, datetime, datetimezone, duration, number, logical, text), numbers as doubles with
NaN below every number, text by UTF-16 code units, datetimezones by their instant. Table.Distinct uses equality (the
``=`` operator's): different kinds are never equal, text is case-sensitive, datetimezones at one instant are equal, NaN
equals nothing.

The sort is .NET's introsort (Array.Sort's ArraySortHelper, which Power Query's sort calls), ported step for step, so
rows with equal keys come out in its order: it isn't stable (three rows already: {2 x, 2 y, 1 z} sorts z, y, x), and
which of two values is the left operand of a comparison, which decides whether a list key fails, is its choice too.

Known differences: a library comparer (Comparer.*) in Table.Group isn't
supported yet (a custom two-parameter comparer is: the rows are sorted by it, then runs
grouped); an aggregation by a library function with no given type is refused (its return type isn't kept); an
optional field of a record type doesn't make its expanded column nullable (the evaluator's record
types don't keep "optional" yet); an unknown Table.Buffer option holding a list, record, table or function is named by
its kind, not its M source.
"""
from __future__ import annotations

import math
from typing import Any, Callable, Optional

from . import ast
from .tables import _need_table, row_record
from .tables import _raiser
from .values import (ANY, CellError, Function, LazyTable, MError, MType, ReadErrorRow, Record, Table, Thunk, bare, force,
                     keep_row, kind_of)
from .values import refused  # noqa: E402  (#399: refusals aren't M errors)

ASCENDING, DESCENDING = 0, 1                      # Order.Type
BUFFER_EAGER, BUFFER_DELAYED = 1, 2               # BufferMode.Type

# The kinds' order under the lax comparison (the engine's ValueKind numbers).
_KIND_RANK = {"null": 0, "time": 1, "date": 2, "datetime": 3, "datetimezone": 4, "duration": 5, "number": 6,
              "logical": 7, "text": 8, "binary": 9, "list": 10, "record": 11, "table": 12, "function": 13, "type": 14}
_STRUCTURED = ("list", "record", "table", "function", "type")
_SCALAR_KEYS = ("null", "logical", "number", "text", "date", "datetime", "datetimezone", "time", "duration", "binary")


def _error(message: str, detail: Any = None, reason: str = "Expression.Error") -> MError:
    return MError(reason, message, detail)


def _cast(value: Any, type_name: str) -> MError:
    from .dates import cast_error
    return cast_error(value, type_name)


def _kind_name(kind: str) -> str:
    from .dates import _KIND_NAME
    return _KIND_NAME[kind]


def _is_number(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _as_double(v: Any) -> float:
    try:
        return float(v)
    except OverflowError:                          # an int past a double's range is that double's infinity
        return math.inf if v > 0 else -math.inf


def lax_compare(a: Any, b: Any) -> int:
    """-1, 0 or 1 as a sort orders two values. A structured value on the left fails as the ``<`` operator does."""
    ka, kb = kind_of(a), kind_of(b)
    if ka in _STRUCTURED:
        raise _error(f"We cannot apply operator < to types {_kind_name(ka)} and {_kind_name(kb)}.",
                     Record.of({"Operator": "<", "Left": a, "Right": b}))
    if ka != kb:
        return -1 if _KIND_RANK[ka] < _KIND_RANK[kb] else 1
    if ka == "null":
        return 0
    if ka == "number":
        x, y = _as_double(a), _as_double(b)
        if math.isnan(x) or math.isnan(y):
            return 0 if math.isnan(x) and math.isnan(y) else -1 if math.isnan(x) else 1
        return (x > y) - (x < y)
    if ka == "text":
        x16, y16 = a.encode("utf-16-be"), b.encode("utf-16-be")
        return (x16 > y16) - (x16 < y16)
    if ka == "binary":                             # BinaryValue.CompareTo: byte by byte, the shorter first on a tie
        from .values import binary_bytes
        x, y = binary_bytes(a), binary_bytes(b)
        return (x > y) - (x < y)
    return (a > b) - (a < b)                       # dates, datetimes, datetimezones (by instant), times, durations, logicals


# --- Table.Sort -------------------------------------------------------------------------------------------------------

class SortedTable(LazyTable):
    """A sorted table: the criteria were checked when Table.Sort was called; the rows are sorted when first read,
    and an error while sorting (a failed key, a failing comparer) fails the whole table there. Its row count is the
    input's, read without sorting; a Table.Distinct directly over it runs below the sort."""

    def __init__(self, source: Table, criteria: Any, order: list[tuple[Any, bool]]):
        super().__init__(lambda: _sort_rows(source, order), lambda: source.columns, lambda: source.types)
        self.source, self.criteria, self.order = source, criteria, order
        # Power Query reads the criteria as query expressions; when every one translates (no comparer) and one is
        # neither a column read nor a constant, it sorts by hidden added columns under a projection that no filter,
        # group or distinct is moved across. An untranslatable key keeps the plain sort, rewrites and all.
        kinds = [_key_kind(k, source.columns, source) for k, _ in order]
        self.projected = "untranslatable" not in kinds and "computed" in kinds


# What Power Query's query-expression builder translates (Binary, Constant, FieldAccess, If, Invocation, Unary,
# Identifier), after the normalizer (audit M.N): a list or record literal only once folded to a constant (MN11), a
# let never (MN18: never inlined, it stays a let), a nested function once collapsed to a constant (MN19). Anything
# else makes the whole sort order untranslatable.
_OPAQUE_BINARY = ("as", "is", "meta", "??")


def cheap_row(t: Any, extra: Optional[dict] = None) -> dict:
    """A table's row type as a rewrite normalises with it (QEB 44-58), from types known without reading a row,
    calling a function or raising: a lazy table's own types hook, else ``any`` per column (its Value.As checks then
    stay, as they did before #389). ``extra``: more fields (a join's nested column)."""
    from .values import ANY, LazyTable
    cols = list(t.columns)
    types = None
    if not (isinstance(t, LazyTable) and t._table is None and t._types is None):
        try:
            types = list(t.types)
        except Exception:                            # a type that fails or refuses: never raised from here
            types = None
    row = dict(zip(cols, types if types is not None and len(types) == len(cols) else [ANY] * len(cols)))
    return {**row, **(extra or {})}


def normalized(fn: Any, row: Optional[dict] = None, kind: str = "record") -> Any:
    """A one-parameter M function's expression after the normalizer (MN1-MN19), as the query-expression builder
    converts it; None for a library function or one of another arity."""
    from .normalize import normalize, typed_expression
    expr = typed_expression(fn, row, kind) if isinstance(fn, Function) else None
    if expr is None or len(expr.parameters) != 1:
        return None
    try:
        return normalize(expr, fn.closure[0], row=row, kind=kind)   # with the parameter's type (QEB 44-58)
    except MError:
        return None


def translates(fn: Any, row: Optional[dict] = None) -> Any:
    """A one-parameter M function as the query-expression builder sees it: None when its normalized body (MN1-MN19)
    doesn't translate, else whether that body reads the parameter."""
    norm = normalized(fn, row)
    return None if norm is None else _refs(norm.body, norm.parameters[0].name)


def _refs(node: Any, param: str) -> Any:
    """Whether a normalized body ``node`` translates (None when it doesn't), and if so whether it reads the
    parameter."""
    from .normalize import Const
    if isinstance(node, (ast.Literal, ast.TypeExpr, Const)):
        return False
    if isinstance(node, ast.Identifier):
        return node.name == param and not node.predefined   # another name is a value inlined as a constant
    if isinstance(node, ast.FieldAccess):
        return True if node.target is None else _refs(node.target, param)
    if isinstance(node, ast.Binary):
        if node.op in _OPAQUE_BINARY:
            return None
        parts = [node.left, node.right]
    elif isinstance(node, ast.Unary):
        parts = [node.operand]
    elif isinstance(node, ast.If):
        parts = [node.condition, node.then, node.otherwise]
    elif isinstance(node, ast.Invoke):
        parts = [node.function, *node.arguments]
    else:                                          # a let (MN18), a list or record not folded (MN11), ...
        return None
    out = [_refs(p, param) for p in parts]
    return None if None in out else any(out)


def _key_kind(key: Any, columns: list[str], source: Any = None) -> str:
    """"column", "constant", "computed" or "untranslatable", as the sort's query expression would be."""
    if isinstance(key, int):
        return "column"
    if isinstance(key, tuple) or key.node is None:  # a comparer; a library function (hyp: not translated)
        return "untranslatable"
    norm = normalized(key, cheap_row(source) if source is not None else None)   # the query expression is built
    # from the normalized body
    if norm is None:
        return "untranslatable"
    param, body = norm.parameters[0].name, norm.body
    refs = _refs(body, param)
    if refs is None:
        return "untranslatable"
    if isinstance(body, ast.FieldAccess) and not body.optional and body.name in columns \
            and isinstance(body.target, ast.Identifier) and body.target.name == param and not body.target.predefined:
        return "column"                            # a field read of the row's column (an outer each's [c] is not)
    return "computed" if refs else "constant"


def table_keys(t: Table) -> list[tuple[list[int], bool]]:
    """A table's keys as (columns, primary) pairs: Table.Distinct's and a global Table.Group's (and a join's), kept
    by sorts and filters (pivot-studio #105, audit J26); other steps don't carry them yet."""
    while True:
        if isinstance(t, SortedTable):
            t = t.source
        elif getattr(t, "keys_from", None) is not None:
            t = t.keys_from                        # type: ignore[attr-defined]
        else:
            keys = getattr(t, "table_keys", ())
            return list(keys() if callable(keys) else keys)   # a callable: keys read when asked (J26)


def carry_keys(out: Table, src: Table, mapping: Optional[list[Optional[int]]] = None) -> Table:
    """J26: ``out`` keeps ``src``'s keys, each column through ``mapping`` (an old index to its new one, None where
    the step drops the column: a key using it is dropped). No mapping: the columns keep their places."""
    def keys() -> list[tuple[list[int], bool]]:
        out_keys = []
        for cols, primary in table_keys(src):
            new = list(cols) if mapping is None else [mapping[c] if c < len(mapping) else None for c in cols]
            if None not in new:
                out_keys.append((new, primary))
        return out_keys
    out.table_keys = keys                          # type: ignore[attr-defined]
    return out


def derived(out: Table, src: Table, rebuild: Callable[[Table], Table], colmap: list[Optional[int]]) -> Table:
    """Mark ``out`` as a row-wise step over ``src`` (a filter, an added column, a projection) that Power Query's
    Unordered() passes through: ``rebuild`` makes the same step over another input, ``colmap`` maps each of ``src``'s
    columns to ``out``'s (None when dropped)."""
    out.derived_from = (src, rebuild, colmap)      # type: ignore[attr-defined]
    return out


def unordered(t: Table) -> Table:
    """Query.Unordered(): every sort below a chain of row-wise steps stripped (SortQuery 254-260; SelectRowsQuery
    224, AddColumnsQuery 581, ProjectColumnsQuery 483 pass it down), the steps made again over what is left."""
    if isinstance(t, SortedTable):
        return unordered(t.source)
    step = getattr(t, "derived_from", None)
    if step is None:
        return t
    src, rebuild, _ = step
    u = unordered(src)
    return t if u is src else rebuild(u)


def sort_order(t: Table) -> Optional[tuple[Any, list[tuple[Any, bool]]]]:
    """Query.SortOrder as (criteria, order) over ``t``'s columns, or None when unknown: a plain sort's own; through a
    filter or an added column its input's (SelectRowsQuery 92, AddColumnsQuery 378); through a projection its input's
    when every key is still there (ProjectColumnsQuery 138-145: a column key moves with its column, a function key
    survives only when every column keeps its name). A sort by computed keys sits under a projection of its hidden
    columns: unknown."""
    if isinstance(t, SortedTable):
        return None if t.projected else (t.criteria, t.order)
    step = getattr(t, "derived_from", None)
    if step is None:
        return None
    src, _, colmap = step
    inner = sort_order(src)
    if inner is None:
        return None
    criteria, order = inner
    same_names = all(j is not None and t.columns[j] == c for j, c in zip(colmap, src.columns))
    out: list[tuple[Any, bool]] = []
    for key, ascending in order:
        if isinstance(key, int):
            if colmap[key] is None:
                return None
            out.append((colmap[key], ascending))
        elif same_names:
            out.append((key, ascending))
        elif _key_kind(key, src.columns, src) == "column":     # a field read moves with its column
            j = colmap[src.columns.index(normalized(key, cheap_row(src)).body.name)]
            if j is None:
                return None
            out.append((j, ascending))
        elif _key_kind(key, src.columns, src) == "constant":
            out.append((key, ascending))
        else:
            return None
    return criteria, out


def below_sorts(t: Table) -> Table:
    """The table under any sorts a query rewrite moves across (not one under a projection)."""
    while isinstance(t, SortedTable) and not t.projected:
        t = t.source
    return t


def _direction(v: Any) -> bool:
    """True for ascending. The direction is Order.Ascending or Order.Descending by equality (0, 0.0 and 1 do)."""
    v = force(v)
    if _is_number(v) and v in (ASCENDING, DESCENDING):
        return v == ASCENDING
    raise _error("The specified sort direction is invalid.")


def _key(table: Table, key: Any) -> Any:
    """A column's index, or a key selector function."""
    key = force(key)
    if isinstance(key, str):
        return table.index(key)
    if isinstance(key, Function):
        return key
    raise _error("The specified column selector is invalid.")


def _criterion(table: Table, item: Any) -> tuple[Any, bool]:
    item = force(item)
    if isinstance(item, list):
        if len(item) != 2:
            raise _error("The specified sort criterion is invalid.")
        return _key(table, item[0]), _direction(item[1])
    return _key(table, item), True


def _sort_order(table: Table, criteria: Any) -> list[tuple[Any, bool]]:
    """The criteria's forms, in Power Query's order: a two-parameter function compares whole rows; a two-item list
    of a key (a column name or a function) and a number is one criterion; any other list is one criterion per item;
    anything else is one criterion."""
    if isinstance(criteria, Function) and criteria.max_args == 2:
        return [(("rows", criteria), True)]
    if isinstance(criteria, list):
        items = [force(c) for c in criteria]
        if len(items) == 2 and isinstance(items[0], (str, Function)) and _is_number(items[1]):
            return [_criterion(table, items)]
        return [_criterion(table, c) for c in items]
    return [_criterion(table, criteria)]


def _sort(table: Any, criteria: Any) -> Table:
    t = _need_table(table, "Table.Sort")
    criteria = force(criteria)
    try:
        order = _sort_order(t, criteria)
    except MError as inner:
        raise _error("The specified sort criteria is invalid.", criteria) from inner
    if not order:
        raise _error("'Table.Sort' requires at least one sort criterion.", t)
    below = getattr(t, "sort_below", None)         # a LeftOuter nested join sorts table1 below it (J29)
    moved = below(criteria, order) if below is not None else None
    return moved if moved is not None else SortedTable(t, criteria, order)


def _sort_rows(source: Table, order: list[tuple[Any, bool]]) -> Table:
    from .dates import _int32
    rows = source.rows
    if len(rows) < 2:                              # a lone row is never compared, so its keys aren't read
        return Table(list(source.columns), [list(r) for r in rows], list(source.types))
    records = [row_record(source, r) for r in rows]
    keys: dict[tuple[int, int], Any] = {}          # a key is read when a comparison first reaches its criterion

    def key_of(n: int, i: int) -> Any:
        if (n, i) not in keys:
            key = order[n][0]
            keys[n, i] = force(rows[i][key]) if isinstance(key, int) else key.invoke([records[i]])
        return keys[n, i]

    def compare(i: int, j: int) -> int:
        for n, (key, ascending) in enumerate(order):
            if isinstance(key, tuple):             # a whole-row comparer
                c = _int32(force(key[1].invoke([records[i], records[j]])))
                c = (c > 0) - (c < 0)
            else:
                c = lax_compare(key_of(n, i), key_of(n, j))
            if c:
                return c if ascending else -c
        return 0

    ordered = list(range(len(rows)))
    try:
        introsort(ordered, compare)
    except BadComparer:                            # S10: SortQuery's catch of ArgumentException
        raise _error("The custom comparer resulted in an invalid sort.") from None
    return Table(list(source.columns), [list(rows[i]) for i in ordered], list(source.types))


class BadComparer(Exception):
    """An inconsistent comparer drove introsort's partition off the array (.NET: ArgumentException, "IComparer.Compare()
    method returns inconsistent results"). Not an MError: each caller maps it as its .NET catch does."""


def introsort(a: list[Any], compare: Callable[[Any, Any], int]) -> None:
    """.NET's Array.Sort with a comparison (ArraySortHelper's IntrospectiveSort), in place, with its comparisons in
    its order: partitions of up to 16 items by insertion sort (2 and 3 items by compare-and-swap), else a
    median-of-three pivot; heapsort past a depth of 2 * (floor(log2 n) + 1)."""
    n = len(a)
    if n < 2:
        return

    def swap_if_greater(i: int, j: int) -> None:
        if i != j and compare(a[i], a[j]) > 0:
            a[i], a[j] = a[j], a[i]

    def insertion(lo: int, hi: int) -> None:
        for i in range(lo, hi):
            j, t = i, a[i + 1]
            while j >= lo and compare(t, a[j]) < 0:
                a[j + 1] = a[j]
                j -= 1
            a[j + 1] = t

    def down_heap(i: int, size: int, lo: int) -> None:
        d = a[lo + i - 1]
        while i <= size // 2:
            child = 2 * i
            if child < size and compare(a[lo + child - 1], a[lo + child]) < 0:
                child += 1
            if not compare(d, a[lo + child - 1]) < 0:
                break
            a[lo + i - 1] = a[lo + child - 1]
            i = child
        a[lo + i - 1] = d

    def heapsort(lo: int, hi: int) -> None:
        size = hi - lo + 1
        for i in range(size // 2, 0, -1):
            down_heap(i, size, lo)
        for i in range(size, 1, -1):
            a[lo], a[lo + i - 1] = a[lo + i - 1], a[lo]
            down_heap(1, i - 1, lo)

    def at(i: int) -> Any:
        if not 0 <= i < n:                         # .NET's array bounds check: IndexOutOfRangeException, which
            raise BadComparer                      # ArraySortHelper reports as a bad comparer (ArgumentException)
        return a[i]

    def partition(lo: int, hi: int) -> int:
        mid = lo + ((hi - lo) >> 1)
        swap_if_greater(lo, mid)
        swap_if_greater(lo, hi)
        swap_if_greater(mid, hi)
        pivot = a[mid]
        a[mid], a[hi - 1] = a[hi - 1], a[mid]
        left, right = lo, hi - 1
        while left < right:
            left += 1
            while compare(at(left), pivot) < 0:
                left += 1
            right -= 1
            while compare(pivot, at(right)) < 0:
                right -= 1
            if left >= right:
                break
            a[left], a[right] = a[right], a[left]
        if left != hi - 1:
            a[left], a[hi - 1] = a[hi - 1], a[left]
        return left

    def sort(lo: int, hi: int, depth: int) -> None:
        while hi > lo:
            size = hi - lo + 1
            if size <= 16:
                if size == 2:
                    swap_if_greater(lo, hi)
                elif size == 3:
                    swap_if_greater(lo, hi - 1)
                    swap_if_greater(lo, hi)
                    swap_if_greater(hi - 1, hi)
                else:
                    insertion(lo, hi)
                return
            if depth == 0:
                heapsort(lo, hi)
                return
            depth -= 1
            p = partition(lo, hi)
            sort(p + 1, hi, depth)
            hi = p - 1

    sort(0, n - 1, 2 * n.bit_length())


# --- Table.Distinct ---------------------------------------------------------------------------------------------------

def _distinct_comparer(f: Any) -> Any:
    """A comparer's equality side: only the library's comparers have one (U2, V7); any other function is "a custom
    comparer" (U3)."""
    from .text import Comparer
    if not isinstance(f, Function):
        raise _cast(f, "Function")
    if not isinstance(f, Comparer):
        raise _error("A custom comparer cannot be used in this context.", f)
    return f


def _distinct_selector(table: Table, selector: Any) -> Any:
    """A column name (its index) or a key selector (a function of the row); anything else is invalid (U2)."""
    if isinstance(selector, str):
        return table.index(selector)
    if isinstance(selector, Function):
        return selector
    raise _error("The specified column selector is invalid.", selector)


def _distinct_pair(table: Table, item: Any) -> tuple:
    if kind_of(item) != "list":
        raise _cast(item, "List")
    pair = [force(v) for v in item]
    if len(pair) != 2:
        raise _error("The specified column selector is invalid.", pair)
    return (_distinct_selector(table, pair[0]), _distinct_comparer(pair[1]))


def _distinct_criteria(table: Table, criteria: Any) -> list[tuple]:
    """What two rows are compared by (U2): (selector, comparer) items, the selector a column index, a function of the
    row, or None (the whole row as a record); the comparer None (equality, V5) or a library comparer (V7)."""
    if criteria is None:
        return [(i, None) for i in range(len(table.columns))]
    if isinstance(criteria, str):
        return [(table.index(criteria), None)]
    if isinstance(criteria, Function):
        return [(None, _distinct_comparer(criteria))]
    if not isinstance(criteria, list):
        raise _cast(criteria, "List")
    items = [force(c) for c in criteria]
    if items and kind_of(items[0]) == "list":
        return [_distinct_pair(table, c) for c in items]
    if len(items) == 2 and isinstance(items[1], Function):
        return [_distinct_pair(table, items)]
    out = []
    for c in items:
        if not isinstance(c, str):
            raise _cast(c, "Text")
        out.append((table.index(c), None))
    return out


def _bucket(v: Any) -> Any:
    """A hashable stand-in agreeing with equality: equal values share it (1 and 1.0, datetimezones at one instant);
    values sharing it are then compared by equality itself (so NaN, which equals nothing, is always kept)."""
    kind = kind_of(v)
    return (kind, v) if kind in _SCALAR_KEYS else (kind,)


def _distinct_rows(t: Table, criteria: list[tuple]) -> Table:
    from .evaluate import _equal
    if not criteria:                               # no columns compared: every row equals the first (U5)
        return Table(list(t.columns), [list(r) for r in t.rows[:1]], list(t.types))

    def key(row: list[Any], selector: Any) -> Any:
        if isinstance(selector, int):
            return force(row[selector])
        record = row_record(t, row)
        return record if selector is None else force(selector.invoke([record]))

    seen: dict[tuple, list[list[Any]]] = {}
    kept = []
    for row in t.rows:
        values = [key(row, s) for s, _ in criteria]                       # U7: a key error raises at its row
        bucket = tuple(_bucket(v) if c is None else c.bucket(v) for v, (_, c) in zip(values, criteria))   # V6
        group = seen.setdefault(bucket, [])
        if any(all(_equal(a, b) if c is None else c.equals(a, b) for a, b, (_, c) in zip(values, other, criteria))
               for other in group):
            continue
        group.append(values)
        kept.append(list(row))
    return Table(list(t.columns), kept, list(t.types))


def _distinct(table: Any, criteria: Any = None) -> Table:
    t = _need_table(table, "Table.Distinct")
    criteria = force(criteria)
    if isinstance(t, SortedTable) and not t.projected:   # Power Query runs a distinct below the sort it reads
        inner = _distinct(t.source, criteria)
        return SortedTable(inner, t.criteria, t.order)   # the same columns, so the same checked order
    try:
        chosen = _distinct_criteria(t, criteria)
    except MError as inner:
        raise _error("The specified distinct criteria is invalid.", criteria) from inner
    out = LazyTable(lambda: _distinct_rows(t, chosen), lambda: t.columns, lambda: t.types)
    out.table_keys = lambda: table_keys(t) or _distinct_key(t, chosen)   # type: ignore[attr-defined]
    # DistinctQuery passes SortOrder and Unordered() through (J14)
    return derived(out, t, lambda u: _distinct(u, criteria), list(range(len(t.columns))))


def _distinct_key(t: Table, chosen: list[tuple]) -> list[tuple[list[int], bool]]:
    """A distinct's own key (J26): a primary key on the compared columns, in first-use order without repeats, only
    when every criterion is a column with no comparer; a whole-row criterion or any comparer gives none (a selector
    function comes only in a {selector, comparer} pair, whose comparer can't be null)."""
    columns: list[int] = []
    for selector, comparer in chosen:
        if not isinstance(selector, int) or comparer is not None:
            return []
        if selector not in columns:
            columns.append(selector)
    return [(columns, True)]


# --- Table.Buffer -----------------------------------------------------------------------------------------------------

def _buffer(table: Any, options: Any = None) -> Table:
    """The table's rows read now (BufferMode.Eager, the default) or when first read (BufferMode.Delayed), once: an
    error reading them is this step's. The cells are kept as they are (a failed cell stays a failed cell)."""
    t = _need_table(table, "Table.Buffer")
    mode = BUFFER_EAGER
    options = force(options)
    if options is not None:
        if not isinstance(options, Record):
            raise _cast(options, "Record")
        value = None
        for name in options.fields:                # in the record's order: an unknown option, or one of the wrong kind
            value = options[name]
            if name != "BufferMode" or not (value is None or _is_number(value)):
                from .dates import source_text      # OptionRecordDefinition: the value's ToSource()
                raise _error(f"This function doesn't support the query option '{name}' with value "
                             f"'{source_text(value)}'.")
        if "BufferMode" in options:
            if value is None:                      # a Desktop refresh: an explicit null isn't the default
                raise _cast(value, "Number")
            if value not in (BUFFER_EAGER, BUFFER_DELAYED):
                raise _error("The value for a 'BufferMode.Type' enumeration was not one of the allowed values: "
                             "'BufferMode.Eager, BufferMode.Delayed'.", value)
            mode = int(value)

    def read() -> Table:
        rows = []
        for r in t.rows:                           # buffering reads every row: one whose read fails fails it (J7)
            if isinstance(r, ReadErrorRow):
                raise r.error
            rows.append(keep_row(r, list(r)))
        return carry_keys(Table(list(t.columns), rows, list(t.types)), t)
    if mode == BUFFER_EAGER:
        return read()
    return carry_keys(LazyTable(read), t)


# --- Table.AddIndexColumn ---------------------------------------------------------------------------------------------

def _add_index_column(table: Any, name: Any, initial: Any = None, increment: Any = None, column_type: Any = None) -> Table:
    """A last column numbering the rows: the first row ``initial`` (0), each next the previous plus ``increment``
    (1), added row by row (so a fractional increment accumulates as doubles do). The column's type is ascribed as
    given (type number by default), not checked."""
    t = _need_table(table, "Table.AddIndexColumn")
    name, initial, increment, column_type = (force(v) for v in (name, initial, increment, column_type))
    if not isinstance(name, str):
        raise _cast(name, "Text")
    for v in (initial, increment):
        if v is not None and not _is_number(v):
            raise _cast(v, "Number")
    if column_type is not None and not isinstance(column_type, MType):
        raise _cast(column_type, "Type")
    if name in t.columns:
        raise _error(f"The field '{name}' already exists in the record.", Record.of({"Name": name, "Value": None}))
    value = 0 if initial is None else initial
    step = 1 if increment is None else increment
    rows = []
    for i, r in enumerate(t.rows):
        if i:
            value = _as_double(value) + _as_double(step)        # as doubles: 2^53 + 1 is 2^53
            if value.is_integer() and abs(value) <= 2 ** 53:
                value = int(value)
        rows.append(keep_row(r, [*r, value]))
    return carry_keys(Table([*t.columns, name], rows, [*t.types, column_type or MType("number", False)]), t)


# --- Table.RowCount ---------------------------------------------------------------------------------------------------

def _row_count(table: Any) -> int:
    """The rows, counted without reading a cell (a failed cell is still a row). A sort's count is its input's."""
    t = _need_table(table, "Table.RowCount")
    while isinstance(t, SortedTable):
        t = t.source
    unread = getattr(t, "row_count_unread", None)  # a count known without reading a row (a LeftOuter nested join)
    count = unread() if unread is not None else None
    return len(t.rows) if count is None else count


def _column_names(table: Any) -> list[str]:
    from .list_types import TEXT_LIST, TypedList
    return TypedList(_need_table(table, "Table.ColumnNames").columns, TEXT_LIST)   # TY3: the shared {text}


# --- Table.ExpandRecordColumn -----------------------------------------------------------------------------------------

def _texts(items: list[Any]) -> list[str]:
    out = []
    for v in items:
        v = force(v)
        if not isinstance(v, str):
            raise _cast(v, "Text")
        out.append(v)
    return out


def _field_types(column_type: MType, fields: list[str]) -> list[MType]:
    """ExpandRecordColumnQuery.GetProjectedColumnType (E6): a record type listing the field gives its type, made
    nullable when the field is optional or the record type is nullable; else type any."""
    known = dict(column_type.fields or ()) if column_type.kind == "record" else {}
    optional = set(column_type.optional) if column_type.kind == "record" else set()
    from .metadata import is_empty, meta_of, new_meta

    def made_nullable(t: MType) -> MType:         # typeValue.Nullable.NewMeta(typeValue.MetaValue)
        meta = meta_of(t)
        return t.with_nullable() if is_empty(meta) else new_meta(t.with_nullable(), meta)
    return [(made_nullable(known[f]) if f in optional or column_type.nullable else known[f]) if f in known else ANY
            for f in fields]


def _expand_cell(cell: Any, fields: list[str]) -> list[Any]:
    if isinstance(cell, CellError):
        return [cell] * len(fields)
    if bare(cell) is None:                         # an annotated null too (IsNull, #392)
        return [None] * len(fields)
    if not isinstance(cell, Record):
        return [CellError(_cast(cell, "Record"))] * len(fields)
    out = []
    for f in fields:
        if f not in cell:
            out.append(None)
            continue
        try:
            out.append(cell.get_keep(f))          # the field's object, its metadata kept (MD27)
        except MError as e:
            out.append(CellError(e))
    return out


def _expand_record_column(table: Any, column: Any, field_names: Any, new_names: Any = None) -> Table:
    """The record column's fields as columns in its place, named as the fields or as ``new_names``: a null cell or
    a missing field gives null, a cell that isn't a record fails each new cell, extra fields are dropped."""
    t = _need_table(table, "Table.ExpandRecordColumn")
    column, field_names, new_names = force(column), force(field_names), force(new_names)
    if not isinstance(column, str):
        raise _cast(column, "Text")
    if not isinstance(field_names, list):
        raise _cast(field_names, "List")
    if new_names is not None and not isinstance(new_names, list):
        raise _cast(new_names, "List")
    at = t.index(column)
    if new_names is not None and len(new_names) != len(field_names):
        raise _error("We expected newColumnNames to have the same number of items as fieldNames.", new_names)
    if new_names is None:
        fields = names = _texts(field_names)
    else:                                          # field i, then new name i
        pairs = [_texts([f, nn]) for f, nn in zip(field_names, new_names)]
        fields, names = [f for f, _ in pairs], [nn for _, nn in pairs]
    others = [c for i, c in enumerate(t.columns) if i != at]
    for group in (fields, names + others):
        dup = next((n for n in group if group.count(n) > 1), None)
        if dup is not None:
            raise _error(f"The field '{dup}' already exists in the record.", Record.of({"Name": dup, "Value": None}))
    rows = [[*r[:at], *_expand_cell(r[at], fields), *r[at + 1:]] for r in t.rows]
    types = [*t.types[:at], *_field_types(t.types[at], fields), *t.types[at + 1:]]
    shift: list[Optional[int]] = [c if c < at else None if c == at else c + len(names) - 1 for c in range(len(t.columns))]
    return carry_keys(Table([*t.columns[:at], *names, *t.columns[at + 1:]], rows, types), t, shift)


# --- Table.SelectRows -------------------------------------------------------------------------------------------------

def _as_table(v: Any) -> Table:
    v = force(v)
    if not isinstance(v, Table):
        raise _cast(v, "Table")
    return v


def _selected_rows(t: Table, condition: Function) -> Table:
    kept = []
    for r in t.rows:
        keep = force(condition.invoke([row_record(t, r)]))   # an error here fails the table at this row
        if keep is None:                           # null drops the row
            continue
        if not isinstance(keep, bool):
            raise _cast(keep, "Logical")
        if keep:
            kept.append(list(r))
    return Table(list(t.columns), kept, list(t.types))


def _select_rows(table: Any, condition: Any) -> Table:
    """The rows whose condition is true, read when the table is read (null drops a row; another value, or an error,
    fails the table there). A filter directly over a sort runs below it, as Power Query rewrites it."""
    t = _as_table(table)
    condition = force(condition)
    if not isinstance(condition, Function):
        raise _cast(condition, "Function")
    if isinstance(t, SortedTable) and not t.projected:
        return SortedTable(_select_rows(t.source, condition), t.criteria, t.order)
    below = getattr(t, "select_rows_below", None)  # a nested join runs a filter's table1 part below it (J25)
    moved = below(condition) if below is not None else None
    if moved is not None:
        return moved
    out = LazyTable(lambda: _selected_rows(t, condition), lambda: t.columns, lambda: t.types)
    out.keys_from = t                              # type: ignore[attr-defined]
    return derived(out, t, lambda u: _select_rows(u, condition), list(range(len(t.columns))))


# --- Table.Group ------------------------------------------------------------------------------------------------------

GROUP_LOCAL, GROUP_GLOBAL = 0, 1                  # GroupKind.Type


def _insufficient(item: Any) -> MError:
    return _error("There weren't enough elements in the enumeration to complete the operation.", item)


_NO_TYPE = object()


def _aggregation(item: Any) -> tuple[str, Function, Any]:
    """{name, function} or {name, function, type}: the type taken only from exactly three items, and read only when
    the table's type is (a null there is a cast error then)."""
    item = force(item)
    if not isinstance(item, list):
        raise _cast(item, "List")
    if not item:
        raise _insufficient(item)
    name = force(item[0])
    if not isinstance(name, str):
        raise _cast(name, "Text")
    if len(item) < 2:
        raise _insufficient(item)
    fn = force(item[1])
    if not isinstance(fn, Function):
        raise _cast(fn, "Function")
    if len(item) == 3:
        return name, fn, item[2]
    return name, fn, _NO_TYPE


def _agg_type(fn: Function, given: Any) -> MType:
    """The column's type: the given one, else the function's declared return type (any for an each)."""
    if given is _NO_TYPE:
        if fn.node is None:                        # a library function's declared return type isn't kept
            raise refused(_error("Table.Group: the column type of an aggregation by a library function isn't supported "
                         "yet; give its type."))
        return fn.returns or ANY
    t = force(given)
    if not isinstance(t, MType):
        raise _cast(t, "Type")
    return t


def _aggregations(aggregated: list[Any]) -> list[tuple[str, Function, Any]]:
    """More than one item with a text first is one aggregation; otherwise each item is one."""
    if len(aggregated) > 1 and isinstance(force(aggregated[0]), str):
        return [_aggregation(aggregated)]
    return [_aggregation(a) for a in aggregated]


class _Group:
    __slots__ = ("key", "rows", "accs")

    def __init__(self, key: list[Any], row: list[Any]):
        self.key, self.rows, self.accs = key, [row], []


def _key_equal(a: list[Any], b: list[Any]) -> bool:
    """Key equality (the ``=`` operator's), cell by cell in order, stopping at the first unequal one."""
    from .evaluate import _equal
    return all(_equal(force(x), force(y)) for x, y in zip(a, b))


def _grouped_rows(t: Table, cols: list[int], is_list: bool, aggregations: list[tuple[str, Function, Any]],
                  adjacent: bool, comparer: Any) -> Table:
    from .dates import _int32
    source = t
    if comparer is not None and not adjacent:      # a custom comparer: sort by it first, then group runs
        if is_list:
            by = comparer                          # whole rows, as Power Query passes them
        else:
            name = t.columns[cols[0]]
            by = Function("comparer", lambda x, y: comparer.invoke([x[name], y[name]]), 2, 2)
        source = _sort_rows(t, [(("rows", by), True)])
        adjacent = True

    def key_value(cells: list[Any]) -> Any:
        if not is_list:
            return force(cells[0])
        return Record({n: (Thunk(_raiser(c.error)) if isinstance(c, CellError) else Thunk.of(c))
                       for n, c in zip((t.columns[i] for i in cols), cells)})

    def same(a: list[Any], b: list[Any]) -> bool:
        if comparer is not None:
            return _int32(force(comparer.invoke([key_value(a), key_value(b)]))) == 0
        return _key_equal(a, b)

    from .accumulate import finish, plan, push, start
    group_row = cheap_row(t)
    plans = [plan(fn, list(group_row), list(group_row.values())) for _, fn, _ in aggregations]    # rewritten or plain, per aggregation (MR2)
    names_in = list(t.columns)

    def new_group(cells: list[Any], r: list[Any]) -> _Group:
        g = _Group(cells, r)                       # its accumulators made as its first row arrives (GroupQuery)
        g.accs = [None if p is None else start(p, names_in) for p in plans]
        feed(g, r)
        return g

    def feed(g: _Group, r: list[Any]) -> None:     # each row pushed as it arrives, before the next row's key
        for accs in g.accs:
            if accs is not None:
                push(accs, r)

    def add(g: _Group, r: list[Any]) -> None:
        g.rows.append(r)
        feed(g, r)

    groups: list[_Group] = []
    if adjacent:
        for r in source.rows:
            cells = [r[i] for i in cols]
            if not is_list:
                cells = [force(cells[0])]          # a single key is read from each row
            if groups and same(groups[-1].key, cells):
                add(groups[-1], r)
            else:
                groups.append(new_group(cells, r))
    else:
        buckets: dict[tuple, list[_Group]] = {}
        for r in source.rows:
            cells = [force(r[i]) for i in cols]    # every key read and hashed
            bucket = buckets.setdefault(tuple(_bucket(v) for v in cells), [])
            group = next((g for g in bucket if _key_equal(g.key, cells)), None)
            if group is None:
                group = new_group(cells, r)
                bucket.append(group)
                groups.append(group)
            else:
                add(group, r)
    rows = []
    for g in groups:
        part = Table(list(t.columns), g.rows, list(t.types))
        out = [force(c) for c in g.key]            # the result's key cells are read: a failed one fails the table
        for (_, fn, _), p, accs in zip(aggregations, plans, g.accs):
            if p is not None:
                out.append(finish(p, accs))        # every row was pushed through as it arrived (MR7-MR10)
                continue
            try:
                out.append(fn.invoke([part]))
            except MError as e:                    # an aggregation's error is its cell's
                out.append(CellError(e))
        rows.append(out)
    names = [t.columns[i] for i in cols] + [n for n, _, _ in aggregations]
    return Table(names, rows, [ANY] * len(names))  # the types are the LazyTable's, read on their own


def _group(table: Any, key: Any, aggregated: Any, kind: Any = None, comparer: Any = None) -> Table:
    """Rows grouped by the key columns (a name, or a list of them), one row per group: the key cells (the group's
    first row's) then each aggregation, given the group's rows as a table. Global (the default) groups equal keys
    wherever they are, in first-seen order; Local groups runs of equal keys. A global group directly over a sort
    reads the unsorted rows, as Power Query rewrites it."""
    t = _as_table(table)
    key, aggregated, kind, comparer = force(key), force(aggregated), force(kind), force(comparer)
    if not isinstance(aggregated, list):
        raise _cast(aggregated, "List")
    if kind is not None and not _is_number(kind):
        raise _cast(kind, "Number")
    if comparer is not None and not isinstance(comparer, Function):
        raise _cast(comparer, "Function")
    is_list = isinstance(key, list)
    cols = []
    for name in ([force(k) for k in key] if is_list else [key]):
        if not isinstance(name, str):
            raise _cast(name, "Text")
        cols.append(t.index(name))
    aggregations = _aggregations(aggregated)
    names: list[str] = []
    for name in [t.columns[i] for i in cols] + [n for n, _, _ in aggregations]:
        if name in names:
            raise _error(f"The field '{name}' already exists in the record.", Record.of({"Name": name, "Value": None}))
        names.append(name)
    if kind is not None and kind not in (GROUP_LOCAL, GROUP_GLOBAL):
        raise _error("The value for a 'GroupKind.Type' enumeration was not one of the allowed values: "
                     "'GroupKind.Local, GroupKind.Global'.", kind)
    adjacent = kind is not None and kind == GROUP_LOCAL
    source = t if adjacent else below_sorts(t)     # a global group drops the sorts below it, nested ones too

    def types() -> list[MType]:
        return [t.types[i] for i in cols] + [_agg_type(fn, given) for _, fn, given in aggregations]
    out = LazyTable(lambda: _grouped_rows(source, cols, is_list, aggregations, adjacent, comparer),
                    lambda: list(names), types)
    if not adjacent:                               # a global group's key columns are its key (J26)
        out.table_keys = [(list(range(len(cols))), True)]   # type: ignore[attr-defined]
    return out


# --- Table.FromColumns ------------------------------------------------------------------------------------------------

_COLUMNS_ERROR = ("The columns parameter must be null, specify the number of columns, specify a list of column names, "
                  "or specify a table type.")


def _from_columns(lists: Any, columns: Any = None) -> Table:
    """One column per list, as many rows as the longest list (a shorter one gives null). ``columns`` names them: null
    (Column1..n), a count, a list of names, or a table type (its names and types, ascribed)."""
    from .dates import _int32
    lists, columns = force(lists), force(columns)
    if not isinstance(lists, list):
        raise _cast(lists, "List")
    items = [force(c) for c in lists]              # the outer items are read now
    typed = isinstance(columns, MType) and columns.kind == "table"
    if typed:
        fields = columns.fields or ()
        names, types = [n for n, _ in fields], [ty for _, ty in fields]
    else:
        spec = len(items) if columns is None else columns
        if _is_number(spec):
            n = _int32(spec)
            if n < 0:
                raise _error(_COLUMNS_ERROR, n)
            names = [f"Column{i + 1}" for i in range(n)]
        elif isinstance(spec, list):
            names = []
            for c in spec:                         # item by item: a non-text name, then a repeated one
                c = force(c)
                if not isinstance(c, str):
                    raise _error(_COLUMNS_ERROR, spec)
                if c in names:
                    raise _error(f"The field '{c}' already exists in the record.",
                                 Record.of({"Name": c, "Value": None}))
                names.append(c)
        else:
            raise _error(_COLUMNS_ERROR, spec)
        types = [ANY] * len(names)
    if len(names) != len(items):
        raise _error(f"The count of 'columns' ({len(lists)}) doesn't match that of 'columnNames' ({len(names)}).",
                     columns)

    def read() -> Table:
        for c in items:
            if not isinstance(c, list):
                raise _cast(c, "List")
        height = max((len(c) for c in items), default=0)
        rows = [[c[i] if i < len(c) else None for c in items] for i in range(height)]
        return Table(list(names), rows, list(types))
    if typed:                                      # a column that isn't a list fails the table when read
        t = LazyTable(read, lambda: list(names), lambda: list(types))
        object.__setattr__(t, "_own_type", columns)  # FromColumnsTableValue(…, tableTypeValue): the given type
        return t
    return read()                                  # here it fails the call


def _fn(name: str, call: Callable[..., Any], lo: int, hi: int) -> Function:
    return Function(name, call, lo, hi)


TABLE_OPS: dict[str, Any] = {
    "Table.Sort": _fn("Table.Sort", _sort, 2, 2),
    "Table.Distinct": _fn("Table.Distinct", _distinct, 1, 2),
    "Table.Buffer": _fn("Table.Buffer", _buffer, 1, 2),
    "Table.AddIndexColumn": _fn("Table.AddIndexColumn", _add_index_column, 2, 5),
    "Table.RowCount": _fn("Table.RowCount", _row_count, 1, 1),
    "Table.ColumnNames": _fn("Table.ColumnNames", _column_names, 1, 1),
    "Table.ExpandRecordColumn": _fn("Table.ExpandRecordColumn", _expand_record_column, 3, 4),
    "Table.SelectRows": _fn("Table.SelectRows", _select_rows, 2, 2),
    "Table.Group": _fn("Table.Group", _group, 3, 5),
    "Table.FromColumns": _fn("Table.FromColumns", _from_columns, 1, 2),
    "GroupKind.Local": GROUP_LOCAL,
    "GroupKind.Global": GROUP_GLOBAL,
    "Order.Ascending": ASCENDING,
    "Order.Descending": DESCENDING,
    "BufferMode.Eager": BUFFER_EAGER,
    "BufferMode.Delayed": BUFFER_DELAYED,
}
