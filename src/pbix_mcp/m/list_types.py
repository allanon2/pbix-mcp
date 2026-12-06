"""List item types, type identity, the union of two types and the type functions over them (audit-m-types: TY1-TY29).

A list type with an item type is its own object (TY12, TY14): ``MType.ident`` holds that identity, so ``=`` on two
list types is true only for one type and its copies (``type {text} = type {text}`` is false). ``type list`` is the
one list type without an item type (item None, read as ``any``).

A list value carries its type in a ``_list_type`` attribute (an ``MType``, or a function computing it at the first
read); a list without one is ``type list`` (TY1). A column list (``Table.Column``, ``t[c]``) also carries its column's
type in ``_column_item``, which List.Select, List.Transform and List.Distinct read to type their own lists (TY10).
"""

from __future__ import annotations

import itertools
from typing import Any, Callable, Optional

from .covid_lists import SelectedList
from .values import ANY, Function, MError, MType, Thunk, force

LIST = MType("list")                   # `type list`, ListTypeValue.Any (TY1)
NONE = MType("none")
_IDS = itertools.count(1)


def _is_any_object(t: MType) -> bool:
    """Whether a type is the ``any`` object itself (ListTypeValue.New's reference test)."""
    return t.kind == "any" and t.facet is None and t.ident is None


def new_list_type(item: MType) -> MType:
    """ListTypeValue.New(item) (TY12): ``type list`` when the item is the ``any`` object, else a new list type."""
    if _is_any_object(item):
        return LIST
    return MType("list", item=item, ident=next(_IDS))


TEXT_LIST = MType("list", item=MType("text"), ident=next(_IDS))   # ListTypeValue.Text, one object (TY2, TY3)


def item_type(t: MType) -> MType:
    """A list type's item type (a nullable list type's is its inner type's); ``type list``'s is ``any``."""
    return t.item if t.item is not None else ANY


def _resolve(v: Any) -> Any:
    return v() if callable(v) and not isinstance(v, MType) else v


def list_type_of(value: list) -> MType:
    """Value.Type of a list (TY1): its own type, else ``type list``."""
    t = getattr(value, "_list_type", None)
    return LIST if t is None else _resolve(t)


def column_item(value: Any) -> Optional[MType]:
    """A column list's column type (TY10), else None."""
    t = getattr(value, "_column_item", None)
    return None if t is None else _resolve(t)


def once(compute: Callable[[], MType]) -> Callable[[], MType]:
    """A type computed at its first read and kept (one object per list built)."""
    box: list = []

    def get() -> MType:
        if not box:
            box.append(compute())
        return box[0]
    return get


class TypedList(list):
    """A list holding its items and its own type (TY2-TY6)."""

    def __init__(self, items: Any, list_type: Any):
        super().__init__(items)
        self._list_type = list_type

    def __repr__(self) -> str:
        return f"TypedList({list.__repr__(self)})"


class ColumnList(TypedList):
    """``Table.Column(t, c)`` and ``t[c]`` (TY5): typed ``{column type}``, a new list type per list built; folding
    list functions type their lists by the column (TY10)."""

    def __init__(self, items: Any, column: MType):
        super().__init__(items, new_list_type(column))
        self._column_item = column


class CombinedList(list):
    """``l1 & l2`` (TY11): the items of both; the type is computed once, at its first read: the union of each list's
    item type, folded from ``none`` in order, as a list type (``type list`` when it is ``any``)."""

    def __init__(self, items: Any, parts: tuple):
        super().__init__(items)
        self._parts = parts
        self._type: Optional[MType] = None

    @property
    def _list_type(self) -> MType:
        if self._type is None:
            acc = NONE
            for part in self._parts:
                acc = type_union(acc, item_type(list_type_of(part)))
            self._type = new_list_type(acc)
        return self._type


def cast_list(value: list, t: MType) -> list:
    """Value.ReplaceType on a list (TY6): the same items with the type object given. A lazy list (List.Select's,
    List.Transform's, ...) is cloned with its source and function, so it reads as before; the clone is not a column
    list (a cast list doesn't fold)."""
    if isinstance(value, SelectedList):
        out = value.__class__.__new__(value.__class__)
        out.__dict__.update(value.__dict__)
        out.__dict__.pop("_column_item", None)
        out._list_type = t
        return out
    return TypedList(list.__iter__(value), t)


