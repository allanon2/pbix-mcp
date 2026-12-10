"""Value.Type, Table.Schema, List.Count, List.Transform, Text.Length, Text.Upper and the DateTimeZone functions, as
Power Query evaluates them (pivot-studio #105, the helpers batch; the rule ids are the audit's HL1-HL84).

Types: a type's name and kind are Power Query's (HL3-HL5); ``type_equal`` is its identity (HL6). A record, table,
list or function type with fields is its own object, so two built apart are never equal.

``TransformedList`` is List.Transform's list (HL31-HL37): nothing runs at the call; each read calls the function
again, item by item; a failing item is that item's error and the enumeration goes on, unless the source's own
enumeration fails (a List.Select's), which ends it.

DateTimeZone: the engine's zone is the evaluator's ``time_zone`` (None: the machine's). A wall time gets its offset
as Windows' ``TimeZoneInfo.GetUtcOffset`` gives it (HL54): the standard offset in the repeated hour and in the
skipped one. A zone Windows names takes Windows' own rules (HL53, zones.py, #380); any other zone keeps the tz database's,
refused before 2008 and wherever its offset isn't whole minutes (a tz database LMT).

Known differences: no type carries facets or metadata (HL8, HL20-HL22: all null, exact for every type the fork
builds); text without an offset parses only in the cultures ``dtparse`` holds, and text naming a zone past the ISO
and sortable forms is refused;
DateTimeZone.FromFileTime isn't ported.
"""
from __future__ import annotations

import datetime as dt
import math
from dataclasses import replace
from typing import Any, Callable, Optional

from . import dtexact, dtparse
from . import ticks as T
from ._culture_casing_data import CULTURE_UPPER, INVARIANT_UPPER
from .covid_lists import MISSING, SelectedList
from .dates import _BadFormat, _custom, _int32, _Unsupported, cast_error
from .metadata import ENUM_TYPES  # noqa: E402
from .values import (
    ANY,
    CellError,
    Function,
    MError,
    MType,
    Record,
    Refusal,  # noqa: E402  (#399: refusals aren't M errors)
    Table,
    force,
    force_keep,
    kind_of,
)

# --- types (HL1-HL8) -------------------------------------------------------------------------------------------

# HL3: the facet types the TypeNames table names; any other facet (Day.Type, Guid.Type, ...) is named by its kind
_FACET_NAMES = frozenset(f"{n}.Type" for n in ("Byte", "Int8", "Int16", "Int32", "Int64", "Decimal", "Currency",
                                                "Percentage", "Single", "Double", "Character"))
_KIND_NAMES = {"action": "Action", "any": "Any", "anynonnull": "Any", "binary": "Binary", "date": "Date",
               "datetime": "DateTime", "datetimezone": "DateTimeZone", "duration": "Duration", "function": "Function",
               "list": "List", "logical": "Logical", "none": "None", "null": "Null", "number": "Number",
               "record": "Record", "table": "Table", "text": "Text", "time": "Time", "type": "Type"}
# HL4: an enum type (Day.Type) reports Number's identity
_ENUM_FACETS = frozenset(ENUM_TYPES)                          # IntEnumTypeValue (HL4); CV26; every group (#401)


def type_kind(t: MType) -> str:
    """Type.Kind (HL5): the kind word; anynonnull's is "any", none's "none"."""
    return "any" if t.kind == "anynonnull" else t.kind


def type_name(t: MType) -> str:
    """Type.Name of a non-nullable type (HL3): a TypeNames facet's own name, else its kind's."""
    if t.facet in _FACET_NAMES and not t.nullable:
        return t.facet
    return f"{_KIND_NAMES[t.kind]}.Type"


def non_nullable(t: MType) -> MType:
    """Type.NonNullable: any is anynonnull; null stays null (it is Null.Type, HL17). A carrier's is its inner
    type's: the metadata dropped (TypeValue.NonNullable), an enum type's too (IntEnumTypeValue.NonNullable is its
    number type; measured z368_enum_params)."""
    inner = t.__dict__.get("_identity")
    if inner is not None:
        return non_nullable(inner)
    if not t.nullable or t.kind == "null":
        return t
    if t.kind == "any":
        return MType("anynonnull", False)
    back = t.__dict__.get("_non_nullable_form")         # a cached nullable form's own object (TY12, TY20)
    return back if back is not None else replace(t, nullable=False)


def type_equal(a: MType, b: MType) -> bool:
    """``=`` on two types (HL6): by identity. A primitive (with its facet; an enum's is Number's) is one object per
    nullability; a record, table, list or function type with fields is a new object each time it is built; a list
    type with an item type is its own object and its nullable form's (TY12, TY14)."""
    a = a.__dict__.get("_identity", a)               # a type with metadata: its inner type's identity (MD32)
    b = b.__dict__.get("_identity", b)
    if a is b:
        return True
    if a.fields is not None or b.fields is not None:
        return False
    fa = None if a.facet in _ENUM_FACETS else a.facet
    fb = None if b.facet in _ENUM_FACETS else b.facet
    return (a.kind, a.nullable, fa, a.ident) == (b.kind, b.nullable, fb, b.ident)


def value_type(value: Any) -> MType:
    """Value.Type (HL9-HL11): the value's own type, never a column's: a number is ``number`` (an Int64.Type cell
    too) unless a type was ascribed to it (TY31, TY34); a list its own type, else ``list`` (TY1); a record a new
    closed record type of ``any`` fields; a table its table type."""
    kind = kind_of(value)                               # an error value raises its own error (HL9)
    if kind == "null":                                  # an ascribed type object on a null with metadata (#402)
        own = getattr(value, "_m_type", None)
        return own if own is not None else MType("null", True)
    if kind == "list":
        from .list_types import list_type_of
        return list_type_of(value)
    if kind in ("number", "text", "logical", "date", "datetime", "datetimezone", "time", "duration", "binary"):
        own = getattr(value, "_m_type", None)           # an ascribed type (TY31, TY34, MD25)
        if own is not None:
            return own
    if kind == "record":
        own = getattr(value, "_own_type", None)         # a Value.ReplaceType record's given type (HX42)
        return own if own is not None else MType("record", fields=tuple((name, ANY) for name in value.fields))
    if kind in ("table", "function"):
        # its own type object, the same at every read (TableValue.Type, FunctionValue.Type): a function's is its
        # signature's, never `type function` (HL11)
        inner = getattr(value, "__dict__", {}).get("_meta_inner")
        if inner is not None:                           # a carrier: Type => table.Type (DelegatingTableValue)
            return value_type(inner)
        own = getattr(value, "_own_type", None)
        if own is None:
            if kind == "table":
                own = MType("table", fields=tuple(zip(value.columns, value.types)))
            else:                                       # a library function: Desktop's signature (#368, measured)
                from .signatures import library_function_type
                own = library_function_type(getattr(value, "name", None))
                if own is None:                         # not measured: its ReturnType, the declared object (#389)
                    from .covid_lists import DECLARED_RETURNS
                    own = MType("function", fields=(), returns=DECLARED_RETURNS.get(getattr(value, "name", None)))
                    object.__setattr__(own, "_unknown_signature", True)
            object.__setattr__(value, "_own_type", own)
        return own
    return MType(kind)


