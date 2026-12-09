"""Metadata on values (pivot-studio #392): every M value has a metadata record, ``[]`` until it is annotated.

The rule ids are the audit's MD1-MD36 (``audit-m-metadata.md``). A value with metadata is a *carrier*: the value with
its record (``_meta``) and, where the kind has one, its ascribed type. ``new_meta(v, r)`` is each kind's NewMeta: a
carrier is built only when Desktop builds one (the record non-empty, or the type not the kind's own; MD1), so a value
never annotated stays the plain Python value every module already reads.

Per kind (MD2-MD13): null and logical are ``values.MetaNull``/``MetaLogical`` (Python's None and bool hold nothing);
numbers and text the ``Ascribed*`` wrappers with ``_meta``; dates, times and durations ``MetaDate``/``MetaDateTime``/
``MetaTime``/``MetaDuration``; binary ``MetaBytes`` or a ``MetaLazyBinary`` reading the inner one; lists, records,
tables and functions a clone of the same class sharing the items, fields, rows or code (nothing read, laziness kept);
types a copy of the type object with ``meta`` and ``_identity`` (equality and Type.Is are the inner type's, MD32).
"""
from __future__ import annotations

import copy
import datetime as dt
from dataclasses import replace
from typing import Any, Optional

from .values import (AscribedDecimal, AscribedFloat, AscribedInt, AscribedText, CellError, Delayed, DoubleDecimal, Function,
                     LazyBinary, LazyTable, MError, MetaBytes, MetaDate, MetaDateTime, MetaDuration, MetaLogical,
                     MetaNull, MetaTime, MType, Record, Table, Thunk, bare, force, force_keep,
                     unascribed)

EMPTY = Record({})                         # RecordValue.Empty


def is_empty(r: Optional[Record]) -> bool:
    return r is None or not r.fields


def meta_of(value: Any) -> Record:
    """Value.MetaValue (MD18): the metadata record object, ``[]`` for a value never annotated."""
    if isinstance(value, CellError):
        raise value.error
    if isinstance(value, MType):
        m = value.meta
    else:
        m = getattr(value, "_meta", None)
    return EMPTY if m is None else m


# --- NewMeta, per kind ------------------------------------------------------------------------------------------------

class MetaList(list):
    """A plain list with metadata (MetaListValue, MD9): the source's items (references, nothing read) and type."""
    _meta: Optional[Record] = None


class MetaLazyBinary(LazyBinary):
    """A lazy binary with metadata (MetaTypeBinaryValue, MD8): the inner binary's bytes, read through it."""
    __slots__ = ("_meta", "_inner", "_m_type")

    def __init__(self, inner: LazyBinary, meta: Optional[Record], m_type: Any = None):
        super().__init__(inner.read)
        self._inner, self._meta, self._m_type = inner, meta, m_type


def _inner(value: Any) -> Any:
    """The value a structured or binary carrier was built from; any other value as itself."""
    if isinstance(value, MType):
        return value.__dict__.get("_identity", value)
    if isinstance(value, MetaLazyBinary):
        return value._inner
    d = getattr(value, "__dict__", None)
    if d is not None and "_meta_inner" in d:
        return d["_meta_inner"]
    return value


def _number(value: Any, meta: Optional[Record]) -> Any:
    """NumberValue.New(inner, meta, T) (MD4): the inner number when there is no metadata and no ascribed type, else
    a wrapper of the inner number (never nested) keeping the ascribed type."""
    t = getattr(value, "_m_type", None)
    inner = unascribed(value)
    if meta is None and t is None:
        return inner
    if isinstance(inner, DoubleDecimal):
        out: Any = AscribedDecimal(inner, t)
    elif isinstance(inner, int):
        out = AscribedInt(inner, t)
    else:
        out = AscribedFloat(inner, t)
    out._meta = meta
    return out


def _text(value: str, meta: Optional[Record]) -> Any:
    """TextValue.New(v, meta, T) (MD5)."""
    t = getattr(value, "_m_type", None)
    if meta is None and t is None:
        return str.__str__(value)
    out = AscribedText(str.__str__(value), t)
    out._meta = meta
    return out


MISSING_TYPE = object()