# --- TypeAlgebra.Union (TY18-TY27) ------------------------------------------------------------------------------------
# Domains (TY21, MD33: a type's DomainValues metadata) are cleared from each core result and merged when both inputs
# have one; the merge needs List.Union, which the fork lacks, so that case is refused (reached only below a structured
# union of two field types of different identity).

def _eq(a: MType, b: MType) -> bool:
    from .helpers import type_equal
    return type_equal(a, b)


def _nullable(t: MType) -> bool:
    return t.nullable or t.kind in ("any", "null")


def _strip(t: MType) -> MType:
    """TypeValue.NonNullable: any is anynonnull, null is none, a nullable form its non-nullable object."""
    from .helpers import non_nullable
    if t.kind == "null":
        return NONE
    return non_nullable(t)


def _nullable_form(t: MType) -> MType:
    if t.kind == "none":
        return MType("null", True)
    if t.kind in ("any", "anynonnull"):
        return ANY
    return t if t.kind == "null" else t.with_nullable()


def _kind(t: MType) -> str:
    return "any" if t.kind == "anynonnull" else t.kind


def type_union(t1: MType, t2: MType) -> MType:
    """TypeAlgebra.Union(t1, t2) (TY18): equal types give ``t2`` as it is; else the recursive union."""
    if _eq(t1, t2):
        return t2
    return _union(t1, t2, [])


def _contains(visited: list, t: MType) -> bool:
    return any(_eq(t, v) for v in visited)


def _add(visited: list, t: MType) -> None:
    if not _contains(visited, t):                        # a HashSet of types, by identity (TY14)
        visited.append(t)


def _remove(visited: list, t: MType) -> None:
    for i, v in enumerate(visited):
        if _eq(t, v):
            del visited[i]
            return


def _union(t1: MType, t2: MType, visited: list) -> MType:
    if _eq(t1, t2):                                      # TY19: the same type
        return t2
    if _contains(visited, t1) or _contains(visited, t2):
        return ANY                                       # TY19: a type being unioned further up
    if _nullable(t1) or _nullable(t2):                   # TY20
        s1, s2 = _strip(t1), _strip(t2)
        r = _union(s1, s2, visited)
        if _eq(r, s2) and _nullable(t2):
            return t2
        if _eq(r, s1) and _nullable(t1):
            return t1
        return _nullable_form(r)
    # TY21, MD33 (TypeAlgebra.Union, TypeServices.Get/Clear/SetDomain): the core result's domain cleared, its other
    # metadata kept; both inputs' domains merged by List.Union when both have one
    d1, d2 = _domain(t1), _domain(t2)
    r = _clear_domain(_core(t1, t2, visited))
    if d1 is not None and d2 is not None:
        # SetDomain(r, List.Union({d1, d2})): List.Union's list is lazy in Desktop, and the fork lacks it, so the
        # field refuses when read (a merged type a field union then discards is never read, ty_probe_08 row 4)
        from .metadata import add_meta
        from .values import Record, Thunk
        return add_meta(r, Record({"DomainValues": _RefusedDomain(_refuse_union)}))
    return r


def _refuse_union() -> Any:
    raise MError("Expression.Error", "Type.Union of two types that both have DomainValues needs List.Union, "
                                     "which isn't ported yet (MD33).")


class _RefusedDomain(Thunk):
    """A merged DomainValues field: Desktop's lazy List.Union list, refused here when read (#400)."""
    __slots__ = ()


REFUSED_DOMAIN: list = []   # a merged domain not computed: Desktop's lazy List.Union list, here refused when read


def _domain(t: MType) -> Optional[list]:
    """TypeServices.GetDomain: the metadata's DomainValues when it is a list, else none."""
    if t.meta is None or "DomainValues" not in t.meta.fields:
        return None
    th = t.meta.fields["DomainValues"]
    if isinstance(th, _RefusedDomain):            # an earlier merge's: a list in Desktop, not read here, read or not
        return REFUSED_DOMAIN
    v = t.meta.get_keep("DomainValues")
    return v if isinstance(v, list) else None


def _clear_domain(t: MType) -> MType:
    """TypeServices.ClearDomain: NewMeta(meta without DomainValues)."""
    if t.meta is None or "DomainValues" not in t.meta.fields:
        return t
    from .metadata import new_meta
    from .values import Record
    return new_meta(t, Record({k: v for k, v in t.meta.fields.items() if k != "DomainValues"}))


