"""Record.FieldNames, the Number constants, List.Distinct, Table.ToRecords, Table.Column, Value.ReplaceType,
Number.Random(Between), DateTimeZone/DateTime.FromFileTime, Number.IntegerDivide and Date.AddDays, as Power Query
evaluates them (pivot-studio #105, the sixth batch; the rule ids are the audit's HX1-HX66).

``DistinctList`` is List.Distinct's list (HX15-HX17): nothing runs at the call but resolving the criteria; each read
enumerates the source again with a new set, the first occurrence kept; any failure (an error item, a key selector's
error, an error met while hashing a nested value) ends the enumeration, as List.Select's does.

Known differences: a list carries no item type (HX4, HX20, HX32: ``Value.Type`` of these lists is ``type list``, as of
every list the fork makes); Value.ReplaceType to a primitive type with a facet (``Int64.Type``) is refused, since the
fork's numbers carry no ascribed type; times keep 1 µs, not 100 ns (FromFileTime's last digit); the engine zone's
offset before 2008 is refused for a zone Windows can't name (HL53, #380).
"""
from __future__ import annotations

import copy
import datetime as dt
import math
import random
from decimal import localcontext
from typing import Any, Optional

from pbix_mcp.m import ticks as T

from .covid_lists import SelectedList
from .dates import _int32, cast_error
from .helpers import _KIND_NAMES, _whole_minutes, _windows_rules, engine_zone
from .lists import _DEC_MAX, PRECISION_DECIMAL, PRECISION_DOUBLE, _to_decimal
from .values import (  # TY31, TY34, MD25
    CellError,
    DoubleDecimal,
    ErrorRow,
    Function,
    MError,
    MetaLogical,
    MetaNull,
    MType,
    Record,
    Table,
    Thunk,
    ascribe_number,
    ascribe_text,
    bare,
    decimal_number,
    force,
    force_keep,
    kind_of,
    plain_type,
    refused,  # noqa: E402  (#399: refusals aren't M errors)
)


def _err(message: str, detail: Any = None, reason: str = "Expression.Error") -> MError:
    return MError(reason, message, detail)