# --- Table.Schema (HL13-HL25) --------------------------------------------------------------------------------------

_NTEXT, _NLOGICAL = MType("text", True), MType("logical", True)
_NINT32, _NINT64 = MType("number", True, facet="Int32.Type"), MType("number", True, facet="Int64.Type")
SCHEMA_COLUMNS = ("Name", "Position", "TypeName", "Kind", "IsNullable", "NumericPrecisionBase", "NumericPrecision",
                  "NumericScale", "IsSigned", "DateTimePrecision", "MaxLength", "IsVariableLength", "NativeTypeName",
                  "NativeDefaultExpression", "NativeExpression", "Description", "IsWritable", "FieldCaption")
SCHEMA_TYPES = (MType("text"), MType("number"), MType("text"), MType("text"), MType("logical"), _NINT32, _NINT32,
                _NINT32, _NLOGICAL, _NINT32, _NINT64, _NLOGICAL, _NTEXT, _NTEXT, _NTEXT, _NTEXT, _NLOGICAL, _NTEXT)


def table_schema(table: Any) -> Table:
    """Table.Schema (HL13-HL25): one row per column, in column order, from the table's type alone (no row is read).
    The facets are null (the fork's types carry none). Description, IsWritable and FieldCaption are read from the
    metadata as Type.TableSchema's M does (MD34): FieldCaption from the table type's Documentation.FieldCaption
    record, else the column type's Documentation.FieldCaption, kept only when it is a text; Description and
    IsWritable from the column type's Documentation.FieldDescription and Documentation.IsWritable, then converted to
    nullable text and logical (Table.TransformColumnTypes: a value of another kind is a refused cell here)."""
    from .metadata import meta_of
    from .values import bare as plain
    if kind_of(table) != "table":
        raise cast_error(table, "Table")                # HL13: `table as table`, not nullable
    table_meta = meta_of(value_type(table))

    def caption_of(name: str, doc: Record) -> Any:     # the FieldCaption column's `each` (TMS M916, M926)
        try:
            captions = table_meta.get_keep("Documentation.FieldCaption") \
                if "Documentation.FieldCaption" in table_meta else None
            if not isinstance(captions, Record):        # As(…, type record, [])
                captions = None
            caption = captions.get_keep(name) if captions is not None and name in captions else None
            if plain(caption) is None:                   # Record.FieldOrDefault(…) ?? [Documentation.FieldCaption]?
                caption = doc.get_keep("Documentation.FieldCaption") if "Documentation.FieldCaption" in doc else None
        except MError as e:
            return CellError(e)
        return caption if isinstance(caption, str) else None          # As(…, type text)
    rows = []
    for i, (name, t) in enumerate(zip(table.columns, table.types)):
        bare = non_nullable(t)
        doc = meta_of(t)
        caption = caption_of(name, doc)
        description = _schema_cell(doc, "Documentation.FieldDescription", str, "text")
        writable = _schema_cell(doc, "Documentation.IsWritable", bool, "logical")
        rows.append([name, i, type_name(bare), type_kind(bare), t.nullable] + [None] * 10
                    + [description, writable, caption])
    return Table(list(SCHEMA_COLUMNS), rows, list(SCHEMA_TYPES))


def _schema_cell(doc: Record, field: str, kind: type, name: str) -> Any:
    """A Documentation field as Type.TableSchema's last step leaves it: null or the value when already of the kind;
    another kind is converted by Text.From/Logical.From there, which needs the evaluation's culture: refused per
    cell (Table.TransformColumnTypes' errors are per cell)."""
    from .values import bare as plain
    if field not in doc:
        return None
    try:
        v = doc.get_keep(field)
    except MError as e:
        return CellError(e)
    b = plain(v)
    if b is None or isinstance(b, kind) and (kind is not bool or isinstance(b, bool)):
        if kind is str and b is not None:                # Text.From of a text: SubtractMetaValue (MD37); a null itself
            from .metadata import subtract
            return subtract(v)
        return v                                         # Logical.From of a logical: the value itself
    try:                                                 # the culture-free conversions
        if kind is bool:
            from .conversions import logical_from
            return logical_from(b)                       # Logical.From: "true", "false", a number
        if isinstance(b, bool):
            return "true" if b else "false"           # Text.From of a logical
    except MError as e:
        return CellError(e)
    # raised, never a cell error: a row-error step or an errors_as_null load would absorb that (#399)
    raise Refusal("Expression.Error", f"Table.Schema: a {kind_of(v)} {field} converted to {name} "
                                      "isn't supported yet (#392, MD34).")


# --- List.Count, List.Transform (HL26-HL39) -----------------------------------------------------------------------

def _list(value: Any) -> list:
    if not isinstance(value, list):
        raise cast_error(value, "List")                 # not nullable (HL26, HL30)
    return value


def list_count(items: Any) -> int:
    """List.Count (HL26-HL27): the items enumerated, none read; a List.Select's failure raises (len reads it)."""
    return len(_list(items))


class TransformedList(SelectedList):
    """List.Transform's list (HL31-HL37): holds no items; each read calls the function on each item reached. An item
    whose source item or call fails is that item's ``CellError`` and the enumeration goes on (HL32, HL33); a
    failure of the source's enumeration (a List.Select's) raises and ends it (HL37). Its count reads no item."""

    failure_ends = False                                 # its CellErrors are items' (HL32)

    def __init__(self, source: list, transform: Function):
        super().__init__(source, transform)

    def _ends(self, item: Any) -> bool:
        """Whether a ``CellError`` from the source is its enumeration failing (a List.Select's), not an item."""
        return isinstance(item, CellError) and getattr(self._source, "failure_ends", False)

    def _read(self, item: Any) -> Any:
        return self._apply(lambda: force_keep(item))     # the item's object, to an M function (MD24)

    def _apply(self, get: Callable[[], Any]) -> Any:
        try:
            return force_keep(self._selection.invoke([get()]))   # one argument (HL34); an error item first (HL33); kept (MD27)
        except MError as e:
            return CellError(e)

    def _locate(self, i: int) -> Any:
        """A reader of item i, the source enumerated to i with no item's value read (HL36: a nested List.Transform
        runs no function for the items before i); MISSING past the end."""
        if isinstance(self._source, TransformedList):
            inner = self._source._locate(i)
            if inner is MISSING:
                return MISSING
            return lambda: self._apply(lambda: force_keep(inner()))
        from .list_slices import _refs  # references: no item before i read (#403's review)
        for k, item in enumerate(_refs(self._source)):
            if k == i:
                return lambda: self._read(item)
        return MISSING

    def __iter__(self):
        for item in self._source:
            if self._ends(item):
                raise item.error
            yield self._read(item)

    def items(self) -> list:
        return list(iter(self))

    def element(self, i: int) -> Any:
        """Item i, reading only it (HL36); MISSING past the end."""
        reader = self._locate(i)
        if reader is MISSING:
            return MISSING
        return force_keep(reader())                 # item access: the result's object (MD24, MD27)

    def __len__(self) -> int:
        return len(self._source)

    def __bool__(self) -> bool:
        return len(self) > 0

    def __eq__(self, other: Any) -> bool:
        return self.items() == (other.items() if isinstance(other, SelectedList) else other)

    def __repr__(self) -> str:
        return f"TransformedList({self._source!r})"

    __hash__ = None  # type: ignore[assignment]