def _instant(value: Any, meta: Optional[Record], m_type: Any = MISSING_TYPE) -> Any:
    """MetaType{Date,DateTime,Time,Duration}Value (MD6, MD7): a copy of the instant; the plain one without metadata."""
    if isinstance(value, dt.datetime):
        base: Any = dt.datetime(value.year, value.month, value.day, value.hour, value.minute, value.second,
                                value.microsecond, value.tzinfo, fold=value.fold)
        cls: Any = MetaDateTime
    elif isinstance(value, dt.date):
        base, cls = dt.date(value.year, value.month, value.day), MetaDate
    elif isinstance(value, dt.time):
        base = dt.time(value.hour, value.minute, value.second, value.microsecond, value.tzinfo, fold=value.fold)
        cls = MetaTime
    else:
        base, cls = dt.timedelta(value.days, value.seconds, value.microseconds), MetaDuration
    if m_type is MISSING_TYPE:
        m_type = getattr(value, "_m_type", None)
    if meta is None and m_type is None:
        return base
    if cls is MetaDateTime:
        out = cls(base.year, base.month, base.day, base.hour, base.minute, base.second, base.microsecond,
                  base.tzinfo, fold=base.fold)
    elif cls is MetaDate:
        out = cls(base.year, base.month, base.day)
    elif cls is MetaTime:
        out = cls(base.hour, base.minute, base.second, base.microsecond, base.tzinfo, fold=base.fold)
    else:
        out = cls(base.days, base.seconds, base.microseconds)
    out._meta = meta
    out._m_type = m_type
    return out


def _clone(source: Any, meta: Record) -> Any:
    """A list, record, table or function carrier: the same class and attributes as the inner value, sharing its
    items, fields, rows or code (MD9-MD12), with ``_meta`` and the inner value (``_meta_inner``)."""
    if isinstance(source, list):
        if type(source) is list:
            out: Any = MetaList(list.__iter__(source))
        else:
            out = source.__class__.__new__(source.__class__)
            list.extend(out, list.__iter__(source))          # a lazy list holds no items of its own: none read
            out.__dict__.update(source.__dict__)
    elif isinstance(source, LazyTable):
        out = source.__class__.__new__(source.__class__)
        out.__dict__.update(source.__dict__)
        out._table = source._table
        out._load = source._get                               # rows read once, through the inner table (MD11)
    else:                                                    # Record, Table, Function: shared fields, rows, code
        out = copy.copy(source)
    out._meta = meta
    out._meta_inner = source
    return out


def binary_with(value: Any, meta: Optional[Record], m_type: Any) -> Any:
    """BinaryValue.New(meta, type) (MD8, MD25): the plain binary without metadata or an ascribed type."""
    if isinstance(value, LazyBinary):
        inner = _inner(value)
        return inner if meta is None and m_type is None else MetaLazyBinary(inner, meta, m_type)
    plain = bytes(value) if isinstance(value, MetaBytes) else value
    if meta is None and m_type is None:
        return plain
    out = MetaBytes(plain)
    out._meta, out._m_type = meta, m_type
    return out


def new_meta(value: Any, meta: Record) -> Any:
    """Value.NewMeta (MD2-MD13): ``value`` with ``meta`` as its metadata record (``[]`` removes it), its value and
    its type object kept."""
    if isinstance(value, CellError):
        raise value.error
    m = None if is_empty(meta) else meta
    if value is None or isinstance(value, MetaNull):     # NullValue.NewMeta: New(meta, type) (#402)
        return None if m is None else MetaNull(m, getattr(value, "_m_type", None))
    if isinstance(value, (bool, MetaLogical)):
        b = bare(value)
        t = getattr(value, "_m_type", None)
        return b if m is None and t is None else MetaLogical(b, m, t)
    if isinstance(value, (int, float)):
        return _number(value, m)
    if isinstance(value, str):
        return _text(value, m)
    if isinstance(value, (dt.date, dt.time, dt.timedelta)):
        return _instant(value, m)
    if isinstance(value, (LazyBinary, bytes)):
        return binary_with(value, m, getattr(value, "_m_type", None))
    if isinstance(value, MType):
        inner = _inner(value)
        enum_meta = value.__dict__.get("_enum_meta")
        if enum_meta is not None:                     # an enum type's NewMeta concatenates (MD14)
            m = concat(enum_meta, meta)
        if m is None:
            return inner
        t = replace(inner, meta=m)
        object.__setattr__(t, "_identity", inner)
        if "_unknown_signature" in inner.__dict__:
            object.__setattr__(t, "_unknown_signature", inner.__dict__["_unknown_signature"])
        if enum_meta is not None:
            object.__setattr__(t, "_enum_doc", True)
            object.__setattr__(t, "_enum_meta", enum_meta)
        return t
    if isinstance(value, (list, Record, Table, Function)):
        inner = _inner(value)
        return inner if m is None else _clone(inner, m)
    raise TypeError(f"not an M value: {value!r}")


def subtract(value: Any) -> Any:
    """SubtractMetaValue: the value without its metadata (its type kept)."""
    return new_meta(value, EMPTY)


# --- the record concatenation and the operators -----------------------------------------------------------------------