def _is_number(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _number(v: Any, nullable: bool = False) -> Any:
    v = force(v)
    if v is None and nullable:
        return None
    if not _is_number(v):
        raise cast_error(v, "Number")
    return v


# --- Record.FieldNames (HX1-HX5) ------------------------------------------------------------------------------------

def _field_names(record: Any) -> list:
    record = force(record)
    if not isinstance(record, Record):
        raise cast_error(record, "Record")               # HX1: not nullable
    from .list_types import TEXT_LIST, TypedList
    return TypedList(record.fields, TEXT_LIST)          # HX2: keys in order, no value read; TY2: the shared {text}


# --- List.Distinct (HX8-HX22) ---------------------------------------------------------------------------------------

def _read_all(v: Any) -> None:
    """HX19: hashing a list, record or table reads every item, field and cell (a nested error raises)."""
    if isinstance(v, list):
        for x in v:
            _read_all(force(x))
    elif isinstance(v, Record):
        for name in v.fields:
            _read_all(v[name])
    elif isinstance(v, Table):
        for row in v.rows:
            if isinstance(row, ErrorRow):
                raise row.error
            for cell in row:
                _read_all(force(cell))


class _Default:
    """The strict default equality (HX10, V5) and a bucket agreeing with it."""

    @staticmethod
    def equals(a: Any, b: Any) -> bool:
        from .evaluate import _equal
        return _equal(a, b)

    @staticmethod
    def bucket(v: Any) -> Any:
        from .table_ops import _bucket
        return _bucket(v)


def _library_comparer(f: Function) -> Any:
    from .text import Comparer
    if isinstance(f, Comparer):
        return f                                         # HX12: its equals / bucket
    raise _err("A custom comparer cannot be used in this context.", f)   # HX13


def _as_function(v: Any) -> Function:
    v = force(v)
    if not isinstance(v, Function):
        raise cast_error(v, "Function")
    return v


def _distinct_criteria(criteria: Any) -> tuple[Optional[Function], Any]:
    """HX9-HX14, at the call: (key selector or None, equality with ``equals`` and ``bucket``)."""
    from .text import Comparer
    criteria = force(criteria)
    if criteria is None:
        return None, _Default
    if isinstance(criteria, Function):
        if isinstance(criteria, Comparer):
            return None, criteria
        if criteria.max_args == 1:                       # HX11: ParameterCount == 1, a key selector
            return criteria, _Default
        raise _err("A custom comparer cannot be used in this context.", criteria)   # HX13
    if isinstance(criteria, list) and len(criteria) == 2 and force(criteria[1]) is not None:
        equality = _library_comparer(_as_function(criteria[1]))
        return _as_function(criteria[0]), equality       # HX14: the selector whatever its parameter count
    raise _err("The specified comparer doesn't have the correct format.", criteria)


class DistinctList(SelectedList):
    """List.Distinct's list (HX15-HX19): every read enumerates the source with a new set; the first occurrence of
    each value is kept, in source order; any failure ends the enumeration (yielded as a ``CellError``)."""

    def __init__(self, source: list, selector: Optional[Function], equality: Any):
        super().__init__(source, selector)               # type: ignore[arg-type]
        self._equality = equality

    def __iter__(self):
        seen: dict[Any, list] = {}
        selector, eq = self._selection, self._equality
        for item in self._source:
            try:
                value = force_keep(item)                 # HX16: an error item ends it; the item kept (MD37)
                key = bare(value) if selector is None else force(selector.invoke([value]))
                _read_all(key)                           # HX19
                group = seen.setdefault(eq.bucket(key), [])
                if any(eq.equals(key, other) for other in group):
                    continue
            except MError as e:
                yield CellError(e)
                return
            group.append(key)
            yield value

    def __repr__(self) -> str:
        return f"DistinctList({self._source!r})"

    __hash__ = None  # type: ignore[assignment]


def _list_distinct(items: Any, criteria: Any = None) -> DistinctList:
    items = force(items)
    if not isinstance(items, list):
        raise cast_error(items, "List")                  # HX8: not nullable
    selector, equality = _distinct_criteria(criteria)    # HX9: resolved at the call
    from .list_types import column_item, list_type_of, new_list_type, once
    out = DistinctList(items, selector, equality)
    column = getattr(items, "_column_item", None)
    if column is not None and force(criteria) is None:  # TY10: a column list folds, a new {column type}
        out._column_item = column
        out._list_type = once(lambda: new_list_type(column_item(items)))
    else:
        out._list_type = lambda: list_type_of(items)     # HX20, TY8: the source's type object
    return out


# --- List.Union (#400; Library.cs UnionFunctionValue, BagOperationFunctionValue) -----------------------------------

class _Bag:
    """A Dictionary<Value, int> under the criteria's comparer: each value's count, keys in insertion order."""

    def __init__(self, equality: Any):
        self._eq, self._buckets, self.entries = equality, {}, []

    def _find(self, key: Any) -> Optional[list]:
        return next((e for e in self._buckets.get(self._eq.bucket(key), ()) if self._eq.equals(key, e[0])), None)

    def count(self, key: Any) -> int:
        e = self._find(key)
        return 0 if e is None else e[1]

    def set(self, key: Any, n: int) -> None:
        e = self._find(key)
        if e is None:
            e = [key, 0]
            self._buckets.setdefault(self._eq.bucket(key), []).append(e)
            self.entries.append(e)
        e[1] = n


class UnionList(SelectedList):
    """List.Union's list (#400), lazy as Desktop's StreamedListValue: every read counts each list's values (a bag per
    list), merges the bags keeping each value's larger count (the first bag's keys, then the second's), then
    enumerates the lists combined, yielding each item while its value's count lasts: first appearance order, the
    items themselves (metadata kept). A failure counting (an item not a list, an error item, the selector's error)
    ends the enumeration before its first item (yielded as a ``CellError``)."""

    def __init__(self, lists: list, selector: Optional[Function], equality: Any):
        super().__init__(lists, selector)               # type: ignore[arg-type]
        self._equality = equality

    def _key(self, value: Any) -> Any:
        key = bare(value) if self._selection is None else force(self._selection.invoke([value]))
        _read_all(key)                                   # the comparer hashes it (HX19)
        return key

    def __iter__(self):
        try:
            lists, bag = [], None
            for item in self._source:                    # GetEnumerator: the bags, before any item
                lst = force(item)
                if not isinstance(lst, list):
                    raise cast_error(lst, "List")        # list.Value.AsList
                lists.append(lst)
                counts = _Bag(self._equality)
                for x in lst:
                    key = self._key(force_keep(x))
                    counts.set(key, counts.count(key) + 1)
                if bag is None:
                    bag = counts
                else:                                    # Union: a new bag over bag1.Keys.Concat(bag2.Keys), each
                    merged = _Bag(self._equality)        # the larger count (a key equal to nothing, #nan, once each)
                    for key, _ in [*bag.entries, *counts.entries]:
                        merged.set(key, max(bag.count(key), counts.count(key)))
                    bag = merged
        except MError as e:
            yield CellError(e)
            return
        for lst in lists:                                # ListValue.Combine(lists)
            for x in lst:
                try:
                    value = force_keep(x)
                    key = self._key(value)
                except MError as e:
                    yield CellError(e)
                    return
                n = bag.count(key)
                if n > 0:
                    bag.set(key, n - 1)
                    yield value

    def __repr__(self) -> str:
        return f"UnionList({self._source!r})"

    __hash__ = None  # type: ignore[assignment]


def union_list(lists: Any, criteria: Any = None) -> UnionList:
    """List.Union(lists as list, optional equationCriteria): the criteria resolved at the call, as List.Distinct's
    (ListEquationCriteria.CreateEqualityComparer, a hash required)."""
    lists = force(lists)
    if not isinstance(lists, list):
        raise cast_error(lists, "List")                  # TypeValue.List: not nullable
    selector, equality = _distinct_criteria(criteria)
    return UnionList(lists, selector, equality)


# --- Table.ToRecords, Table.Column (HX23-HX32) ----------------------------------------------------------------------

def _table(v: Any) -> Table:
    v = force(v)
    if not isinstance(v, Table):
        raise cast_error(v, "Table")
    return v


def _row_record(t: Table, row: list) -> Any:
    """A row as a record: an error cell fails only its own field (HX25); a row that is an error is that item's."""
    if isinstance(row, ErrorRow):
        return CellError(row.error)
    fields = {}
    for name, cell in zip(t.columns, row):
        fields[name] = Thunk(_raiser(cell.error)) if isinstance(cell, CellError) else Thunk.of(cell)
    return Record(fields)


def _raiser(error: MError):
    def raise_it() -> Any:
        raise error
    return raise_it


def _to_records(table: Any) -> list:
    t = _table(table)                                    # HX23
    from .helpers import value_type
    from .list_types import TypedList, new_list_type, row_of
    rows = [_row_record(t, row) for row in t.rows]       # HX24
    return TypedList(rows, new_list_type(row_of(value_type(t))))   # TY4: a new {row type}


def _table_column(table: Any, column: Any) -> list:
    t = _table(table)                                    # HX28: the table first, then the name
    column = force(column)
    if not isinstance(column, str):
        raise cast_error(column, "Text")
    i = t.index(column)                                  # HX30: at the call, the name as detail
    from .list_types import ColumnList
    return ColumnList([row[i] for row in t.rows], t.types[i])   # HX31; TY5: a new {column type}


# --- Value.ReplaceType (HX33-HX42) ----------------------------------------------------------------------------------

_SAME_KIND = "We cannot convert the specified value to the specified type."


def _same_kind(value: Any, t: MType) -> MError:
    return _err(_SAME_KIND, Record.of({"Value": value, "Type": t}))


def _other_kind(value: Any, t: MType) -> MError:
    name = _KIND_NAMES[t.kind]
    if kind_of(value) == "type":                         # HX41: a type value's own text
        return _err(f"We cannot convert Type to {name} type.", Record.of({"Value": value, "Type": t}))
    return cast_error(value, name)


def cast_type_mismatch(value: Any, t: MType) -> MError:
    """ValueException.CastTypeMismatch(value, type), Value.As's failure (pivot-studio #393): the value's kind against
    the type's, the texts by kind, and Detail ``[Value, Type]`` holding the type object itself
    (an optional parameter's ``nullable T`` too)."""
    name = _KIND_NAMES[t.kind]
    kind = kind_of(bare(value))
    if kind == t.kind:                                   # no value is of kind Any
        return _same_kind(value, t)
    if kind == "type":
        return _other_kind(value, t)
    e = cast_error(value, name)
    return MError(e.reason, e.message, Record.of({"Value": value, "Type": t}))


_PRIMITIVE =frozenset({"logical", "number", "text", "date", "datetime", "datetimezone", "time", "duration", "binary"})


def _replace_type(value: Any, t: Any) -> Any:
    """Value.ReplaceType: ``v.As(T).NewType(T)``; every kind's NewType keeps the value's metadata (MD25)."""
    from .metadata import is_empty, meta_of, new_meta, subtract
    value = force_keep(value)
    m = meta_of(value)
    plain = subtract(bare(value))
    try:
        out = _replace_type_core(plain, t)               # As(T) on the value; its metadata put back below
    except MError as e:                                  # v.As(T)'s error holds v itself: [Value = v, …]
        d = e.detail
        if plain is not value and isinstance(d, Record) and "Value" in d.fields and d.fields["Value"].get() is plain:
            e.detail = Record({**d.fields, "Value": Thunk.of(value)})
        raise
    if is_empty(m):
        return out                                       # a null: NullValue.New(empty, type) is the Instance (#402)
    if out is None:                                      # NewType(T): New(meta, T), the type object kept (MD25)
        t = force(t)
        return MetaNull(m, None if plain_type(t) else t)
    return new_meta(out, m)


def _replace_type_core(value: Any, t: Any) -> Any:
    t = force(t)
    if not isinstance(t, MType):
        raise cast_error(t, "Type")                      # HX33: not nullable
    value = force(value)
    kind = kind_of(value)
    if t.kind in ("any", "anynonnull"):                  # HX34
        raise _other_kind(value, t)
    if kind == "null":                                   # HX35: only type null
        if t.kind != "null":
            raise _other_kind(value, t)
        return None
    if kind != t.kind:
        raise _other_kind(value, t)
    if kind == "type":                                   # HX40
        return value
    if kind in _PRIMITIVE:
        if t.nullable:
            raise _same_kind(value, t)                   # HX35: a non-null value, a nullable type
        if kind == "number":
            return ascribe_number(value, t)              # TY31
        if kind == "text":
            return ascribe_text(value, t)                # TY34
        if kind == "logical":                           # LogicalValue.New(meta, type): a type object kept (MD25)
            return value if plain_type(t) else MetaLogical(value, None, t)
        if kind == "binary":                             # MetaTypeBinaryValue (MD8, MD25)
            from .metadata import binary_with
            return binary_with(value, None, None if plain_type(t) else t)
        from .metadata import _instant
        return _instant(value, None, None if plain_type(t) else t)   # DateValue.New and the like (MD25)
    if kind == "list":
        from .list_types import cast_list
        return cast_list(value, t)                       # HX36, TY6: any list type; items not checked
    if kind == "record":                                 # HX37: closed, same count, none optional; names by position
        names = [n for n, _ in (t.fields or ())]
        if t.fields is None or t.open or t.optional or len(names) != len(value.fields):
            raise _same_kind(value, t)
        out = Record(dict(zip(names, value.fields.values())))
        out._own_type = t                                # HX42
        return out
    if kind == "table":                                  # HX38: same column count; renamed and retyped by position
        cols = t.fields or ()
        if len(cols) != len(value.columns):
            raise _same_kind(value, t)
        out = Table([n for n, _ in cols], value.rows, [ty for _, ty in cols])
        object.__setattr__(out, "_own_type", t)
        return out
    if kind == "function":                               # HX39
        if t.fields is None:
            raise _err("Function.Type is abstract and has no defined parameters.")
        count, required = len(t.fields), len(t.fields) - len(t.optional)
        if (count, required) != (value.max_args, value.min_args):
            raise _same_kind(value, t)
        out = copy.copy(value)                           # review 2026-12-03: replace() drops a Comparer's culture
        object.__setattr__(out, "_own_type", t)          # and case flags (instance attributes, not fields)
        return out
    raise refused(_err(f"Value.ReplaceType of a {kind} value isn't supported yet."))


# --- Number.Random, Number.RandomBetween (HX43-HX46) ----------------------------------------------------------------

def _random(evaluator: Any) -> Function:
    def call() -> float:
        evaluator._volatile()                            # HX43: W24's guard first
        return random.random()
    return Function("Number.Random", call, 0, 0)


def _random_between(evaluator: Any) -> Function:
    def call(bottom: Any, top: Any) -> Any:
        bottom, top = _number(bottom), _number(top)      # HX45: not nullable
        evaluator._volatile()
        r = random.random()                              # drawn before the check
        if top < bottom:
            raise _err("The 'top' argument cannot be less than 'bottom'.", top)
        return r * (top - bottom) + bottom
    return Function("Number.RandomBetween", call, 2, 2)


# --- DateTimeZone.FromFileTime, DateTime.FromFileTime (HX47-HX52) ---------------------------------------------------

_FILE_TIME_MAX = 2650467743999999999
_FILE_TIME_EPOCH = dt.datetime(1601, 1, 1, tzinfo=dt.timezone.utc)


def _int64(v: Any) -> int:
    """AsInteger64 (HX48): a whole number within Int64, exactly (a decimal kind by its decimal), never rounded."""
    if isinstance(v, DoubleDecimal):
        d = v.decimal
        ok = d == d.to_integral_value() and -2 ** 63 <= d < 2 ** 63
        if ok:
            return int(d)
    elif isinstance(v, int):
        if -2 ** 63 <= v < 2 ** 63:
            return v
    elif math.isfinite(v) and v.is_integer() and -2 ** 63 <= v < 2 ** 63:
        return int(v)
    raise _err("The number is out of range of a 64 bit integer value.", v)


def _from_file_time(evaluator: Any, zoned: bool) -> Function:
    name = "DateTimeZone.FromFileTime" if zoned else "DateTime.FromFileTime"
    word = "DateTimeZone" if zoned else "DateTime"

    def call(file_time: Any) -> Any:
        v = _number(file_time, nullable=True)            # HX47
        if v is None:
            return None
        n = _int64(v)
        if not 0 <= n <= _FILE_TIME_MAX:                 # HX49
            raise _err(f"We couldn't convert to {word}.", v, "DataFormat.Error")
        utc_ticks = T.MDateTime.from_py(_FILE_TIME_EPOCH.replace(tzinfo=None)).ticks + n   # every tick (#407, TK35)
        utc = T.MDateTime(utc_ticks).to_py().replace(tzinfo=dt.timezone.utc)   # the offset read at 1 µs
        zone = engine_zone(evaluator)
        _windows_rules(utc, zone)                        # HX50: a zone Windows can't name, before 2008
        try:
            off = _whole_minutes(utc.astimezone(zone).utcoffset()) // dt.timedelta(minutes=1)   # HX50
            local = T.MDateTimeZone(utc_ticks + off * T.TICKS_PER_MINUTE, off)
        except (OverflowError, MError):                  # HX51: past 9999 on the wall clock, unsettled
            raise refused(_err(f"{name} past the calendar's range isn't supported yet.")) from None
        return local if zoned else T.MDateTime(local.ticks)   # HX52: the wall time
    return Function(name, call, 1, 1)


# --- Number.IntegerDivide (HX53-HX58) -------------------------------------------------------------------------------

def _double_divide(x: float, y: float) -> float:
    """HX56: (x - x % y) / y with C#'s % (fmod: the dividend's sign), so the quotient truncates toward zero."""
    x, y = float(x), float(y)
    if y == 0 or math.isnan(x) or math.isnan(y) or math.isinf(x):
        return math.nan
    r = math.fmod(x, y)
    return (x - r) / y


def _held(q: float) -> Any:
    """A double as the evaluator holds numbers: a whole one within 2^53 as an int, but -0 stays a float (1 / -0)."""
    if q.is_integer() and abs(q) <= 2 ** 53 and not (q == 0 and math.copysign(1.0, q) < 0):
        return int(q)
    return q


def _integer_divide(x: Any, y: Any, precision: Any = None) -> Any:
    x, y = _number(x, nullable=True), _number(y, nullable=True)
    precision = _number(precision, nullable=True)        # HX53: a number-kind enum, any number passes here
    if x is None or y is None:
        return None                                      # HX54: before the enum check
    if precision is not None and precision not in (PRECISION_DOUBLE, PRECISION_DECIMAL):
        raise _err("The value for a 'Precision.Type' enumeration was not one of the allowed values: "
                   "'Precision.Double, Precision.Decimal'.", precision)   # HX55
    if precision != PRECISION_DECIMAL:
        q = _double_divide(x, y)
        return _held(q)
    a, b = _to_decimal(x), _to_decimal(y)                # HX57: both first; NaN, ∞ and past range fail
    if b == 0:
        return _double_divide(x, y)                      # DivideByZeroException: the double formula (NaN)
    with localcontext() as ctx:
        ctx.prec = 120
        q = (a - a % b) / b                              # Decimal's % takes the dividend's sign, as .NET's
        if q == q.to_integral_value():
            q = q.normalize()                            # review 2026-12-03: in this context, never 28 digits'
    if abs(q) > _DEC_MAX:                                # OverflowException: the double result's sign only
        f = _double_divide(x, y)
        return math.nan if math.isnan(f) else math.copysign(math.inf, f) if f else 0
    return decimal_number(q)                             # HX58: a decimal kind


# --- Date.AddDays (HX59-HX65) ---------------------------------------------------------------------------------------

def _add_days(value: Any, days: Any) -> Any:
    days = _number(days)                                 # HX59: not nullable, even when the date is null
    value = force(value)
    if value is None:
        return None                                      # HX60
    n = _int32(days)                                     # HX61
    kind = kind_of(value)
    if kind not in ("date", "datetime", "datetimezone"):
        raise _err("The Date value must contain the Date component.", value)   # HX65
    word = "DateTime" if kind == "datetime" else "Date"  # HX63: a datetimezone's is the Date text
    out_of_range = _err(f"The {word} operation failed because the resulting value falls outside the range of "
                        f"allowed values.")
    if kind == "date":
        try:
            return value + dt.timedelta(days=n)
        except OverflowError:
            raise out_of_range from None
    clock = value.ticks + n * T.TICKS_PER_DAY            # HX62: the wall time moved, the offset kept
    if not 0 <= clock <= T.MAX_DATETIME_TICKS:
        raise out_of_range
    if kind == "datetime":
        return T.MDateTime(clock)
    try:
        return T.MDateTimeZone(clock, value.offset_minutes)
    except MError:                                       # HX64: the UTC instant out of range, unsettled
        raise refused(_err("Date.AddDays past DateTimeOffset's UTC range isn't supported yet.")) from None


HELPERS2: dict[str, Any] = {
    "Record.FieldNames": Function("Record.FieldNames", _field_names, 1, 1),
    "Number.NaN": math.nan,
    "Number.PositiveInfinity": math.inf,
    "Number.NegativeInfinity": -math.inf,
    "Number.Epsilon": math.ulp(0.0),                     # HX6: double.Epsilon, 2^-1074
    "List.Distinct": Function("List.Distinct", _list_distinct, 1, 2),
    "List.Union": Function("List.Union", union_list, 1, 2),
    "Table.ToRecords": Function("Table.ToRecords", _to_records, 1, 1),
    "Table.Column": Function("Table.Column", _table_column, 2, 2),
    "Value.ReplaceType": Function("Value.ReplaceType", _replace_type, 2, 2, keeps=True),   # MD25
    "Number.Random": _random,
    "Number.RandomBetween": _random_between,
    "DateTimeZone.FromFileTime": lambda ev: _from_file_time(ev, True),
    "DateTime.FromFileTime": lambda ev: _from_file_time(ev, False),
    "Number.IntegerDivide": Function("Number.IntegerDivide", _integer_divide, 2, 3),
    "Date.AddDays": Function("Date.AddDays", _add_days, 2, 2),
}

# HX66: each function's declared return type, for a column a transform by it makes (M28)
DECLARED2: dict[str, MType] = {
    "Record.FieldNames": MType("list"), "List.Distinct": MType("list"), "List.Union": MType("list"), "Table.ToRecords": MType("list"),
    "Table.Column": MType("list"), "Value.ReplaceType": MType("any", True), "Number.Random": MType("number"),
    "Number.RandomBetween": MType("number"), "DateTimeZone.FromFileTime": MType("datetimezone", True),
    "DateTime.FromFileTime": MType("datetime", True), "Number.IntegerDivide": MType("number", True),
    "Date.AddDays": MType("any", True),
}
