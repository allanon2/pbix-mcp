"""List.Contains, List.First, List.Select, Table.TransformColumns and Table.TransformColumnNames, as Power Query
evaluates them (pivot-studio #105, the covid batch; the rule ids are the audit's M1-M48).

Lists here are the evaluator's eager lists, whose failed items are ``CellError``s. The short-circuits Power Query's
streamed lists give are kept item by item: List.Contains stops at its first match, List.First reads only the first
item, and List.Select stops at the first item whose test fails, ending its list with that error, so a List.First over
it never sees a later failure, and anything reading that far raises it.

A failed List.Select's list is a ``SelectedList`` ending in its error: an item access past the kept items and an
equality raise that error, as enumerating Power Query's list that far would (``failure``). Its predicate isn't run
again on each read: the same answer, M being pure.

Known differences: a culture comparer (Comparer.FromCulture) is refused; a library function's declared return type is
known only for those in ``DECLARED_RETURNS`` (another one's column type is refused when the table's type is read).
"""
from __future__ import annotations

from typing import Any, Callable, Optional

from .tables import MISSING_ERROR, MISSING_IGNORE, MISSING_USE_NULL
from .table_ops import _NO_TYPE, _aggregations
from .values import ANY, CellError, Function, LazyTable, MError, MType, Record, Table, force

NULL_TYPE = MType("null", True)


class SelectedList(list):
    """List.Select's list whose enumeration failed: the kept items, then the failure as a ``CellError``."""


def failure(items: Any) -> None:
    """Raise the error a failed List.Select's enumeration meets (M19, M20); any other list: nothing."""
    if isinstance(items, SelectedList) and items and isinstance(items[-1], CellError):
        raise items[-1].error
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
        raise _error(f"A culture comparer ({culture}) isn't supported yet.", fn)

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
    return force(items[0]) if items else default     # only the first item is read (M14)


def _list_select(items: Any, selection: Any) -> list:
    """The items the selection keeps (M21: null drops, another non-logical fails). A failure ends the list with
    that error, raised where it is read (M19, M20)."""
    items = _as(items, list, "List")
    selection = _as(selection, Function, "Function")
    kept: list = []
    for item in items:
        try:
            value = force(item)
            keep = force(selection.invoke([value]))
            if keep is not None and not isinstance(keep, bool):
                raise _cast(keep, "Logical")
        except MError as e:
            return SelectedList([*kept, CellError(e)])
        if keep:
            kept.append(value)
    return kept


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
    "Parquet.Document": ANY,
    "Date.Year": _INT32, "Date.Month": _INT32, "Date.Day": _INT32, "Date.QuarterOfYear": _INT32,
    "Date.WeekOfYear": _INT32, "Date.DayOfWeek": MType("number", True, facet="Day.Type"),
    "Date.StartOfWeek": ANY, "Date.EndOfWeek": ANY, "Date.ToText": MType("text", True),
    "Duration.TotalDays": MType("number", True),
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
    raise _error(f"The column type of a transform by {fn.name} isn't known yet; give its type.")


def _column_type(fn: Function, given: Any) -> MType:
    if given is _NO_TYPE:
        return _declared_type(fn)
    t = force(given)                                 # ascribed, never checked against the values (M28)
    if not isinstance(t, MType):
        raise _cast(t, "Type")
    return t


def _transformed(fn: Function, cell: Any) -> Any:
    """One cell: an error cell stays its error (M35); a failing call fails this cell only (M34, M36)."""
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

    def plan(i: int) -> Optional[tuple[Function, Any]]:
        if i in by_column:
            return by_column[i]
        return None if default is None else (default, _NO_TYPE)

    plans = [plan(i) for i in range(len(columns))]

    def load() -> Table:
        out = []
        for r in t.rows:                             # transformed columns stay in place (M33)
            row = [c if p is None else _transformed(p[0], c) for p, c in zip(plans, r)]
            out.append(row + [None] * len(appended))
        return Table(columns + appended, out, [ANY] * (len(columns) + len(appended)))

    def types() -> list[MType]:
        kept = [ty if p is None else _column_type(*p) for p, ty in zip(plans, t.types)]
        return kept + [NULL_TYPE] * len(appended)

    names = columns + appended
    return LazyTable(load, lambda: list(names), types)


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
            raise _error(f"A culture comparer ({culture}) isn't supported yet.", fn)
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
    return Table(columns, [list(r) for r in t.rows], list(t.types))   # one rename at once: swaps allowed (M47)


def _fn(name: str, call: Callable[..., Any], lo: int, hi: int) -> Function:
    return Function(name, call, lo, hi)


COVID_LISTS: dict[str, Any] = {
    "List.Contains": _fn("List.Contains", _list_contains, 2, 3),
    "List.First": _fn("List.First", _list_first, 1, 2),
    "List.Select": _fn("List.Select", _list_select, 2, 2),
    "Table.TransformColumns": _fn("Table.TransformColumns", _transform_columns, 2, 4),
    "Table.TransformColumnNames": _fn("Table.TransformColumnNames", _transform_column_names, 2, 3),
}