def concat(m: Record, r: Record) -> Record:
    """``m & r`` on two metadata records (RecordValue.Concatenate, MD17): one empty → the other without its own
    metadata; else Combine: keys in first-appearance order, the later value wins, each field the source's reference."""
    if is_empty(m):
        return subtract(r)
    if is_empty(r):
        return subtract(m)
    return Record({**m.fields, **r.fields})


def add_meta(value: Any, meta: Any) -> Any:
    """``x meta r`` (BinaryOperator.AddMeta, MD16): ``x.NewMeta(x.MetaValue & r)``; ``r`` must be a record (the
    concatenation's mismatch, the metadata record on the left)."""
    from .evaluate import _mismatch
    m = meta_of(value)
    if not isinstance(meta, Record):
        raise _mismatch("&", m, bare(meta))
    return new_meta(value, concat(m, meta))


# --- Value.Metadata, Value.RemoveMetadata, Value.ReplaceMetadata (MD18-MD20) ----------------------------------------

def value_metadata(value: Any) -> Record:
    return meta_of(force_keep(value))


def remove_metadata(value: Any, meta_value: Any = None) -> Any:
    from .records_types import fields_selector
    from .dates import cast_error
    value = force_keep(value)
    meta_value = force(meta_value)
    if bare(meta_value) is None:                          # absent or null (an annotated null too: IsNull)
        return subtract(value)
    if not isinstance(meta_value, list):
        raise cast_error(meta_value, "List")              # metaValue.AsList
    names = fields_selector(meta_value)                   # checked as a FieldsSelector, on an empty record too
    m = meta_of(value)
    gone = set(names)
    return new_meta(value, Record({k: t for k, t in m.fields.items() if k not in gone}))


def replace_metadata(value: Any, meta_value: Any) -> Any:
    from .dates import cast_error
    value = force_keep(value)
    meta_value = force(meta_value)
    if bare(meta_value) is None:
        return subtract(value)
    if not isinstance(meta_value, Record):
        raise cast_error(meta_value, "Record")            # AsRecord
    return new_meta(value, meta_value)


METADATA: dict[str, Any] = {
    "Value.Metadata": Function("Value.Metadata", value_metadata, 1, 1, keeps=True),
    "Value.RemoveMetadata": Function("Value.RemoveMetadata", remove_metadata, 1, 2, keeps=True),
    "Value.ReplaceMetadata": Function("Value.ReplaceMetadata", replace_metadata, 2, 2, keeps=True),
}
DECLARED_METADATA: dict[str, MType] = {"Value.Metadata": MType("record"), "Value.RemoveMetadata": MType("any", True),
                                       "Value.ReplaceMetadata": MType("any", True)}


# --- documentation on the library's exports (MD14, MD29-MD31) -------------------------------------------------------
# Desktop documents every export when its module links (DocumentationApplyingModule.AddHelp). The texts are Microsoft's
# resource strings, which the fork doesn't carry (Ken, 2026-12-06, ADR-0010): every field is written as Desktop writes
# it when a resource is missing (LibraryDescription: Description = the name, LongDescription = the Description,
# Category "", Examples {}), so the fields, their order and Documentation.Name are Desktop's and the prose isn't.

# Desktop's IntEnumTypeValue exports whose members the library holds (MD14, MD38; pivot-studio #401): ``<G>.Type`` is
# number with Number's identity, documented with its members (``<G>.*``, by value). Groups and member values from
# dotnet-mashup-src (Library.cs, LinesModule.cs, TableModule.cs, TextEncoding.cs: ``NewEnumValue``), checked equal.
ENUM_GROUPS = ("BinaryEncoding", "BufferMode", "Compression", "CsvStyle", "Day", "ExtraValues", "GroupKind",
               "JoinAlgorithm", "JoinKind", "MissingField", "Order", "Precision", "QuoteStyle", "RoundingMode",
               "TextEncoding")
ENUM_TYPES = {f"{g}.Type": f"{g}." for g in ENUM_GROUPS}
PLAIN_CONSTANTS = frozenset({"Number.NaN", "Number.PositiveInfinity", "Number.NegativeInfinity",
                             "Number.Epsilon", "Number.PI", "Number.E"})


def doc_record(name: str) -> Record:
    """LibraryDescription.AsMetadata (MD30) with no resources: five fields, in Desktop's order, each lazy."""
    return Record({"Documentation.Name": Thunk.of(name), "Documentation.Description": Thunk.of(name),
                   "Documentation.LongDescription": Thunk.of(name), "Documentation.Category": Thunk.of(""),
                   "Documentation.Examples": Thunk.of([])})


def _enum_doc(name: str, members: list) -> Record:
    """An enum type's five fields (MD14): AllowedValues (its members, by number) in place of Examples."""
    return Record({"Documentation.Name": Thunk.of(name), "Documentation.Description": Thunk.of(name),
                   "Documentation.LongDescription": Thunk.of(name),
                   "Documentation.AllowedValues": Thunk(lambda: sorted(members, key=float)),
                   "Documentation.Category": Thunk.of("")})


