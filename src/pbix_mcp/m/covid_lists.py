"""List.Contains, List.First, List.Select, Table.TransformColumns and Table.TransformColumnNames, as Power Query
evaluates them (pivot-studio #105, the covid batch; the rule ids are the audit's M1-M48).

Lists here are the evaluator's lists, whose failed items are ``CellError``s. List.Select's is a ``SelectedList``:
nothing runs at the call, and each enumeration runs the predicate again, item by item, in order, as far as the
reader goes, ending at the first failure (M19, M20). Readers go item by item too: List.Contains stops at its first
match (M10), List.First reads one item (M14), ``x{i}`` reads to item i; a count or an equality reads the whole list.

Known differences: a culture comparer (Comparer.FromCulture) is refused; a library function's declared return type is
known only for those in ``DECLARED_RETURNS`` (another one's column type is refused when the table's type is read).
"""
from __future__ import annotations

from typing import Any, Callable, Optional

from .tables import MISSING_ERROR, MISSING_IGNORE, MISSING_USE_NULL
from .table_ops import _NO_TYPE, _aggregations
from .values import (ANY, CellError, ErrorRow, Function, LazyTable, MError, MType, Record, Table, force, force_keep,
                     keep_row, project_row)
from .values import refused  # noqa: E402  (#399: refusals aren't M errors)

NULL_TYPE = MType("null", True)


MISSING = object()


class SelectedList(list):
    """List.Select's list (M19): holds no items of its own; every read enumerates the source again, calling the
    predicate on each item reached. A failure (an error item, a predicate error, a non-logical result) ends the
    enumeration: iteration yields it as a ``CellError``, and a count, a truth test or an index past it raises it."""

    # a ``CellError`` its iteration yields is the enumeration failing (M20), not an item: a reader building rows
    # (Table.FromList) raises it instead of keeping it as an item's error. List.Transform's list yields item errors.
    failure_ends = True

    def __init__(self, source: list, selection: Function):
        super().__init__()
        self._source, self._selection = source, selection

    def __iter__(self):
        for item in self._source:
            try:
                value = force_keep(item)             # an error item fails here (M20); the item's object kept (MD27)
                keep = force(self._selection.invoke([value]))
                if keep is not None and not isinstance(keep, bool):
                    raise _cast(keep, "Logical")     # M21
            except MError as e:
                yield CellError(e)
                return
            if keep:                                 # null and false drop (M21)
                yield value

    def items(self) -> list:
        out = []
        for x in self:
            if isinstance(x, CellError):
                raise x.error
            out.append(x)
        return out

    def element(self, i: int) -> Any:
        """Item i, reading no further; MISSING past the end."""
        for k, x in enumerate(self):
            if isinstance(x, CellError):
                raise x.error
            if k == i:
                return x
        return MISSING

    def __len__(self) -> int:
        return len(self.items())

    def __bool__(self) -> bool:
        for x in self:
            force(x)
            return True
        return False

    def __getitem__(self, i: Any) -> Any:
        if isinstance(i, int) and i >= 0:
            hit = self.element(i)
            if hit is MISSING:
                raise IndexError(i)
            return hit
        return self.items()[i]

    def __eq__(self, other: Any) -> bool:
        return self.items() == (other.items() if isinstance(other, SelectedList) else other)

    def __ne__(self, other: Any) -> bool:
        return not self == other

    def __add__(self, other: Any) -> list:
        return self.items() + list(other)

    def __radd__(self, other: Any) -> list:
        return list(other) + self.items()

    def __repr__(self) -> str:
        return f"SelectedList({self._source!r})"

    __hash__ = None  # type: ignore[assignment]

    # Every other list method reads through the enumeration too, so no Python-level reader sees the empty storage
    # beneath. C-level readers that take a list's storage directly (json's encoder, str.join, PySequence_Fast) would
    # see it empty: none is given an M list value (grep at this commit); ``plain`` is the conversion for one.

    def __contains__(self, value: Any) -> bool:
        return value in self.items()

    def __reversed__(self):
        return reversed(self.items())

    def index(self, *args: Any) -> int:
        return self.items().index(*args)

    def count(self, value: Any) -> int:
        return self.items().count(value)

    def copy(self) -> list:
        return self.items()

    def __mul__(self, n: Any) -> list:
        return self.items() * n

    __rmul__ = __mul__

    def __lt__(self, other: Any) -> bool:
        return self.items() < _items(other)

    def __le__(self, other: Any) -> bool:
        return self.items() <= _items(other)

    def __gt__(self, other: Any) -> bool:
        return self.items() > _items(other)

    def __ge__(self, other: Any) -> bool:
        return self.items() >= _items(other)

    def __reduce_ex__(self, protocol: Any) -> Any:     # copy.copy, copy.deepcopy, pickle: the items as a plain list
        return (list, (self.items(),))

    def _freeze(self) -> "SelectedList":
        """A mutation (never one of M's, whose lists are immutable) applies to the items as read now."""
        list.extend(self, self.items())
        self.__class__ = _FrozenList
        return self


