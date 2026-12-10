"""Library functions' types (RT14 (c), #368): FunctionTypeValue.New(ReturnType, [parameter = declared type ...], Min)
built from Desktop's signatures as its Value.Type reads them (``_signature_data``, measured). A ``*.Type`` is the
library's own type object (an enum keeps its documentation, MD14), its nullable form that object's; a function with
an unmeasured shape, or a type name the library lacks, has no signature here (None: the caller keeps it unknown)."""
from __future__ import annotations

from typing import Optional

from ._signature_data import SIGNATURES
from .values import ANY, MType

_MADE: dict[str, Optional[MType]] = {}


def _type(label: str) -> Optional[MType]:
    nullable = label.endswith("?")
    base = label[:-1] if nullable else label
    if base == "anynonnull":                     # NonNullable(any): the label of type any too
        return ANY if nullable else MType("anynonnull")
    if base == "none":                           # NonNullable(type null) reads as none
        return MType("null", True) if nullable else MType("none")
    if base == "null":
        return MType("null", True)
    if base.endswith(".Type"):
        from .library import LIBRARY
        t = LIBRARY.get(base)
        if not isinstance(t, MType):
            return None
        if not t.__dict__.get("_enum_doc"):           # the declared type, not the documented export (AddHelp, MD29)
            t = t.__dict__.get("_identity", t)
    else:
        t = MType(base)
    return t.with_nullable() if nullable else t


def library_function_type(name: Optional[str]) -> Optional[MType]:
    """The library function ``name``'s type (one object per name, as each native function's), or None."""
    if name is None or name not in SIGNATURES:
        return None
    if name not in _MADE:
        from .records_types import function_type
        ret, required, params = SIGNATURES[name]
        types = [_type(label) for _, label in params]
        returns = _type(ret)
        made = None
        if returns is not None and all(t is not None for t in types):
            made = function_type(tuple(zip((p for p, _ in params), types)), required, returns)
        _MADE[name] = made
    return _MADE[name]
