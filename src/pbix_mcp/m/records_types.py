"""Record.FieldValues, Record.ToList, Record.HasFields, Text.Split, Type.RecordFields, Type.IsOpenRecord,
Type.FunctionParameters, Type.FunctionRequiredParameters, Type.IsNullable, Value.Is, Value.RemoveMetadata and
Guid.Type, as Power Query evaluates them (pivot-studio #390; the rule ids are the audit's RT1-RT23,
``audit-m-records-types.md``), and the function types they read: FunctionTypeValue.New's nullable optional
parameters (RT12), an M function value's own type (RT14) and TypeAlgebra's union of two function types (TY27).

Known differences: no value carries metadata (the evaluator's ``meta`` keeps the value only, RT18-RT20), so
Value.Metadata isn't registered and Value.RemoveMetadata returns its value after checking its arguments; a library
function's parameters aren't known (no signature table, #368), so reading them is refused.
"""
from __future__ import annotations

from array import array
from typing import Any, Optional

from .values import ANY, CellError, EngineValue, Function, MError, MType, Record, force
from .values import refused  # noqa: E402  (#399: refusals aren't M errors)

GUID_TYPE = MType("text", facet="Guid.Type")             # RT23: TypeValue.Guid, its own text type


def _err(message: str, detail: Any = None) -> MError:
    return MError("Expression.Error", message, detail)


def _cast(value: Any, type_name: str) -> MError:
    from .dates import cast_error
    return cast_error(value, type_name)


def _need_type(value: Any) -> MType:
    from .list_types import _need_type as need
    return need(value)                                   # RT2: "We cannot convert the value 1 to type Type."


def _as_kind(t: MType, kind: str) -> MType:
    """AsRecordType / AsFunctionType (RT10, RT12): a type of another kind is "We cannot convert Type to <Kind>
    type."; a nullable form delegates to its type."""
    if t.kind != kind:
        from .helpers2 import _other_kind
        raise _other_kind(t, MType(kind))
    return t


# --- function types (RT12, RT14, TY27) ------------------------------------------------------------------------------

def function_type(parameters: tuple, required: int, returns: MType) -> MType:
    """FunctionTypeValue.New(returns, parameters, min) (RT12): when any parameter from ``required`` on isn't
    nullable, each of them takes its nullable form."""
    from .list_types import _nullable
    if any(not _nullable(t) for _, t in parameters[required:]):
        parameters = tuple(parameters[:required]) + tuple((n, t.with_nullable()) for n, t in parameters[required:])
    return MType("function", fields=tuple(parameters), optional=tuple(n for n, _ in parameters[required:]),
                 returns=returns)


def own_function_type(params: list, types: list, returns: Optional[MType]) -> MType:
    """An M function value's type (RT14): its parameters' declared types (``any`` where none is written), its
    declared return type (``any`` where none is written), its required count as the minimum."""
    required = sum(1 for p in params if not p.optional)
    return function_type(tuple((p.name, ANY if t is None else t) for p, t in zip(params, types)), required,
                         ANY if returns is None else returns)


def unknown_signature(t: MType) -> bool:
    """A library function's type: its parameters aren't known here (#368)."""
    from .helpers import non_nullable
    return getattr(non_nullable(t), "_unknown_signature", False)


def _refuse_unknown(t: MType) -> None:
    if unknown_signature(t):
        raise refused(_err("A library function's parameters aren't known yet (#368)."))


def _min(t: MType) -> int:
    return len(t.fields) - len(t.optional)


def _returns(t: MType) -> MType:
    return t.returns if t.returns is not None else ANY


def union_functions(t1: MType, t2: MType, visited: list) -> MType:
    """TypeAlgebra.UnionFunctionTypes (TY27)."""
    from .list_types import _eq, _union
    if t1.fields is None:                                # FunctionTypeValue.Any
        return t2
    if t2.fields is None:
        return t1
    _refuse_unknown(t1)
    _refuse_unknown(t2)
    lo, hi = min(_min(t1), _min(t2)), max(len(t1.fields), len(t2.fields))
    returns = _union(_returns(t1), _returns(t2), visited)
    same1 = _min(t1) == lo and len(t1.fields) == hi and _eq(_returns(t1), returns)
    same2 = _min(t2) == lo and len(t2.fields) == hi and _eq(_returns(t2), returns)
    params = []
    for i in range(min(len(t1.fields), len(t2.fields))):
        p1, p2 = t1.fields[i][1], t2.fields[i][1]
        u = _union(p1, p2, visited)
        params.append(u)
        same1 = same1 and _eq(p1, u)
        same2 = same2 and _eq(p2, u)
    if same2:
        return t2
    if same1:
        return t1
    return _combined_function_type(t1, t2, returns, lo, hi, params)