class _FrozenList(list):
    """A SelectedList after a mutation: an ordinary list of the items it held."""


def _mutator(name: str) -> Callable:
    def method(self: SelectedList, *args: Any, **kwargs: Any) -> Any:
        return getattr(self._freeze(), name)(*args, **kwargs)
    method.__name__ = name
    return method


for _name in ("append", "extend", "insert", "pop", "remove", "reverse", "sort", "clear",
              "__setitem__", "__delitem__", "__iadd__", "__imul__"):
    setattr(SelectedList, _name, _mutator(_name))


def _items(other: Any) -> Any:
    return other.items() if isinstance(other, SelectedList) else other


def plain(value: Any) -> Any:
    """A List.Select's list as an ordinary list of its items (its failure raised), for a C-level reader; any other
    value as itself."""
    return value.items() if isinstance(value, SelectedList) else value


def element(items: list, i: int) -> Any:
    """Item i of a list, reading only it (M53), or MISSING past the end; a List.Select's list enumerates to it."""
    if isinstance(items, SelectedList):
        return items.element(i)
    return force_keep(items[i]) if i < len(items) else MISSING     # the item's object (MD24)

_INT32_MAX = 2 ** 31 - 1


def _error(message: str, detail: Any = None) -> MError:
    return MError("Expression.Error", message, detail)


def _cast(value: Any, type_name: str) -> MError:
    from .dates import cast_error
    return cast_error(value, type_name)


def _as(value: Any, cls: type, type_name: str) -> Any:
    value = force(value)
    if not isinstance(value, cls):
        raise _cast(value, type_name)
    return value


def _equal(a: Any, b: Any) -> bool:
    from .evaluate import _equal as equal
    return equal(a, b)


# --- comparers ---------------------------------------------------------------------------------------------------------

def culture_case(fn: Function) -> Optional[tuple[Optional[str], bool]]:
    """The culture and case a comparer function reports, or None for a function that isn't one. A comparer may
    carry ``culture_case`` itself; the library's Comparer.Ordinal and Comparer.OrdinalIgnoreCase are known by name."""
    given = getattr(fn, "culture_case", None)
    if given is not None:
        return given
    if fn.node is None and fn.name == "Comparer.Ordinal":
        return None, False
    if fn.node is None and fn.name == "Comparer.OrdinalIgnoreCase":
        return None, True
    return None


def _upper(s: str) -> str:
    """Ordinal ignore-case's key: each character upper-cased alone (a simple case mapping, never one to many)."""
    return "".join(u if len(u := c.upper()) == 1 else c for c in s)


def _comparer_equality(fn: Function) -> Optional[Callable[[Any, Any], bool]]:
    """The equality a comparer function exposes (M5): text by its ordinal rule, any other kinds by the default."""
    cc = culture_case(fn)
    if cc is None:
        return None
    culture, ignore_case = cc
    if culture is not None:
        raise refused(_error(f"A culture comparer ({culture}) isn't supported yet.", fn))

    def equal(a: Any, b: Any) -> bool:
        if isinstance(a, str) and isinstance(b, str):
            return _upper(a) == _upper(b) if ignore_case else a == b
        return _equal(a, b)
    return equal


def _boolean_call(fn: Function) -> Callable[[Any, Any], bool]:
    """A function called as f(item, value), its result logical (M6)."""
    def equal(a: Any, b: Any) -> bool:
        r = force(fn.invoke([a, b]))
        if not isinstance(r, bool):
            raise _cast(r, "Logical")
        return r
    return equal