_SAME_KIND_T2 = frozenset({"any", "time", "date", "datetime", "datetimezone", "duration", "logical", "binary", "type",
                           "action"})
_KNOWN = _SAME_KIND_T2 | {"none", "function", "list", "table", "record", "number", "text", "null"}


def _core(t1: MType, t2: MType, visited: list) -> MType:
    """UnionCore (TY22): by ``t1``'s kind; different kinds fall through to the closing rule."""
    k1, k2 = _kind(t1), _kind(t2)
    if k1 not in _KNOWN:
        raise MError("Expression.Error", f"The union of a {k1} type isn't supported.")   # NotImplementedException
    if k1 == "none":
        return t2
    if k1 in ("function", "list", "table", "record") and k2 == k1:
        _add(visited, t1)
        _add(visited, t2)
        try:
            return _STRUCTURED[k1](t1, t2, visited)
        finally:
            _remove(visited, t1)
            _remove(visited, t2)
    if k1 in _SAME_KIND_T2 and k2 == k1:
        return t2
    if k1 == "number" and k2 == k1:
        return MType("number")                           # facets and facet types are lost
    if k1 == "text" and k2 == k1:
        return MType("text")
    if k1 == "null":
        if k2 in ("null", "any"):
            return t2
        if k2 != "none":
            return _nullable_form(t2)
    if k2 == "none":
        return t1
    if k2 == "null":
        return _nullable_form(t1)
    return t2 if k2 == "any" else t1 if k1 == "any" else ANY   # PreferredResult(any, t1, t2)


def _lists(t1: MType, t2: MType, visited: list) -> MType:
    """TY23: ``t1`` itself if the item union is its item type, else ``t2`` itself, else a new list type."""
    i1, i2 = item_type(t1), item_type(t2)
    u = _union(i1, i2, visited)
    if _eq(u, i1):
        return t1
    if _eq(u, i2):
        return t2
    return new_list_type(u)


def row_of(t: MType) -> MType:
    """A table type's row type, one object per table type (``type table``'s is ``type record``)."""
    if t.fields is None:
        return MType("record")
    row = t.__dict__.get("_row")
    if row is None:
        row = MType("record", fields=t.fields)
        object.__setattr__(t, "_row", row)
    return row


def _tables(t1: MType, t2: MType, visited: list) -> MType:
    """TY24: the row union; ``t1``, ``t2``, a new table type of a closed all-required row, else ``type table``."""
    r1, r2 = row_of(t1), row_of(t2)
    u = _union(r1, r2, visited)
    if _eq(u, r1):
        return t1
    if _eq(u, r2):
        return t2
    if u.kind == "record" and u.fields is not None and not u.open and not u.optional:
        return MType("table", fields=u.fields)           # keys: none carried (hyp)
    return MType("table")


_OPTIONAL_ANY = (ANY, True)                              # RecordTypeAlgebra.OptionalFieldRecord
_OPTIONAL_NONE = (NONE, True)                            # RecordTypeAlgebra.OptionalNoFieldRecord


def _field_records(t: MType) -> tuple[list, bool]:
    optional = set(t.optional)
    return [(name, (ty, name in optional)) for name, ty in (t.fields or ())], t.open or t.fields is None


def _field_equal(a: tuple, b: tuple) -> bool:
    return a is b or (a[1] == b[1] and _eq(a[0], b[0]))