def list_transform(items: Any, transform: Any) -> TransformedList:
    """List.Transform (HL30-HL31): both arguments checked at the call; nothing else runs there."""
    source = _list(items)
    if not isinstance(transform, Function):
        raise cast_error(transform, "Function")
    out = TransformedList(source, transform)
    if getattr(source, "_column_item", None) is not None:
        # TY10, #389: a column list folds into TransformColumns, a column added with the function's ReturnType and
        # then renamed over the old one (TableValue.ReplaceColumns); AddColumnsQuery.SelectColumns (759) turns an
        # added column whose inlined expression is an access of one inner column back into that column, its own type
        from .list_types import column_item, new_list_type, once
        item = once(lambda: _transformed_item(transform, column_item(source)))
        out._column_item = item
        out._list_type = once(lambda: new_list_type(item()))
    return out


def _transformed_item(transform: Function, column: MType) -> MType:
    """The item type of List.Transform over a column list (#389, audit-m-normalize.md): the added column's generator
    ``each f(_[a])`` normalised with the row type (NZ6, NZ8); a bare ``_[a]`` keeps the column's type object (NZ5),
    anything else is f's ReturnType (NZ4, NZ7): ``any`` untyped, ``R`` for ``as R``, a re-typed function's declared
    one; a library function's where the fork declares it, else refused (#368)."""
    from . import ast
    from .normalize import Const, normalize
    from .records_types import unknown_signature
    returns = value_type(transform)
    if transform.node is None and (unknown_signature(returns) or returns.returns is None):
        from .covid_lists import DECLARED_RETURNS  # NZ15: a library function, never inlined: its ReturnType
        declared = DECLARED_RETURNS.get(transform.name)
        if declared is None:
            raise Refusal("Expression.Error", "The type of a List.Transform over a table column's list with "
                                              f"{transform.name} isn't supported yet (its return type isn't held).")
        return declared
    if transform.closure is not None:
        row = ast.Identifier("_")
        generator = ast.Function([ast.Parameter("_")], None, ast.Invoke(Const(transform), [ast.FieldAccess(row, "a")]))
        ev = transform.closure[0]
        def reads_column(fn: ast.Function) -> bool:
            b = fn.body
            return isinstance(b, ast.FieldAccess) and not b.optional and b.name == "a" \
                and isinstance(b.target, ast.Identifier) and b.target.name == "_" and not b.target.predefined
        result = normalize(generator, ev, row={"a": column})
        if reads_column(normalize(result, ev, row={"a": column})) != reads_column(result):
            # more rounds would reach the column: Desktop reaches it within its four for chains of typed helpers
            # the fork's rounds don't finish (nz20, measured), so the answer isn't settled here
            raise Refusal("Expression.Error", "The type of a List.Transform over a table column's list with a "
                                              "function this deeply nested isn't supported yet.")
        if reads_column(result):
            return column
    return returns.returns if returns.returns is not None else ANY


# --- Text.Length, Text.Upper (HL40-HL50) -------------------------------------------------------------------------

def _nullable_text(v: Any) -> Optional[str]:
    if v is not None and not isinstance(v, str):
        raise cast_error(v, "Text")
    return v


def _text_length(evaluator: Any) -> Function:
    from .text import check_runes, count_runes, units

    def call(text: Any) -> Optional[int]:
        s = _nullable_text(text)
        if s is None:
            return None
        if count_runes(evaluator):                      # HL42: runes, a lone surrogate anywhere an error
            check_runes(s, len(s))
            return len(s)
        return len(units(s))                            # HL41: UTF-16 units
    return Function("Text.Length", call, 1, 1)


_TURKIC = frozenset({"tr", "az"})
_TURKIC_UPPER = {**CULTURE_UPPER, 0x69: 0x130}


def _text_upper(evaluator: Any) -> Function:
    from .library import resolve_culture

    def call(text: Any, culture: Any = None) -> Optional[str]:
        s = _nullable_text(text)
        _nullable_text(culture)                          # HL44: both converted first
        if s is None:
            return None                                  # HL45: before the culture is looked at
        name = resolve_culture(culture, evaluator.culture)   # HL46: the engine's default culture when null
        # HL47-HL48 (measured 2026-12-02): TextInfo.ToUpper's own table, not the ordinal one (µ, ı, ſ, ς, ǅ change;
        # ß, ﬁ, Georgian stay), a surrogate pair to a pair; Turkish and Azeri map i to İ; the invariant culture has
        # its own table
        if name == "":
            table = INVARIANT_UPPER
        elif name.split("-")[0].lower() in _TURKIC:
            table = _TURKIC_UPPER
        else:
            table = CULTURE_UPPER
        return s.translate(table)
    return Function("Text.Upper", call, 1, 2)


# --- DateTimeZone (HL51-HL84) -------------------------------------------------------------------------------------

_RANGE = "The DateTimeZone operation failed because the resulting value falls outside the range of allowed values."
_NOT_DTZ = "We couldn't convert to DateTimeZone."
_CANT_PARSE = "We couldn't parse the input provided as a DateTimeZone value."
_OLE_EPOCH = dt.datetime(1899, 12, 30)
_MS_PER_DAY = 86_400_000


def _range_error() -> MError:
    return MError("Expression.Error", _RANGE)          # HL51


def _dtz(v: Any, nullable: bool = True) -> Optional["T.MDateTimeZone"]:
    if v is None and nullable:
        return None
    if kind_of(v) != "datetimezone":
        raise cast_error(v, "DateTimeZone")
    return v


def _fixed(offset: dt.timedelta) -> dt.timezone:
    return dt.timezone(offset)