def _keyed(selector: Function, equal: Callable[[Any, Any], bool]) -> Callable[[Any, Any], bool]:
    """Both sides' keys compared (M4); the value's key is computed again for every item."""
    return lambda a, b: equal(force(selector.invoke([a])), force(selector.invoke([b])))


def equation_criteria(criteria: Any) -> Callable[[Any, Any], bool]:
    """An equation criteria as an equality (M3-M8): null the default; a one-parameter function a key selector; a
    comparer its own equality; another function a logical call; {keySelector, comparer} both."""
    criteria = force(criteria)
    if criteria is None:
        return _equal
    if isinstance(criteria, Function):
        if criteria.max_args == 1:
            return _keyed(criteria, _equal)
        return _comparer_equality(criteria) or _boolean_call(criteria)
    if isinstance(criteria, list) and len(criteria) == 2 and force(criteria[1]) is not None:
        second = _as(criteria[1], Function, "Function")
        equal = _comparer_equality(second) or _boolean_call(second)
        return _keyed(_as(criteria[0], Function, "Function"), equal)    # its parameter count isn't checked (M7)
    raise _error("The specified comparer doesn't have the correct format.", criteria)


# --- lists ---------------------------------------------------------------------------------------------------------------

def _list_contains(items: Any, value: Any, criteria: Any = None) -> bool:
    items = _as(items, list, "List")
    equal = equation_criteria(criteria)              # before any item is read (M2)
    for item in items:
        if equal(force(item), value):                # an error item before the match raises (M10)
            return True
    return False


def _list_first(items: Any, default: Any = None) -> Any:
    items = _as(items, list, "List")
    for item in items:                               # only the first item is read, once (M14, M15)
        return force_keep(item)                      # the item's object; the default as given (MD37)
    return default


def _list_select(items: Any, selection: Any) -> list:
    """The items the selection keeps, tested when the list is read, again on every read (M19)."""
    items = _as(items, list, "List")
    selection = _as(selection, Function, "Function")
    out = SelectedList(items, selection)
    column = getattr(items, "_column_item", None)
    if column is not None:                               # TY10: a column list folds, a new {column type}
        from .list_types import column_item, new_list_type, once
        out._column_item = column
        out._list_type = once(lambda: new_list_type(column_item(items)))
    return out


# --- Table.TransformColumns --------------------------------------------------------------------------------------------

def _missing_field(value: Any) -> int:
    value = force(value)
    if value is None:
        return MISSING_ERROR
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _cast(value, "Number")
    if value not in (MISSING_ERROR, MISSING_IGNORE, MISSING_USE_NULL):
        raise _error("The value for a 'MissingField.Type' enumeration was not one of the allowed values: "
                     "'MissingField.Error, MissingField.Ignore, MissingField.UseNull'.", value)
    return int(value)


_TABLE, _LIST = MType("table"), MType("list")
_INT32 = MType("number", True, facet="Int32.Type")