def _combined_function_type(t1: MType, t2: MType, returns: MType, lo: int, hi: int, params: list) -> MType:
    """TypeAlgebra.CombinedFunctionType with UniqueParameterName."""
    keys1, keys2 = [n for n, _ in t1.fields], [n for n, _ in t2.fields]
    limit = len(params)
    seed = 0
    out = []
    for i in range(hi):
        if seed < i:
            seed = i
        if seed < limit and keys1[seed] == keys2[seed]:
            name = keys1[seed]
        else:
            while True:
                name = f"p{seed}"
                seed += 1
                if name not in keys1 and name not in keys2:
                    break
        out.append((name, params[i] if i < limit else ANY))
    return function_type(tuple(out), lo, returns)


# --- Record.FieldValues, Record.ToList (RT3-RT5) --------------------------------------------------------------------

def _record_arg(value: Any) -> Record:
    value = force(value)
    if not isinstance(value, Record):
        raise _cast(value, "Record")
    return value


def _field_values(record: Any) -> list:
    """Each field's value in the record's order, a failing field as that item's error (RT3, RT4); ``type list``
    (RT5)."""
    record = _record_arg(record)
    out = []
    for thunk in record.fields.values():
        try:
            out.append(thunk.get())
        except MError as e:
            out.append(CellError(e))
    return out


def _non_nullable(t: MType) -> MType:
    from .helpers import non_nullable
    return non_nullable(t)


def _field(record: Any, field: Any) -> Any:
    """Record.Field (Library.cs FieldFunctionValue): ``record[field]``, the field's object (metadata kept, MD24); a
    missing field fails as the access does."""
    return _record_arg(record).get_keep(_text_arg(field))


def _field_or_default(record: Any, field: Any, default: Any = None) -> Any:
    """Record.FieldOrDefault (FieldOrDefaultFunctionValue): a null record, or one without the field, gives the
    default (null when omitted); else the field's object. The arguments convert in order, the record first
    (NativeFunctionValue3.Invoke)."""
    r = None if force(record) is None else _record_arg(record)
    name = _text_arg(field)
    if r is None:
        return default
    return r.get_keep(name) if name in r else default


def _field_count(record: Any) -> int:
    """Record.FieldCount (FieldCountFunctionValue): the record's key count, declared Int32.Type."""
    return len(_record_arg(record).fields)


# --- Record.HasFields (RT6) -----------------------------------------------------------------------------------------

def fields_selector(value: Any) -> list[str]:
    """FieldsSelector.GetNames: a text is one name; a list's items each a text, none twice; anything else is "We
    expected a FieldsSelector value." with the whole argument as detail."""
    value = force(value)
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        names: list[str] = []
        for i in range(len(value)):                      # asList.Count, then asList[i]
            item = force(value[i])
            if not isinstance(item, str):
                raise _err("We expected a FieldsSelector value.", value)
            if item in names:
                raise _err(f"The field '{item}' already exists in the record.",
                           Record.of({"Name": item, "Value": None}))
            names.append(item)
        return names
    raise _err("We expected a FieldsSelector value.", value)


def _has_fields(record: Any, fields: Any) -> bool:
    record = _record_arg(record)
    names = fields_selector(fields)                      # every name checked before any lookup
    return all(name in record for name in names)         # ordinal, case-sensitive


# --- Text.Split (RT7, RT8) ------------------------------------------------------------------------------------------

def _text_arg(value: Any) -> str:
    value = force(value)
    if not isinstance(value, str):
        raise _cast(value, "Text")
    return value


def _units(s: str) -> array:
    return array("H", s.encode("utf-16-le", "surrogatepass"))


def _split_units(text: str, sep: str) -> list[str]:
    """String.Split by UTF-16 code units (a separator may be half of a surrogate pair)."""
    t, s = _units(text), _units(sep)
    out, start, i, n = [], 0, 0, len(s)
    while i <= len(t) - n:
        if t[i:i + n] == s:
            out.append(t[start:i].tobytes().decode("utf-16-le", "surrogatepass"))
            i += n
            start = i
        else:
            i += 1
    out.append(t[start:].tobytes().decode("utf-16-le", "surrogatepass"))
    return out


def _text_split(text: Any, separator: Any) -> list:
    """String.Split(new[] { separator }, StringSplitOptions.None): ordinal, non-overlapping, empty pieces kept; an
    empty separator matches nowhere (MakeSeparatorList skips it). A new plain list: ``type list`` (RT8)."""
    text, separator = _text_arg(text), _text_arg(separator)
    if separator == "":
        return [text]
    if any(ord(c) > 0xFFFF for c in text) or any(ord(c) > 0xFFFF for c in separator):
        return _split_units(text, separator)
    return text.split(separator)


# --- Type.RecordFields, IsOpenRecord, FunctionParameters, FunctionRequiredParameters, IsNullable (RT9-RT15) --------