def _local_zone() -> dt.tzinfo:
    """The machine's zone with its rules: the tz database's name /etc/localtime links to, else the file itself (a
    copy, as in a container). Without either, a refusal: a fixed offset would be wrong for the other season."""
    import os
    from zoneinfo import ZoneInfo
    target = os.path.realpath("/etc/localtime")
    if "zoneinfo/" in target:
        try:
            return ZoneInfo(target.split("zoneinfo/", 1)[1])
        except Exception:
            pass
    try:
        with open("/etc/localtime", "rb") as f:
            return ZoneInfo.from_file(f)
    except Exception:
        raise Refusal("Expression.Error", "The machine's time zone can't be read (no /etc/localtime): give the "
                                          "evaluation a time zone; not supported yet.") from None


def engine_zone(evaluator: Any) -> dt.tzinfo:
    """The engine's zone as Desktop's TimeZoneInfo reads it: a tz database zone Windows names is that Windows zone,
    with Windows' rules (#380); any other zone is kept."""
    from .zones import windows_zone
    return windows_zone(evaluator.time_zone if evaluator.time_zone is not None else _local_zone())


def _whole_minutes(off: dt.timedelta) -> dt.timedelta:
    if off.total_seconds() % 60:
        raise Refusal("Expression.Error", "The engine's time zone has an offset of seconds on this date (the tz "
                                         "database's local mean time), which Windows' zone rules don't have: not "
                                         "supported yet.")
    return off


# Measured 2026-12-02 (NUC, AUS Eastern): Windows applies a zone's earliest rule to every earlier date (1899-12-30,
# 1900-01-01 and 1950-01-01 are all +11:00 daylight time), where the tz database has the zone's real history. Its rules
# are held for every zone Windows names (zones.py, #380); for any other zone (one read from a file, or a name Windows
# doesn't map) an offset before 2008 (when Windows' current rules start for most zones) is refused.
_WINDOWS_RULES_FROM = dt.datetime(2008, 1, 1)


def _windows_rules(when: dt.datetime, zone: dt.tzinfo) -> None:
    from .zones import WindowsZone
    if not isinstance(zone, (dt.timezone, WindowsZone)) and when.replace(tzinfo=None) < _WINDOWS_RULES_FROM:
        raise Refusal("Expression.Error", "The engine zone's offset before 2008 follows Windows' own zone rules (its "
                                         "earliest rule applies to every earlier date), which aren't held for a zone "
                                         "Windows doesn't name: not supported yet.")