# Every library function's declared return type (M28), as Power Query declares it: a native function's is its
# constructor's, an M-defined one's its "as" clause (none: any). Python.Execute's isn't in the engine (the host
# defines it), so a column it makes without a type is refused.
DECLARED_RETURNS: dict[str, MType] = {
    "#date": MType("date"), "#datetime": MType("datetime"), "#datetimezone": MType("datetimezone"),
    "#time": MType("time"), "#duration": MType("duration"), "#table": ANY,
    "Binary.Decompress": MType("binary", True), "Binary.FromText": MType("binary", True),
    "Csv.Document": _TABLE, "Excel.Workbook": _TABLE, "File.Contents": MType("binary"), "Json.Document": ANY,
    "Web.Contents": MType("binary"),
    "Parquet.Document": ANY,
    "Date.Year": _INT32, "Date.Month": _INT32, "Date.Day": _INT32, "Date.QuarterOfYear": _INT32,
    "Date.WeekOfYear": _INT32, "Date.DayOfWeek": MType("number", True, facet="Day.Type"),
    "Date.StartOfWeek": ANY, "Date.EndOfWeek": ANY, "Date.ToText": MType("text", True),
    "Duration.TotalDays": MType("number", True),
    # #407: Library.cs's declared return types (Duration.Seconds is a Number, the other parts Int32)
    "Duration.Hours": _INT32, "Duration.Minutes": _INT32, "Duration.Seconds": MType("number", True),
    "Duration.TotalHours": MType("number", True), "Duration.TotalMinutes": MType("number", True),
    "Duration.TotalSeconds": MType("number", True), "Duration.ToText": MType("text", True), "Time.Hour": _INT32,
    "Time.ToText": MType("text", True), "DateTime.ToText": MType("text", True),
    "List.Contains": MType("logical"), "List.Dates": _LIST, "List.First": ANY, "List.Numbers": _LIST,
    "List.Select": _LIST, "List.Sum": ANY,
    "Splitter.SplitByNothing": MType("function"),
    "Table.AddColumn": _TABLE, "Table.AddIndexColumn": _TABLE, "Table.Buffer": _TABLE, "Table.ColumnNames": _LIST,
    "Table.Combine": _TABLE, "Table.Distinct": _TABLE, "Table.ExpandRecordColumn": _TABLE, "Table.FromColumns": _TABLE,
    "Table.FromList": _TABLE, "Table.FromRows": _TABLE, "Table.Group": _TABLE, "Table.PromoteHeaders": _TABLE,
    "Table.RemoveColumns": _TABLE, "Table.RenameColumns": _TABLE, "Table.RowCount": MType("number"),
    "Table.SelectColumns": _TABLE, "Table.SelectRows": _TABLE, "Table.Sort": _TABLE,
    "Table.TransformColumnNames": _TABLE, "Table.TransformColumnTypes": _TABLE, "Table.TransformColumns": _TABLE,
    "Text.BeforeDelimiter": ANY, "Text.From": MType("text", True), "Text.PadStart": MType("text", True),
    "Text.ToBinary": MType("binary", True),
    # the covid batch's dates and joins (resolved at the merge, 2026-12-01; ExpandTableColumn from its M source)
    "Date.From": MType("date", True), "DateTime.LocalNow": MType("datetime"), "DateTime.FixedLocalNow": MType("datetime"),
    "Duration.Days": _INT32, "Table.ExpandTableColumn": _TABLE, "Table.Join": _TABLE, "Table.NestedJoin": _TABLE,
    "Table.RemoveRowsWithErrors": _TABLE, "Table.SelectRowsWithErrors": _TABLE,
    # the covid batch's text functions (resolved at the merge, 2026-12-01)
    "Comparer.Equals": MType("logical"), "Comparer.FromCulture": MType("function"), "Comparer.Ordinal": MType("number"),
    "Comparer.OrdinalIgnoreCase": MType("number"), "Text.Combine": MType("text"), "Text.Replace": MType("text", True),
    "Replacer.ReplaceText": MType("text", True), "Text.Start": MType("text", True), "Text.Trim": MType("text", True),
    "Text.Contains": MType("logical", True), "Replacer.ReplaceValue": ANY, "Table.ReplaceValue": _TABLE,
}
NOT_DECLARED = frozenset({"Python.Execute"})


def _declared_type(fn: Function) -> MType:
    """A function's declared return type (M28, M30): ``each`` is any; a library function's as Power Query declares
    it; one not known yet is refused, never guessed."""
    if fn.returns is not None:
        return fn.returns
    if fn.node is not None:
        return ANY
    if fn.name in DECLARED_RETURNS:
        return DECLARED_RETURNS[fn.name]
    raise refused(_error(f"The column type of a transform by {fn.name} isn't known yet; give its type."))


def _column_type(fn: Function, given: Any) -> MType:
    if given is _NO_TYPE:
        return _declared_type(fn)
    t = force(given)                                 # ascribed, never checked against the values (M28)
    if not isinstance(t, MType):
        raise _cast(t, "Type")
    return t


_READS = object()


def _without_cell(fn: Any, name: Any, row: Optional[dict] = None) -> Any:
    """M35 (measured 2026-12-01, #105d): the transformed column is added as ``each fn(_[name])``, an expression the
    query normalizer folds and inlines (MN3, MN7, MN17); when that leaves a constant, the cell is never read.
    ``_READS`` otherwise."""
    if not isinstance(fn, Function) or fn.closure is None or not isinstance(name, str):
        return _READS
    from . import ast
    from .normalize import Const, normalize
    each = ast.Function([ast.Parameter("_")], None,
                        ast.Invoke(Const(fn), [ast.FieldAccess(ast.Identifier("_"), name)]), True)
    body = normalize(each, fn.closure[0], row=row).body   # an error leaves the normalizer: the table fails (#105e, e_B_N4)
    return body.value if isinstance(body, Const) else _READS