def _record_fields(t: Any) -> Record:
    t = _as_kind(_need_type(t), "record")
    optional = set(t.optional)
    return Record.of({name: Record.of({"Type": ty, "Optional": name in optional}) for name, ty in (t.fields or ())})


def _is_open_record(t: Any) -> bool:
    t = _as_kind(_need_type(t), "record")
    return t.open or t.fields is None                    # `type record` is open with no fields (RT10)


def _function_parameters(t: Any) -> Record:
    t = _as_kind(_need_type(t), "function")
    if t.fields is None:
        raise _err("Function.Type is abstract and has no defined parameters.")
    _refuse_unknown(t)
    return Record.of(dict(t.fields))


def _function_required_parameters(t: Any) -> int:
    t = _as_kind(_need_type(t), "function")
    if t.fields is None:
        raise _err("Function.Type is abstract and has no defined parameters.")
    _refuse_unknown(t)
    return _min(t)


def _function_return(t: Any) -> MType:
    """Type.FunctionReturn: the function type's ReturnType (FunctionReturnFunctionValue); ``any`` for the abstract
    ``type function``; a library function's declared return object (#389, nz19)."""
    t = _as_kind(_need_type(t), "function")
    if unknown_signature(t) and t.returns is None:
        raise refused(_err("A library function's return type isn't known yet (#368)."))
    return _returns(t)


def _is_nullable(t: Any) -> bool:
    from .list_types import _nullable
    return _nullable(_need_type(t))                      # RT15


# --- Value.Is (RT16, RT17), Value.RemoveMetadata (RT21) -------------------------------------------------------------

def _value_is(value: Any, t: Any) -> bool:
    from .evaluate import _conforms
    value = force(value)                                 # an error value raises its own error first
    return _conforms(value, _need_type(t))


def _value_as(value: Any, t: Any) -> Any:
    """Value.As (AsFunctionValue): value.As(type), the value itself or Value.As's CastTypeMismatch (#393)."""
    from .evaluate import _conforms
    from .helpers2 import cast_type_mismatch
    from .values import force_keep
    value = force_keep(value)                            # an error value raises its own error first
    t = _need_type(t)
    if not _conforms(value, t):
        raise cast_type_mismatch(value, t)
    return value


RECORDS_TYPES: dict[str, Any] = {
    "Record.FieldValues": Function("Record.FieldValues", _field_values, 1, 1),
    "Record.ToList": Function("Record.ToList", _field_values, 1, 1),
    "Record.HasFields": Function("Record.HasFields", _has_fields, 2, 2),
    "Record.Field": Function("Record.Field", _field, 2, 2, keeps=True),
    "Record.FieldCount": Function("Record.FieldCount", _field_count, 1, 1),
    "Record.FieldOrDefault": Function("Record.FieldOrDefault", _field_or_default, 2, 3, keeps=True),
    "Text.Split": Function("Text.Split", _text_split, 2, 2),
    "Type.RecordFields": Function("Type.RecordFields", _record_fields, 1, 1),
    "Type.IsOpenRecord": Function("Type.IsOpenRecord", _is_open_record, 1, 1),
    "Type.FunctionParameters": Function("Type.FunctionParameters", _function_parameters, 1, 1),
    "Type.FunctionRequiredParameters": Function("Type.FunctionRequiredParameters", _function_required_parameters, 1, 1),
    "Type.FunctionReturn": Function("Type.FunctionReturn", _function_return, 1, 1),
    "Type.IsNullable": Function("Type.IsNullable", _is_nullable, 1, 1),
    "Type.NonNullable": Function("Type.NonNullable", lambda t: _non_nullable(_need_type(t)), 1, 1),   # type.NonNullable
    "Value.Is": Function("Value.Is", _value_is, 2, 2),
    "Value.As": Function("Value.As", _value_as, 2, 2, keeps=True),
    "Guid.Type": GUID_TYPE,
    "Culture.Current": EngineValue(lambda evaluator: evaluator.culture),   # Culture.GetDefaultCultureName(host)
}

DECLARED_RECORDS_TYPES: dict[str, MType] = {
    "Record.FieldValues": MType("list"), "Record.ToList": MType("list"), "Record.HasFields": MType("logical"),
    "Type.NonNullable": MType("type"), "Record.Field": ANY, "Record.FieldCount": MType("number", facet="Int32.Type"),
    "Record.FieldOrDefault": ANY,
    "Text.Split": MType("list"), "Type.RecordFields": MType("record"), "Type.IsOpenRecord": MType("logical"),
    "Type.FunctionParameters": MType("record"), "Type.FunctionReturn": MType("type"), "Type.FunctionRequiredParameters": MType("number", facet="Int32.Type"),
    "Type.IsNullable": MType("logical"), "Value.Is": MType("logical"),
    "Value.As": MType("any", True),
}