def wall_offset(wall: dt.datetime, zone: dt.tzinfo) -> dt.timedelta:
    """``TimeZoneInfo.GetUtcOffset(wall)`` with NoThrowOnInvalidTime (HL54): the engine zone's offset of a wall time,
    the standard one for an ambiguous or a skipped time (Python's fold=0 would give the daylight one)."""
    from .zones import WindowsZone
    if isinstance(zone, WindowsZone):                    # GetUtcOffset itself (#380)
        return dt.timedelta(microseconds=zone.offset_of_wall(zone.ticks_of(wall)) // 10)
    _windows_rules(wall, zone)
    a, b = wall.replace(tzinfo=zone, fold=0), wall.replace(tzinfo=zone, fold=1)
    off = a.utcoffset()
    if off != b.utcoffset():
        standard = [x for x in (a, b) if x.dst() == dt.timedelta(0)]
        if standard:
            off = standard[0].utcoffset()
    assert off is not None
    return _whole_minutes(off)


def add_zone(wall: "T.MDateTime", zone: dt.tzinfo) -> "T.MDateTimeZone":
    """A wall time in the engine zone (HL54): ``GetUtcOffset`` of it, the standard offset for an ambiguous or a
    skipped time (Python's fold=0 would give the daylight one); a result outside DateTimeOffset's range is
    DataFormat.Error "We couldn't convert to DateTimeZone." with the wall time as detail. The offset is read from the
    wall time at 1 µs: offsets are whole minutes and change at whole seconds, so the ticks below can't move it."""
    off = wall_offset(wall.to_py(), zone) // dt.timedelta(minutes=1)
    try:
        return T.MDateTimeZone(wall.ticks, off)
    except MError:
        raise MError("DataFormat.Error", _NOT_DTZ, wall) from None


def _ole_datetime(n: Any) -> "T.MDateTime":
    """DateTime.FromOADate (W7-W8): rounded to the millisecond half away from zero; out of range is
    DateTimeZone.From's DataFormat.Error with the number as detail (HL65)."""
    x = float(n)
    if not -657435.0 < x < 2958466.0:
        raise MError("DataFormat.Error", _NOT_DTZ, n)
    ms = int(x * _MS_PER_DAY + (0.5 if x >= 0 else -0.5))
    if ms < 0:
        ms += 2 * ((-ms) % _MS_PER_DAY)
    t = T.date_ticks(_OLE_EPOCH.date()) + ms * T.TICKS_PER_MILLISECOND
    if not 0 <= t <= T.MAX_DATETIME_TICKS:
        raise MError("DataFormat.Error", _NOT_DTZ, n)
    return T.MDateTime(t)


def _ticks_us(ticks: int) -> int:
    return ticks // 10                                  # the fork keeps microseconds (W26)


def fast_iso_offset(s: str) -> Optional["T.MDateTimeZone"]:
    """FastIsoDateTimeParser.TryParseDateTimeOffset (HL70 step 1): a date (yyyy-MM-dd or yyyyMMdd), "T", a time
    (HH, HH:mm, HH:mm:ss, HHmm, HHmmss, a fraction of 1-7 digits after "." or ","), then an offset that must be
    there ("Z", ±hh, ±hh:mm, ±hhmm). None when it doesn't read, or reads as an invalid value."""
    n = len(s)
    num = 1
    if n >= 3 and s[n - 3] in "+-":
        num = 3
    elif n >= 5 and s[n - 5] in "+-":
        num = 5
    elif n >= 6 and s[n - 6] in "+-":
        num = 6
    parts = _iso_date_time(s, n - num)
    off = _iso_offset(s[n - num:]) if parts is not None else None
    if parts is None or off is None:
        return None
    (y, mo, d), (h, mi, sec, ticks) = parts
    oh, om = off
    try:                                           # all seven fraction digits kept (#407, TK32)
        clock = T.date_ticks(dt.date(y, mo, d)) + T.MTime.from_py(dt.time(h, mi, sec)).ticks + ticks
        return T.MDateTimeZone(clock, oh * 60 + om)
    except (ValueError, OverflowError, MError):
        return None


def _digits(s: str, i: int, n: int) -> int:
    """SmallDecimalParser.ParseDigits: n ASCII digits at i, else -1."""
    part = s[i:i + n]
    if len(part) != n or not all("0" <= c <= "9" for c in part):
        return -1
    return int(part)


def _iso_date(s: str, length: int) -> Optional[tuple[int, int, int]]:
    if length == 10 and s[4] == "-" and s[7] == "-":
        y, m, d = _digits(s, 0, 4), _digits(s, 5, 2), _digits(s, 8, 2)
    elif length == 8:
        y, m, d = _digits(s, 0, 4), _digits(s, 4, 2), _digits(s, 6, 2)
    elif length == 7 and s[4] == "-":
        y, m, d = _digits(s, 0, 4), _digits(s, 5, 2), 1
    elif length == 4:
        y, m, d = _digits(s, 0, 4), 1, 1
    else:
        return None
    return (y, m, d) if (y | m | d) >= 0 else None


def _iso_ticks(s: str, i: int, n: int) -> int:
    num = _digits(s, i, n)
    return -1 if num == -1 else int(num * 10_000_000.0 / 10.0 ** n)


def _iso_time(s: str, i: int, length: int) -> Optional[tuple[int, int, int, int]]:
    h = mi = sec = ticks = 0
    if length < 2:
        return None
    h = _digits(s, i, 2)
    i, length = i + 2, length - 2
    if length >= 3 and s[i] == ":":
        mi = _digits(s, i + 1, 2)
        i, length = i + 3, length - 3
        if length >= 3 and s[i] == ":":
            sec = _digits(s, i + 1, 2)
            i, length = i + 3, length - 3
            if 2 <= length <= 8 and s[i] in ".,":
                ticks, length = _iso_ticks(s, i + 1, length - 1), 0
    elif length >= 2:
        mi = _digits(s, i, 2)
        i, length = i + 2, length - 2
        if length >= 2:
            sec = _digits(s, i, 2)
            i, length = i + 2, length - 2
            if 2 <= length <= 8 and s[i] in ".,":
                ticks, length = _iso_ticks(s, i + 1, length - 1), 0
    if length == 0 and (h | mi | sec | ticks) >= 0:
        return h, mi, sec, ticks
    return None


def _iso_date_time(s: str, length: int):
    if length >= 11 and s[10] == "T":
        d, t = _iso_date(s, 10), _iso_time(s, 11, length - 11)
    elif length >= 9 and s[8] == "T":
        d, t = _iso_date(s, 8), _iso_time(s, 9, length - 9)
    else:
        return None
    return (d, t) if d is not None and t is not None else None


def _iso_offset(s: str) -> Optional[tuple[int, int]]:
    length = len(s)
    if length == 1 and s == "Z":
        return 0, 0
    h = m = 0
    negative = False
    i = 0
    if length >= 3 and s[0] in "+-":
        negative = s[0] == "-"
        h = _digits(s, 1, 2)
        i, length = 3, length - 3
        if length >= 3 and s[i] == ":":
            m = _digits(s, i + 1, 2)
            length -= 3
        elif length >= 2:
            m = _digits(s, i, 2)
            length -= 2
    if length == 0 and (h | m) >= 0:
        return (-h, -m) if negative else (h, m)
    return None


def _now_utc(evaluator: Any, fixed: bool) -> dt.datetime:
    """The evaluation's fixed instant, or the clock read now from it (W20-W23), in UTC."""
    from .evaluate import _monotonic
    evaluator._volatile()                               # HL55: W24's guard first
    if fixed:
        return evaluator.now_utc
    return evaluator.now_utc + dt.timedelta(seconds=_monotonic() - evaluator._started)


def _utc_instant(utc: dt.datetime) -> "T.MDateTimeZone":
    return T.MDateTimeZone(T.MDateTime.from_py(utc.replace(tzinfo=None)).ticks, 0)


def _utc_now(evaluator: Any, fixed: bool) -> Function:
    name = "DateTimeZone.FixedUtcNow" if fixed else "DateTimeZone.UtcNow"
    return Function(name, lambda: _utc_instant(_now_utc(evaluator, fixed)), 0, 0)   # HL57


def _local_now(evaluator: Any, fixed: bool) -> Function:
    """HL58: the instant's wall time in the engine zone, then that wall time's offset by HL54 (so the first pass of
    the repeated hour gets the standard offset, as .NET's implicit DateTime to DateTimeOffset conversion does)."""
    name = "DateTimeZone.FixedLocalNow" if fixed else "DateTimeZone.LocalNow"

    def call() -> "T.MDateTimeZone":
        zone = engine_zone(evaluator)
        wall = _now_utc(evaluator, fixed).astimezone(zone).replace(tzinfo=None)
        return add_zone(T.MDateTime.from_py(wall), zone)
    return Function(name, call, 0, 0)


def _to_record(v: Any) -> Record:
    """DateTimeZone.ToRecord (HL78): not nullable; the wall clock's parts, Second with its fraction, the offset's
    hours and minutes signed alike."""
    v = _dtz(v, nullable=False)
    hours, minutes = _offset_parts(v)
    return Record.of({"Year": v.year, "Month": v.month, "Day": v.day, "Hour": v.hour, "Minute": v.minute,
                      "Second": T.second_with_fraction(v) if v.fraction else v.second,
                      "ZoneHours": hours, "ZoneMinutes": minutes})


def _offset_parts(v: "T.MDateTimeZone") -> tuple[int, int]:
    """TimeSpan.Hours and .Minutes of the offset (HL52): both truncated toward zero, so both carry its sign."""
    total = v.offset_minutes                                                   # whole minutes, of either sign
    hours = math.trunc(total / 60)
    return hours, total - hours * 60


def _zone_hours(v: Any) -> Optional[int]:
    v = _dtz(v)
    return None if v is None else _offset_parts(v)[0]      # HL79


def _zone_minutes(v: Any) -> Optional[int]:
    v = _dtz(v)
    return None if v is None else _offset_parts(v)[1]      # HL79


def _to_utc(v: Any) -> Optional["T.MDateTimeZone"]:
    v = _dtz(v)
    return None if v is None else T.MDateTimeZone(v.utc_ticks, 0)   # HL80


def _remove_zone(v: Any) -> Optional["T.MDateTime"]:
    v = _dtz(v)
    return None if v is None else T.MDateTime(v.ticks)   # HL83: the wall clock, not converted


def _switch_zone(v: Any, hours: Any, minutes: Any = None) -> Optional["T.MDateTimeZone"]:
    """DateTimeZone.SwitchZone (HL82): every argument converted first; the offset (int)(hours × 60) + minutes; the
    same instant at it; past ±14 hours or out of range, HL51's error."""
    v = _dtz(v)
    if isinstance(hours, bool) or not isinstance(hours, (int, float)):
        raise cast_error(hours, "Number")
    mins = 0 if minutes is None else _int32(minutes)
    if v is None:
        return None
    scaled = float(hours) * 60
    if not math.isfinite(scaled) or abs(scaled) >= 2 ** 31:
        raise _range_error()
    total = math.trunc(scaled) + mins
    if abs(total) > 14 * 60:
        raise _range_error()
    try:
        return T.MDateTimeZone(v.utc_ticks + total * T.TICKS_PER_MINUTE, total)
    except MError:
        raise _range_error() from None


def _to_local(evaluator: Any) -> Function:
    def call(v: Any) -> Optional["T.MDateTimeZone"]:
        v = _dtz(v)
        if v is None:
            return None
        zone = engine_zone(evaluator)
        utc = T.MDateTime(v.utc_ticks).to_py().replace(tzinfo=dt.timezone.utc)   # the offset read at 1 µs
        _windows_rules(utc, zone)
        try:
            local = utc.astimezone(zone)                # HL81: the true offset, in the repeated hour too
            off = _whole_minutes(local.utcoffset()) // dt.timedelta(minutes=1)
            return T.MDateTimeZone(v.utc_ticks + off * T.TICKS_PER_MINUTE, off)
        except (OverflowError, MError):                 # past 0001 or 9999 on the wall clock: what Desktop does
            raise Refusal("Expression.Error", "DateTimeZone.ToLocal past the calendar's range isn't supported "
                                             "yet.") from None   # there isn't measured
    return Function("DateTimeZone.ToLocal", call, 1, 1)


def _from(evaluator: Any) -> Function:
    def call(value: Any, culture: Any = None) -> Optional["T.MDateTimeZone"]:
        from .library import _null_text, resolve_culture
        _nullable_text(culture)
        name = resolve_culture(culture, evaluator.culture)   # HL62: first, for every kind
        kind = kind_of(value)
        if kind == "datetimezone" or value is None:
            return value                                # HL63
        zone = engine_zone(evaluator)
        if kind == "datetime":
            return add_zone(value, zone)                # HL64
        if kind == "date":
            return add_zone(T.MDateTime.of(value), zone)
        if kind == "time":                              # on 1899-12-30: 24:00 is the next day
            return add_zone(T.MDateTime.of(_OLE_EPOCH.date(), value.ticks), zone)
        if kind == "number":
            return add_zone(_ole_datetime(value), zone)   # HL65
        if kind == "text":
            if _null_text(value):
                return None                             # HL66
            return _parse_no_format(value, name, zone, engine_clock(evaluator))
        raise MError("DataFormat.Error", _NOT_DTZ, value)   # HL67
    return Function("DateTimeZone.From", call, 1, 2)


# The two exact patterns of HL70's step 2 (DateTimeFormatInfo.InvariantInfo's), as quoted runs and fields
_SORTABLE = "yyyy'-'MM'-'dd HH':'mm':'ss'Z'"
_RFC1123 = "ddd, dd MMM yyyy HH':'mm':'ss 'GMT'"


def engine_clock(evaluator: Any) -> Callable[[], dt.datetime]:
    """The machine's clock as .NET reads it during a parse (DateTime.Now, UtcNow): the evaluation's instant moved on
    by the time elapsed since it started."""
    from .evaluate import _monotonic
    return lambda: evaluator.now_utc + dt.timedelta(seconds=_monotonic() - evaluator._started)


def _parse_no_format(text: str, culture: str, zone: dt.tzinfo, clock: Callable[[], dt.datetime]) -> "T.MDateTimeZone":
    """HL70: the fast ISO date-time-offset parse, then the sortable and RFC 1123 patterns, then the culture's lenient
    parse (a text with no offset takes the engine zone's offset of its wall time)."""
    fast = fast_iso_offset(text)
    if fast is not None:
        return fast
    if culture not in dtparse.CULTURE_DATA:
        raise Refusal("Expression.Error", f"Parsing a datetimezone in the culture '{culture}' isn't supported yet.")
    exact = _exact_pattern(text, culture)
    if exact is not None:
        return add_zone(T.MDateTime.from_py(exact), zone)
    failed = MError("DataFormat.Error", _CANT_PARSE, text)
    try:
        got = dtparse.try_parse_offset(text, culture, clock, zone)   # DateTimeOffset.TryParse (#381: offsets read)
    except dtparse.Unsupported as e:
        raise Refusal("Expression.Error", f"DateTimeZone: {e}") from None
    if got is None:
        raise failed
    wall, offset = got
    return _with_offset(wall, offset, zone, failed)


def _with_offset(wall: "T.MDateTime", offset: Optional[int], zone: dt.tzinfo, failed: MError) -> "T.MDateTimeZone":
    """DateTimeOffsetTimeZonePostProcessing: no offset in the text is the engine zone's for that wall time; an
    offset past ±14:00, or a UTC time outside DateTime's range, fails the parse (TryParse returns false)."""
    if offset is None:
        try:
            return add_zone(wall, zone)
        except MError as e:
            if e.reason == "DataFormat.Error":
                raise failed from None
            raise
    utc = wall.ticks - offset
    if not -_MAX_OFFSET_TICKS <= offset <= _MAX_OFFSET_TICKS or not 0 <= utc <= dtexact.MAX_TICKS:
        raise failed
    if offset % T.TICKS_PER_MINUTE:
        raise Refusal("Expression.Error", "An offset that isn't whole minutes isn't supported yet.")
    return T.MDateTimeZone(wall.ticks, offset // T.TICKS_PER_MINUTE)


_MAX_OFFSET_TICKS = 14 * 60 * 600_000_000


_TRUNCATED = "We couldn't parse your format string as it appears to be truncated."


def _parse_with_format(evaluator: Any, text: str, fmt: str, culture: Optional[str]) -> Optional["T.MDateTimeZone"]:
    """HL69 then HL71: Power Query's check of the format (only truncation applies to a datetimezone), then
    DateTimeOffset.TryParseExact with the format as given; a failure is DataFormat.Error with [Text, Format, Culture]."""
    from .library import _null_text, resolve_culture
    if not dtexact.format_is_valid(fmt):
        raise MError("Parameter.Error", _TRUNCATED, Record.of({"Format": fmt}))
    if _null_text(text):
        return None
    from . import cultures
    name = evaluator.culture if culture is None else culture
    if not cultures.known(name):
        # Convert passes ResolveCulture(...).Value with no GetCultureInfo check (L 7840): an unknown name is a null
        # provider, so .NET parses in Desktop's process culture (the NUC's en-AU, v_dtz_format_16), not held (#382)
        raise Refusal("Expression.Error", f"DateTimeZone.FromText with a Format in an unknown culture ('{name}') "
                                         "parses in Desktop's process culture, which isn't supported yet.")
    name = resolve_culture(name, evaluator.culture)
    if name not in dtparse.CULTURE_DATA:
        raise Refusal("Expression.Error", f"Parsing a datetimezone in the culture '{name}' isn't supported yet.")
    zone = engine_zone(evaluator)
    failed = MError("DataFormat.Error", _CANT_PARSE, Record.of({"Text": text, "Format": fmt, "Culture": culture}))

    def now_ticks(offset: Optional[int]) -> int:
        # GetDateTimeNow: .NET reads the machine's clock here, not M's fixed instant
        utc = engine_clock(evaluator)()
        if offset is not None:
            return T.MDateTime.from_py(utc.replace(tzinfo=None)).ticks + offset
        return T.MDateTime.from_py(utc.astimezone(zone).replace(tzinfo=None)).ticks
    try:
        got = dtexact.try_parse_exact(text, fmt, name, now_ticks)
    except dtexact.FormatError:
        raise Refusal("Expression.Error", f"DateTimeZone.FromText with the format '{fmt}': .NET throws a "
                                         "FormatException that Desktop's refresh doesn't catch, so the refresh "
                                         "fails; not supported.") from None
    if got is None:
        raise failed
    return _with_offset(T.MDateTime(got.ticks), got.offset, zone, failed)   # all 7 digits (#407, TK32)   # dtexact has checked an explicit offset's ranges


def _wall_ticks(wall: dt.datetime) -> int:
    return ((wall.toordinal() - 1) * 86_400 + wall.hour * 3600 + wall.minute * 60 + wall.second) * 10_000_000 \
        + wall.microsecond * 10


def _exact_pattern(text: str, culture: str) -> Optional[dt.datetime]:
    """HL70 step 2: TryParseExact with the sortable and RFC 1123 patterns; their 'Z' and 'GMT' are quoted literals,
    so the wall time takes the engine zone's offset."""
    c = dtparse.CULTURE_DATA[culture]
    for pattern in (_SORTABLE, _RFC1123):
        got = _match_datetime(text, pattern, c)
        if got is not None:
            return got
    return None


def _match_datetime(text: str, pattern: str, c: dtparse.DateCulture) -> Optional[dt.datetime]:
    """The whole text against one of HL70's fixed patterns: dd, MM, yyyy, HH, mm, ss two (four) digits, MMM a month's
    and ddd a day's abbreviated name in any case (the day must be the date's own), quoted runs literally."""
    pos = 0
    got: dict[str, int] = {}
    i = 0
    while i < len(pattern):
        ch = pattern[i]
        if ch == "'":
            j = pattern.index("'", i + 1)
            lit = pattern[i + 1:j]
            if not text.startswith(lit, pos):
                return None
            pos, i = pos + len(lit), j + 1
            continue
        j = i
        while j < len(pattern) and pattern[j] == ch:
            j += 1
        tok, i = pattern[i:j], j
        if tok in ("ddd", "MMM"):
            names = c.abbr_days if tok == "ddd" else c.abbr_months
            low = text[pos:].lower()
            hit = next((k for k, nm in enumerate(names) if low.startswith(nm.lower())), None)
            if hit is None:
                return None
            got[tok] = hit
            pos += len(names[hit])
        elif ch.isalpha():
            n = 4 if tok == "yyyy" else 2
            part = text[pos:pos + n]
            if len(part) != n or not all("0" <= x <= "9" for x in part):
                return None
            got[tok] = int(part)
            pos += n
        else:
            if not text.startswith(tok, pos):
                return None
            pos += len(tok)
    if pos != len(text):
        return None
    month = got["MMM"] + 1 if "MMM" in got else got["MM"]
    try:
        v = dt.datetime(got["yyyy"], month, got["dd"], got["HH"], got["mm"], got["ss"])
    except ValueError:
        return None
    if "ddd" in got and (v.weekday() + 1) % 7 != got["ddd"]:
        return None
    return v


_UNSUPPORTED_OPTION = "We don't support the option '{0}'."


def _unpack(options: Record) -> tuple[Any, Any]:
    """UnpackFormatOptions (D12): Format and Culture only, each text or null."""
    for key in options.fields:
        if key not in ("Format", "Culture"):
            raise MError("Parameter.Error", _UNSUPPORTED_OPTION.format(key), key)   # measured: Parameter.Error
    fmt = force(options["Format"]) if "Format" in options else None
    culture = force(options["Culture"]) if "Culture" in options else None
    return _nullable_text(fmt), _nullable_text(culture)


def _from_text(evaluator: Any) -> Function:
    def call(text: Any, options: Any = None) -> Optional["T.MDateTimeZone"]:
        from .library import _null_text, resolve_culture
        s = _nullable_text(text)
        if s is None:
            return None                                 # HL69: before the options are read
        if isinstance(options, Record):
            fmt, culture = _unpack(options)
            if fmt is not None:
                return _parse_with_format(evaluator, s, fmt, culture)
        else:
            culture = _nullable_text(options)           # the legacy form: the culture
        name = resolve_culture(culture, evaluator.culture)
        if _null_text(s):
            return None
        return _parse_no_format(s, name, engine_zone(evaluator), engine_clock(evaluator))
    return Function("DateTimeZone.FromText", call, 1, 2)


# HL75: the ISO aliases DateTimeZone.ToText maps before .NET's format (IsoFormats.DateTimeZoneIsoToClrFormatMap)
_ISO_TO_CLR = {}
for _date, _clr in (("YYYY-MM-DD", "yyyy-MM-dd"), ("YYYYMMDD", "yyyyMMdd")):
    for _time, _ctime in (("Thh:mm:ss", "\\THH:mm:ss"), ("Thh:mm:ss.nnn", "\\THH:mm:ss.fff"),
                          ("Thh:mm:ss.nnnnnnn", "\\THH:mm:ss.fffffff"), ("Thh:mm", "\\THH:mm")):
        for _zone, _czone in (("+hh:mm", "zzz"), ("-hh:mm", "zzz"), ("Z", "K")):
            _ISO_TO_CLR[_date + _time + _zone] = _clr + _ctime + _czone
_ISO_TO_CLR["yyyy'-'MM'-'dd HH':'mm':'ss'Z'"] = "yyyy'-'MM'-'dd HH':'mm':'ss zzz"
_STANDARD = {"o": "yyyy'-'MM'-'dd'T'HH':'mm':'ss.fffffffzzz", "O": "yyyy'-'MM'-'dd'T'HH':'mm':'ss.fffffffzzz",
             "s": "yyyy'-'MM'-'dd'T'HH':'mm':'ss"}
_UTC_STANDARD = {"u": "yyyy'-'MM'-'dd HH':'mm':'ss'Z'", "r": "ddd, dd MMM yyyy HH':'mm':'ss 'GMT'",
                 "R": "ddd, dd MMM yyyy HH':'mm':'ss 'GMT'"}


def format_dtz(v: "T.MDateTimeZone", fmt: Optional[str], c: dtparse.DateCulture) -> str:
    """DateTimeOffset.ToString (HL75): no format is the culture's short date, long time and " zzz"; an ISO alias is
    mapped first; then .NET's standard or custom format."""
    if fmt is None or fmt == "":
        return _custom(f"{c.short_date} {c.long_time} zzz", v, c)
    fmt = _ISO_TO_CLR.get(fmt, fmt)
    invariant = dtparse.CULTURE_DATA[""]
    if len(fmt) == 1:
        if fmt in _STANDARD:
            return _custom(_STANDARD[fmt], v, invariant)
        if fmt in _UTC_STANDARD:
            return _custom(_UTC_STANDARD[fmt], T.MDateTimeZone(v.utc_ticks, 0), invariant)
        pattern = {"d": c.short_date, "D": c.long_date, "f": f"{c.long_date} {c.short_time}", "F": c.full_date_time,
                   "g": f"{c.short_date} {c.short_time}", "G": f"{c.short_date} {c.long_time}", "m": c.month_day,
                   "M": c.month_day, "t": c.short_time, "T": c.long_time, "y": c.year_month,
                   "Y": c.year_month}.get(fmt)              # ExpandPredefinedFormat; U: DateTimeOffset has none
        if pattern is None:
            raise _BadFormat
        return _custom(pattern, v, c)
    return _custom(fmt, v, c)


def _plain_culture(culture: Optional[str], evaluator: Any) -> str:
    """HL76: the culture as .NET's ToString takes it (case-insensitive), never resolved: an unknown name formats in
    Desktop's process culture (the NUC's en-AU, measured), which isn't held, so it is refused."""
    from . import cultures
    name = culture if culture is not None else evaluator.culture
    if not cultures.known(name):
        raise Refusal("Expression.Error", f"DateTimeZone.ToText in an unknown culture ('{name}') writes in Desktop's "
                                         "process culture, which isn't supported yet.")
    return cultures.canonical(name)


def _to_text(evaluator: Any) -> Function:
    def call(value: Any, options: Any = None, culture: Any = None) -> Optional[str]:
        from .library import resolve_culture
        v = _dtz(value)
        _nullable_text(culture)                          # every parameter converted first (HL74)
        if v is None:
            return None
        if isinstance(options, Record):
            fmt, rec_culture = _unpack(options)
            if rec_culture is not None and culture is not None:
                raise MError("Parameter.Error", "Two cultures were passed to a function that only expects one. "
                             "Please provide a single culture value.",
                             Record.of({"Culture1": rec_culture, "Culture2": culture}))
            if fmt is None:                              # TypedInvokeNoOptions with the record's culture, else the 3rd
                name = _plain_culture(rec_culture if rec_culture is not None else culture, evaluator)
            else:
                name = resolve_culture(rec_culture, evaluator.culture)   # HL76: the record path resolves
        else:
            fmt = _nullable_text(options)
            name = _plain_culture(culture, evaluator)
        if name not in dtparse.CULTURE_DATA:
            raise Refusal("Expression.Error", f"Writing a datetimezone in the culture '{name}' isn't supported yet.")
        try:
            return format_dtz(v, fmt, dtparse.CULTURE_DATA[name])
        except _BadFormat:
            raise MError("Expression.Error", "The output DateTimeZone format specified isn't supported.", fmt) \
                from None                               # HL77
        except _Unsupported as e:
            raise Refusal("Expression.Error", e.message) from None
    return Function("DateTimeZone.ToText", call, 1, 3)


def _character_from_number(number: Any) -> Optional[str]:
    """Character.FromNumber: null is null; the number as an Int32 (C2), then char.ConvertFromUtf32: past U+10FFFF,
    below zero or a surrogate is "We couldn't convert to Character.", the number as detail."""
    if number is None:
        return None
    n = _int32(number)
    if not (0 <= n <= 0x10FFFF) or 0xD800 <= n <= 0xDFFF:
        raise MError("Expression.Error", "We couldn't convert to Character.", number)
    return chr(n)


_CHARACTER = MType("text", facet="Character.Type")

HELPERS: dict[str, Any] = {
    "Character.FromNumber": Function("Character.FromNumber", _character_from_number, 1, 1),
    "Character.Type": _CHARACTER,
    "Int32.Type": MType("number", facet="Int32.Type"),
    "Day.Type": MType("number", facet="Day.Type"),
    "Value.Type": Function("Value.Type", value_type, 1, 1, keeps=True),   # an ascribed logical (MD25)
    "Table.Schema": Function("Table.Schema", table_schema, 1, 1),
    "List.Count": Function("List.Count", list_count, 1, 1),
    "List.Transform": Function("List.Transform", list_transform, 2, 2),
    "Text.Length": _text_length,
    "Text.Upper": _text_upper,
    "DateTimeZone.ToRecord": Function("DateTimeZone.ToRecord", _to_record, 1, 1),
    "DateTimeZone.ZoneHours": Function("DateTimeZone.ZoneHours", _zone_hours, 1, 1),
    "DateTimeZone.ZoneMinutes": Function("DateTimeZone.ZoneMinutes", _zone_minutes, 1, 1),
    "DateTimeZone.ToUtc": Function("DateTimeZone.ToUtc", _to_utc, 1, 1),
    "DateTimeZone.RemoveZone": Function("DateTimeZone.RemoveZone", _remove_zone, 1, 1),
    "DateTimeZone.SwitchZone": Function("DateTimeZone.SwitchZone", _switch_zone, 2, 3),
    "DateTimeZone.ToLocal": _to_local,
    "DateTimeZone.From": _from,
    "DateTimeZone.FromText": _from_text,
    "DateTimeZone.ToText": _to_text,
    "DateTimeZone.UtcNow": lambda ev: _utc_now(ev, False),
    "DateTimeZone.FixedUtcNow": lambda ev: _utc_now(ev, True),
    "DateTimeZone.LocalNow": lambda ev: _local_now(ev, False),
    "DateTimeZone.FixedLocalNow": lambda ev: _local_now(ev, True),
    "DateTimeZone.Type": MType("datetimezone"),
}

_INT32_RESULT, _DTZ_RESULT = MType("number", True, facet="Int32.Type"), MType("datetimezone", True)
# HL84: each function's declared return type, for a column a transform by it makes (M28)
DECLARED: dict[str, MType] = {
    "Character.FromNumber": _CHARACTER.with_nullable(),
    "Value.Type": MType("type"), "Table.Schema": MType("table"), "List.Count": MType("number"),
    "List.Transform": MType("list"), "Text.Length": _INT32_RESULT, "Text.Upper": MType("text", True),
    "DateTimeZone.From": _DTZ_RESULT, "DateTimeZone.FromText": _DTZ_RESULT, "DateTimeZone.ToLocal": _DTZ_RESULT,
    "DateTimeZone.ToUtc": _DTZ_RESULT, "DateTimeZone.SwitchZone": _DTZ_RESULT,
    "DateTimeZone.UtcNow": MType("datetimezone"), "DateTimeZone.FixedUtcNow": MType("datetimezone"),
    "DateTimeZone.LocalNow": MType("datetimezone"), "DateTimeZone.FixedLocalNow": MType("datetimezone"),
    "DateTimeZone.ToText": MType("text", True), "DateTimeZone.ToRecord": MType("record"),
    "DateTimeZone.ZoneHours": _INT32_RESULT, "DateTimeZone.ZoneMinutes": _INT32_RESULT,
    "DateTimeZone.RemoveZone": MType("datetime", True),
}