def _transformed(fn: Function, cell: Any, value: Any = _READS) -> Any:
    """One cell: an error cell stays its error unless the normalized call never reads it (``value``, M35); a
    failing call fails this cell only (M34, M36)."""
    if value is not _READS:                          # the normalized generator is a constant: no cell is read
        return value
    if isinstance(cell, CellError):
        return cell
    try:
        return fn.invoke([cell])
    except MError as e:
        return CellError(e)


def _transform_columns(table: Any, operations: Any, default: Any = None, missing: Any = None) -> Table:
    t = _as(table, Table, "Table")
    operations = _as(operations, list, "List")
    default = force(default)
    if default is not None and not isinstance(default, Function):
        raise _cast(default, "Function")
    mode = _missing_field(missing)
    ops = _aggregations(operations)                  # the single-pair form and each operation (M26, M27)
    seen: set[str] = set()
    for name, _, _ in ops:                           # M29, missing columns too
        if name in seen:
            raise _error(f"The field '{name}' already exists in the record.", Record.of({"Name": name, "Value": None}))
        seen.add(name)
    columns = list(t.columns)
    by_column: dict[int, tuple[Function, Any]] = {}
    appended: list[str] = []
    for name, fn, given in ops:
        if name in columns:                          # ordinal (M31)
            by_column[columns.index(name)] = (fn, given)
        elif mode == MISSING_ERROR:
            raise _error(f"The column '{name}' of the table wasn't found.", name)
        elif mode == MISSING_USE_NULL:
            appended.append(name)                    # all null, never transformed (M32)

    by_name = {columns[i]: plan for i, plan in by_column.items()}

    def plan(name: str) -> Optional[tuple[Function, Any]]:
        if name in by_name:
            return by_name[name]
        return None if default is None else (default, _NO_TYPE)
    return _replaced(t, plan, appended)


def _replaced(t: Table, plan: Callable[[str], Optional[tuple[Function, Any]]], appended: list[str]) -> Table:
    """ReplaceColumns (``TV`` 1094-1145): AddColumns of the transformed columns, each ``each f(_[column])`` (the
    TransformColumnFunctionValue's expression: it reads its own column only, whatever ``f`` is), then a projection
    putting them in place, then the missing columns as nulls. A selection over it is AddColumnsQuery.SelectColumns:
    the input narrowed to the input columns it keeps, the transforms made again over that (``transformed``; Desktop
    measured 2026-12-01, #105e ``e_x1_tc_extra_selected``)."""
    columns = list(t.columns)
    plans = [plan(n) for n in columns]

    def load() -> Table:
        # M35: each transform's `each fn(_[c])` is normalized once, with the table's query, before any row is read
        # (the call site in Desktop's AddColumns not traced; e_B_N4 measured the error case)
        from .table_ops import cheap_row
        row = cheap_row(t)                           # AddColumnsQuery's generators, over the input's row
        consts = [_READS if p is None else _without_cell(p[0], n, row) for p, n in zip(plans, columns)]
        out = []
        for r in t.rows:                             # transformed columns stay in place (M33)
            if isinstance(r, ErrorRow):              # ReplaceColumns is row-wise (``TV`` 1094-1123): over a row
                out.append(keep_row(r, [*r, *[None] * len(appended)]))   # error nothing runs, the row stays one
                continue
            row = [c if p is None else _transformed(p[0], c, k) for p, c, k in zip(plans, r, consts)]
            out.append(row + [None] * len(appended))
        return Table(columns + appended, out, [ANY] * (len(columns) + len(appended)))

    def types() -> list[MType]:
        kept = [ty if p is None else _column_type(*p) for p, ty in zip(plans, t.types)]
        return kept + [NULL_TYPE] * len(appended)

    names = columns + appended
    out = LazyTable(load, lambda: list(names), types)
    out.transformed = (t, lambda base: _replaced(base, plan, appended))   # type: ignore[attr-defined]
    return out