def _documented_type_of(value: Any, name: str) -> MType:
    from .helpers import value_type
    return new_meta(value_type(value), doc_record(name))


def document_function(fn: Function, name: str) -> Function:
    """AddHelp on a function (MD29): ``f.ReplaceType(Value.Type(f) meta doc)``: the function's own metadata stays
    ``[]``, its type carries the five fields. A function already documented under another name is copied."""
    own = fn.__dict__.get("_own_type")
    if own is not None and own.meta is not None:
        if own.meta["Documentation.Name"] == name:
            return fn
        fn = copy.copy(fn)
        own = _inner(own)
    if own is None:
        from .helpers import value_type
        own = value_type(fn)
    object.__setattr__(fn, "_own_type", new_meta(own, doc_record(name)))
    return fn


def document_exports(library: dict) -> None:
    """MD29: every export as Desktop's linking leaves it: types documented (enum types with MD14's record and their
    members annotated), functions' types documented, constants ascribed a documented type."""
    members: dict[str, list] = {t: [] for t in ENUM_TYPES}
    for name, v in list(library.items()):
        if isinstance(v, Function):
            library[name] = document_function(v, name)
        elif isinstance(v, MType):
            if name in ENUM_TYPES:
                continue
            library[name] = new_meta(v, doc_record(name))
        elif isinstance(v, (int, float)) and not isinstance(v, bool):
            if name.startswith("#"):
                continue                                  # #nan, #infinity: literals, documented only as functions
            typed = _typed_number(v, _documented_type_of(v, name))     # v.ReplaceType(Value.Type(v) meta doc)
            if name not in PLAIN_CONSTANTS:
                doc = {"Documentation.Name": Thunk.of(name)}
                if not name.startswith("RelativePosition."):      # M literals with a Name only (MD38)
                    doc["Documentation.Description"] = Thunk.of(name)   # NewEnumValue; the missing-resource text
                member = new_meta(unascribed(v), Record(doc))     # NewEnumValue: plain type (IE 78-103)
                typed = new_meta(typed, Record(doc))              # the export: AddHelp's type too (MD31, MD38)
            library[name] = typed
            for enum, prefix in ENUM_TYPES.items():
                if name.startswith(prefix):
                    members[enum].append(member)
    for enum, prefix in ENUM_TYPES.items():
        if enum in library:
            t = new_meta(library[enum], _enum_doc(enum, members[enum]))
            object.__setattr__(t, "_enum_doc", True)
            object.__setattr__(t, "_enum_meta", t.meta)
            library[enum] = t


def _typed_number(value: Any, t: MType) -> Any:
    """NumberValue.New(inner, [], T) for a T that is ``type number`` with metadata: a wrapper typed T."""
    inner = unascribed(value)
    if isinstance(inner, DoubleDecimal):
        return AscribedDecimal(inner, t)
    if isinstance(inner, int):
        return AscribedInt(inner, t)
    return AscribedFloat(inner, t)


# --- the test harness's deep strip ------------------------------------------------------------------------------------

def strip_meta_deep(value: Any) -> Any:
    """A value with every null and logical carrier inside it made plain (lists, records, table cells), for #392's
    differential: a test comparing a plain answer reads the same values. Not used by the engine."""
    if isinstance(value, (MetaNull, MetaLogical)):
        return bare(value)
    if isinstance(value, list) and not hasattr(value, "_source"):
        if any(isinstance(x, (MetaNull, MetaLogical, list, Record, Table, Delayed)) for x in list.__iter__(value)):
            out = list(list.__iter__(value)) if type(value) in (list, MetaList) else _clone(value, None)
            out[:] = [Delayed(lambda x=x: strip_meta_deep(x.get())) if isinstance(x, Delayed) else strip_meta_deep(x)
                      for x in list.__iter__(value)]       # a delayed item stripped when it is read (#403)
            return out
        return value
    if isinstance(value, Record) and not isinstance(value, Table):
        return Record({k: Thunk(lambda t=t: strip_meta_deep(t.get())) for k, t in value.fields.items()})
    if isinstance(value, Table) and not isinstance(value, LazyTable):
        if any(isinstance(c, (MetaNull, MetaLogical, list, Record, Table)) for r in value.rows for c in r):
            rows = []
            for r in value.rows:
                cells = [strip_meta_deep(c) for c in r]
                if type(r) is list:
                    rows.append(cells)
                else:
                    row = r.__class__.__new__(r.__class__)
                    list.extend(row, cells)
                    row.__dict__.update(r.__dict__)
                    rows.append(row)
            return Table(value.columns, rows, value.types)
    return value