def _records(t1: MType, t2: MType, visited: list) -> MType:
    """TY25: open if either is; a missing field is optional ``any`` (an open side) or optional ``none``; ``t2``
    itself when unchanged, else ``t1``, else a new record type: ``t1``'s fields in order, then ``t2``'s others."""
    f1, open1 = _field_records(t1)
    f2, open2 = _field_records(t2)
    merged = dict(f1)
    is_open = open1 or open2
    keep1 = is_open == open1 and len(f1) <= len(f2)
    keep2 = is_open == open2 and len(f2) <= len(f1)
    for name, field2 in f2:
        field1 = merged[name] if name in merged else (_OPTIONAL_ANY if open1 else _OPTIONAL_NONE)
        r = merged[name] = _union_fields(field1, field2, visited)
        keep1 = keep1 and len(visited) < 5 and _field_equal(r, field1)
        keep2 = keep2 and len(visited) < 5 and _field_equal(r, field2)
    second = dict(f2)
    for name, field1 in f1:
        field2 = second[name] if name in second else (_OPTIONAL_ANY if open2 else _OPTIONAL_NONE)
        r = merged[name] = _union_fields(field1, field2, visited)
        keep1 = keep1 and len(visited) < 5 and _field_equal(r, field1)
        keep2 = keep2 and len(visited) < 5 and _field_equal(r, field2)
    if keep2:
        return t2
    if keep1:
        return t1
    return MType("record", fields=tuple((n, f[0]) for n, f in merged.items()), open=is_open,
                 optional=tuple(n for n, f in merged.items() if f[1]))


def _union_fields(field1: tuple, field2: tuple, visited: list) -> tuple:
    """TY26. With 5 or more types on the visited set Desktop defers the field's union to its first read, by when the
    union has returned and its set is empty again: computed here at once over an empty set, the same result."""
    if len(visited) >= 5:
        return _union_fields_now(field1, field2, [])
    return _union_fields_now(field1, field2, visited)


def _union_fields_now(field1: tuple, field2: tuple, visited: list) -> tuple:
    u = _union(field1[0], field2[0], visited)
    optional = field1[1] or field2[1]
    if optional == field2[1] and _eq(u, field2[0]):
        return field2
    if optional == field1[1] and _eq(u, field1[0]):
        return field1
    return (u, optional)


def _functions(t1: MType, t2: MType, visited: list) -> MType:
    """TY27: TypeAlgebra.UnionFunctionTypes (``records_types.union_functions``)."""
    from .records_types import union_functions
    return union_functions(t1, t2, visited)


_STRUCTURED = {"list": _lists, "table": _tables, "record": _records, "function": _functions}


# --- Type.Is, Type.ListItem, Type.Union (TY15, TY17, TY29) ------------------------------------------------------------

def is_compatible(t1: MType, t2: MType) -> bool:
    """TypeValue.IsCompatibleWith (TY15, TY30): by kind and nullability; a list, record, table or function type is
    compatible with its kind's own type (nullable or not) and with itself."""
    from .helpers import non_nullable
    other_any = _kind(t2) == "any"
    k1 = t1.kind
    if k1 == "any":
        return other_any and _nullable(t2)
    if k1 == "anynonnull":
        return other_any
    if k1 == "none":
        return other_any or t2.kind == "none"
    if k1 == "null":
        return _nullable(t2)
    if k1 in ("list", "record", "table", "function"):
        return other_any or _eq(non_nullable(t2), MType(k1)) or _eq(t2, t1)
    if not t1.nullable:
        return other_any or k1 == t2.kind
    return (other_any or k1 == t2.kind) and _nullable(t2)


def _need_type(v: Any) -> MType:
    from .dates import cast_error
    v = force(v)
    if not isinstance(v, MType):
        raise cast_error(v, "Type")
    return v


def _type_is(t1: Any, t2: Any) -> bool:
    a = _need_type(t1)
    return is_compatible(a, _need_type(t2))


def _type_list_item(t: Any) -> MType:
    from .dates import cast_error
    t = _need_type(t)
    if t.kind != "list":
        from .helpers2 import _other_kind
        raise _other_kind(t, MType("list"))              # AsListType: "We cannot convert Type to List type." (RT2)
    return item_type(t)


def _type_union(types: Any) -> MType:
    """Type.Union (TY29): ``Union(acc, item)`` folded from ``none``, so a later equal type wins."""
    from .dates import cast_error
    types = force(types)
    if not isinstance(types, list):
        raise cast_error(types, "List")
    acc = NONE
    for t in types:
        acc = type_union(acc, _need_type(t))
    return acc


LIST_TYPES: dict[str, Any] = {
    "Type.Is": Function("Type.Is", _type_is, 2, 2),
    "Type.ListItem": Function("Type.ListItem", _type_list_item, 1, 1),
    "Type.Union": Function("Type.Union", _type_union, 1, 1),
}
DECLARED_LIST_TYPES: dict[str, MType] = {
    "Type.Is": MType("logical"), "Type.ListItem": MType("type"), "Type.Union": MType("type"),
}