# --- Table.TransformColumnNames --------------------------------------------------------------------------------------

_NAME_OPTIONS = ("Comparer", "MaxLength")


def _utf16_cut(s: str, length: int) -> str:
    """The first ``length`` UTF-16 code units (a surrogate pair may be split, M41)."""
    units = s.encode("utf-16-le", "surrogatepass")
    if len(units) <= 2 * length:
        return s
    return units[:2 * length].decode("utf-16-le", "surrogatepass")


def _name_options(options: Any) -> tuple[int, Callable[[str], str]]:
    options = force(options)
    if options is None:
        options = Record({})
    if not isinstance(options, Record):
        raise _cast(options, "Record")
    for key in options.fields:                       # M40
        if key not in _NAME_OPTIONS:
            raise _error(f"'{key}' isn't a valid Table.TransformColumnNames option. Valid options are:\n"
                         + ", ".join(sorted(_NAME_OPTIONS)), None)
    max_length = _INT32_MAX
    if "MaxLength" in options:                       # M41
        from .dates import _int32
        max_length = _int32(force(options["MaxLength"]))
        if max_length < 0:
            raise _error("Maximum length of column names can't be negative.", max_length)
    key: Callable[[str], str] = lambda s: s
    if "Comparer" in options:                        # M42: null isn't skipped
        fn = _as(options["Comparer"], Function, "Function")
        cc = culture_case(fn)
        if cc is None:
            raise _error("The specified comparer does not support culture sensitive comparisons.", fn)
        culture, ignore_case = cc
        if culture is not None:
            raise refused(_error(f"A culture comparer ({culture}) isn't supported yet.", fn))
        if ignore_case:
            key = _upper
    return max_length, key


def _unique_name(wanted: str, max_length: int, taken: set[str], key: Callable[[str], str]) -> str:
    """The name cut to the length, else the first free of base1..base9, base1..base99, ..., the base cut to leave
    room for the digits (M44); none free fails (M45)."""
    name = _utf16_cut(wanted, max_length)
    if key(name) not in taken:
        return name
    for digits in range(1, max_length + 1):
        base = _utf16_cut(wanted, max_length - digits)
        for j in range(1, 10 ** digits):
            candidate = f"{base}{j}"
            if key(candidate) not in taken:
                return candidate
    raise _error("Unique column names could not be created with given name generator and options.", wanted)


def _transform_column_names(table: Any, generator: Any, options: Any = None) -> Table:
    t = _as(table, Table, "Table")
    generator = _as(generator, Function, "Function")
    max_length, key = _name_options(options)
    taken: set[str] = set()
    final: dict[int, str] = {}
    wanted: dict[int, str] = {}
    for i, old in enumerate(t.columns):              # every name generated first, in order (M43)
        new = force(generator.invoke([old]))
        if not isinstance(new, str):
            raise _cast(new, "Text")
        new = _utf16_cut(new, max_length)
        if new == old and key(old) not in taken:     # an unchanged name claims itself first (M44, M46)
            final[i] = new
            taken.add(key(new))
        else:
            wanted[i] = new
    for i, new in wanted.items():
        final[i] = _unique_name(new, max_length, taken, key)
        taken.add(key(final[i]))
    columns = [final[i] for i in range(len(t.columns))]
    if columns == list(t.columns):
        return t                                     # the same table (M47)
    every = list(range(len(columns)))                # one rename at once: swaps allowed (M47); read lazily, each
    return LazyTable(lambda: Table(columns, [project_row(r, every) for r in t.rows], [ANY] * len(columns)),
                     lambda: list(columns), lambda: list(t.types))      # as it is (``TV`` 785-819; B-S3, A-N5)


def _fn(name: str, call: Callable[..., Any], lo: int, hi: int) -> Function:
    return Function(name, call, lo, hi)


COVID_LISTS: dict[str, Any] = {
    "List.Contains": _fn("List.Contains", _list_contains, 2, 3),
    "List.First": Function("List.First", _list_first, 1, 2, keeps=True),
    "List.Select": _fn("List.Select", _list_select, 2, 2),
    "Table.TransformColumns": _fn("Table.TransformColumns", _transform_columns, 2, 4),
    "Table.TransformColumnNames": _fn("Table.TransformColumnNames", _transform_column_names, 2, 3),
}
