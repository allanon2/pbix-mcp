"""List.Buffer, List.Sort, List.Reverse, List.FirstN, List.LastN, List.Skip (= List.RemoveFirstN), List.Range,
List.RemoveLastN, List.Alternate, List.Split and List.Combine, as Power Query evaluates them (pivot-studio #390; the
rule ids are the audit's LX1-LX35, ``audit-m-lists.md``).

Two kinds of lazy list (LX7). A reference-passing list (a count's FirstN and Skip, Alternate, Split's pages, Reverse,
Buffer) moves the source's items without reading them: an error item stays that item's ``CellError``. A value-reading
one (a condition's FirstN and Skip, Sort, Combine's outer list) reads values as it goes, and a failure ends the
enumeration: it is raised to the reader, as List.Transform raises its source's failure (HL37). Either way a failure
of the source's own enumeration (List.Select's) is raised where it is met. Every enumeration enumerates the source
again (StreamedListValue), except Reverse's, which keeps the items it read (LX19).

List.Range and List.RemoveLastN are M in Desktop's library (ListModule): they are evaluated from that M here, so
their parameter checks are the evaluator's for any M function (J13).

Known differences: an inconsistent comparer that drives List.Sort's partition off the array is refused (LX33: .NET's
ArgumentException isn't caught by List.Sort, and what Desktop reports is unmeasured); List.FirstN inside a
Table.Group aggregation takes the plain path, not the accumulator rewrite (LX11, unmeasured).
"""
from __future__ import annotations

from collections import deque
from typing import Any, Iterator, Optional

from .covid_lists import MISSING, SelectedList
from .values import force_keep, CellError, Function, LazyItems, MError, force, settle
from .values import Refusal  # noqa: E402  (#399: refusals aren't M errors)

_INT32_MAX = 2 ** 31 - 1


# --- shared checks (LX2-LX6) ------------------------------------------------------------------------------------------

def _cast(value: Any, type_name: str) -> MError:
    from .dates import cast_error
    return cast_error(value, type_name)


def _list_arg(value: Any) -> list:
    value = force(value)
    if not isinstance(value, list):
        raise _cast(value, "List")                       # LX2: `as list`, not nullable
    return value


def _is_number(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _number_arg(value: Any) -> Any:
    value = force(value)
    if not _is_number(value):
        raise _cast(value, "Number")                     # LX2: `as number`
    return value


def _nullable_number_arg(value: Any) -> Any:
    value = force(value)
    if value is not None and not _is_number(value):
        raise _cast(value, "Number")                     # LX2: `as nullable number`
    return value


def _int32(v: Any) -> int:
    from .dates import _int32 as as_integer32
    return as_integer32(v)                               # LX3


def _int64(v: Any) -> int:
    from .helpers2 import _int64 as as_integer64
    return as_integer64(v)                               # LX3


def _out_of_range(name: str, value: Any) -> MError:
    return MError("Expression.Error", f"The '{name}' argument is out of range.", value)   # LX4


def _not_count_or_condition(items: list) -> MError:
    return MError("Expression.Error", "We expected a CountOrCondition value.", items)      # LX5: the list as detail


def _logical(result: Any) -> bool:
    result = force(result)
    if not isinstance(result, bool):                     # LX6: AsBoolean; null is a cast error too
        raise _cast(result, "Logical")
    return result


def _refs(source: list) -> Iterator[Any]:
    """The source's items as references (LX7a): an item's ``CellError`` is passed on; a failure of a lazy source's
    enumeration (a ``CellError`` from a list whose ``failure_ends``) is raised. The source is opened here, at once
    (``list.GetEnumerator()``, which a sorted or reversed source does its work in), as each .NET enumerator below
    opens its source when it is created, whatever it then reads."""
    # a streamed slice's own references (a delayed item unread, #403); a plain list's stored items
    it = source._enumerate() if isinstance(source, _Streamed) else \
        list.__iter__(source) if isinstance(source, LazyItems) else iter(source)
    ends = getattr(source, "failure_ends", False)

    def items():
        for item in it:
            if ends and isinstance(item, CellError):
                raise item.error
            yield item
    return items()


def _source_type(out: Any, source: list) -> Any:
    from .list_types import list_type_of
    out._list_type = lambda: list_type_of(source)        # TY8: the source's type object
    return out


def _column_typed(out: Any, source: list) -> Any:
    """A column list's fold (LX10, LX15, LX34): a new column list typed ``{column type}`` (TY10)."""
    from .list_types import column_item, new_list_type, once
    out._column_item = source._column_item
    out._list_type = once(lambda: new_list_type(column_item(source)))
    return out


def _is_column(source: list) -> bool:
    return getattr(source, "_column_item", None) is not None    # a FoldableListValue


# --- the lazy list base -----------------------------------------------------------------------------------------------

class _Streamed(SelectedList):
    """A StreamedListValue: holds no items; every read runs ``_enumerate`` again. Its ``CellError``s are items'
    (``failure_ends`` False); a failure of its enumeration is raised."""

    failure_ends = False

    def __init__(self, source: list):
        list.__init__(self)
        self._source, self._selection = source, None

    def _enumerate(self) -> Iterator[Any]:
        raise NotImplementedError

    def __iter__(self):
        """The items as a reader takes them: a delayed one run as it is reached (#403)."""
        return (settle(x) for x in self._enumerate())

    def items(self) -> list:
        return list(iter(self))

    def element(self, i: int) -> Any:
        """Item i, enumerating no further; MISSING past the end."""
        for k, item in enumerate(self._enumerate()):
            if k == i:
                return force_keep(item)          # item access: the item's object (MD24)
        return MISSING

    def __len__(self) -> int:
        return sum(1 for _ in self._enumerate())     # counted, none read

    def __bool__(self) -> bool:
        for _ in self._enumerate():
            return True
        return False

    def __eq__(self, other: Any) -> bool:
        return self.items() == (other.items() if isinstance(other, SelectedList) else other)

    def __repr__(self) -> str:
        return f"{type(self).__name__}({self._source!r})"

    __hash__ = None  # type: ignore[assignment]


# --- FirstN, Skip, Alternate: counts (LX8, LX15, LX21-LX23) ---------------------------------------------------------

class _Take(_Streamed):
    """TakeListValue: the first ``n`` items, reading the source no further (LX8)."""

    def __init__(self, source: list, n: int):
        super().__init__(source)
        self._n = n

    def _enumerate(self):
        return self._take(_refs(self._source))           # TakeEnumerator(list.GetEnumerator(), count)

    def _take(self, it):
        if self._n <= 0:
            return
        taken = 0
        for item in it:
            yield item
            taken += 1
            if taken == self._n:
                return


class _Skip(_Streamed):
    """SkipListValue: the items after the first ``n``, which are passed over unread (LX15)."""

    def __init__(self, source: list, n: int):
        super().__init__(source)
        self._n = n

    def _enumerate(self):
        return self._skip(_refs(self._source))           # SkipEnumerator(list.GetEnumerator(), count)

    def _skip(self, it):
        for _ in range(self._n):
            if next(it, MISSING) is MISSING:
                return
        yield from it


class _Alternate(_Streamed):
    """AlternateListValue's SkipManyEnumerator (LX23): ``initial_take`` items, then repeatedly skip ``skip_count``
    and, while ``take_count`` > 0, take ``take_count``; it ends with the source."""

    def __init__(self, source: list, initial_take: int, skip_count: int, take_count: int):
        super().__init__(source)
        self._initial, self._skip, self._take = initial_take, skip_count, take_count

    def _enumerate(self):
        return self._alternate(_refs(self._source))      # SkipManyEnumerator(list.GetEnumerator(), ...)

    def _alternate(self, it):
        initial_take = self._initial
        while True:
            if initial_take > 0:
                item = next(it, MISSING)
                if item is MISSING:
                    return
                initial_take -= 1
                yield item
                continue
            for _ in range(self._skip):
                if next(it, MISSING) is MISSING:
                    return
            if self._take <= 0:
                return
            initial_take = self._take


# --- FirstN, Skip: conditions (LX9, LX16) ---------------------------------------------------------------------------

class _TakeWhile(_Streamed):
    """TakeWhileListValue: items while the condition holds; each item's value is read and tested, the first false
    ends it; an error item, the condition's error or a non-logical result ends the enumeration (LX9)."""

    def __init__(self, source: list, whilst: Function):
        super().__init__(source)
        self._whilst = whilst

    def _enumerate(self):
        return self._take_while(_refs(self._source))     # TakeWhileEnumerator(list.GetEnumerator(), whilst)

    def _take_while(self, it):
        for item in it:
            if not _logical(self._whilst.invoke([force(item)])):
                return
            yield item


class _SkipWhile(_Streamed):
    """SkipWhileListValue: items are read and tested while the condition holds; from the first false on, every
    item is passed unread (LX16)."""

    def __init__(self, source: list, whilst: Function):
        super().__init__(source)
        self._whilst = whilst

    def _enumerate(self):
        return self._skip_while(_refs(self._source))     # SkipWhileEnumerator(list.GetEnumerator(), whilst)

    def _skip_while(self, it):
        for item in it:
            if not _logical(self._whilst.invoke([force(item)])):
                yield item
                break
        yield from it


# --- Reverse (LX19) -------------------------------------------------------------------------------------------------

class _Reversed(_Streamed):
    """List.Reverse's lazy list: the first read enumerates the whole source (references) and keeps it reversed;
    later reads don't enumerate it again. ``type list`` (TY9)."""

    def __init__(self, source: list):
        super().__init__(source)
        self._kept: Optional[list] = None

    def _enumerate(self):
        if self._kept is None:
            kept = list(_refs(self._source))
            kept.reverse()
            self._kept = kept
        return iter(self._kept)

    def __len__(self) -> int:
        return len(list(self._enumerate()))


# --- Split (LX25): PagedListValue ---------------------------------------------------------------------------------

class _SinglePageEnumerator:
    """PagedListValue.SinglePageEnumerator: a page's items from the outer pass's enumerator, its first item already
    moved to; ``next_page`` drains what the page hasn't read into a buffer before the outer pass moves on."""

    def __init__(self, enumerator: Iterator[Any], first: Any, page_size: int):
        self._enumerator: Optional[Iterator[Any]] = enumerator
        self._current = first
        self._remaining = page_size
        self._first_item = True
        self._buffered = False

    def move_next(self) -> bool:
        if self._remaining == 0:
            return False
        self._remaining -= 1
        if self._first_item:
            self._first_item = False
            return True
        if self._enumerator is not None:
            item = next(self._enumerator, MISSING)
            if item is MISSING:
                return False
            self._current = item
            return True
        return False

    @property
    def current(self) -> Any:
        return self._current

    def next_page(self) -> None:
        if not self._buffered and self._remaining != 0:
            remaining = self._remaining
            kept = []
            while self.move_next():
                kept.append(self._current)
            self._first_item = False
            self._remaining = remaining
            self._enumerator = iter(kept)
            self._buffered = True


class _SinglePage:
    """PagedListValue.SinglePage: the page's shared enumerator, given out to its first enumeration only."""

    def __init__(self, enumerator: Iterator[Any], first: Any, page_size: int):
        self.page = _SinglePageEnumerator(enumerator, first, page_size)
        self._first_enumeration = True

    def get_enumerator(self) -> Optional[_SinglePageEnumerator]:
        if self._first_enumeration:
            self._first_enumeration = False
            return self.page
        return None


class _Page(_Streamed):
    """SplitFunctionValue's Page: its first enumeration shares the outer pass; a later one is ``Take(Skip(list,
    offset), pageSize)`` over the source again. Typed as the source (TY8)."""

    def __init__(self, source: list, single: _SinglePage, offset: int, page_size: int):
        super().__init__(source)
        self._single, self._offset, self._size = single, offset, page_size

    def _enumerate(self):
        page = self._single.get_enumerator()
        if page is None:
            return _Take(_Skip(self._source, self._offset), self._size)._enumerate()   # references (#403's review)
        return self._shared(page)

    @staticmethod
    def _shared(page: _SinglePageEnumerator):
        while page.move_next():
            yield page.current


class _Split(_Streamed):
    """PagedListValue's SplitEnumerator: moving to the next page drains the current one, then reads the next
    page's first item; the source's end ends it. ``type list`` (TY9)."""

    def __init__(self, source: list, page_size: int):
        super().__init__(source)
        self._size = page_size

    def _enumerate(self):
        return self._pages(_refs(self._source))          # SplitEnumerator(..., enumerable.GetEnumerator())

    def _pages(self, it):
        single: Optional[_SinglePage] = None
        offset = 0
        while True:
            if single is not None:
                offset += self._size
                single.page.next_page()
            first = next(it, MISSING)
            if first is MISSING:
                return
            single = _SinglePage(it, first, self._size)
            yield _source_type(_Page(self._source, single, offset, self._size), self._source)


# --- Combine (LX26, LX27) -----------------------------------------------------------------------------------------

class _Combined(_Streamed):
    """ListValue.Combine: each list of ``lists`` is read and cast when reached; its items are passed unread. The
    type is TY11's union, computed once at its first read (``list_types.CombinedList``'s rule)."""

    def __init__(self, lists: list):
        super().__init__(lists)
        from .list_types import once
        self._list_type = once(self._union)              # an attribute, so Value.ReplaceType can replace it

    def _enumerate(self):
        for part in _refs(self._source):
            yield from _refs(_list_arg(part))

    def _union(self):
        from .list_types import NONE, item_type, list_type_of, new_list_type, type_union
        acc = NONE
        for part in _refs(self._source):
            acc = type_union(acc, item_type(list_type_of(_list_arg(part))))
        return new_list_type(acc)


# --- Sort (LX28-LX35) ---------------------------------------------------------------------------------------------

class _SortOrder:
    __slots__ = ("selector", "comparer", "ascending")

    def __init__(self, selector: Optional[Function], comparer: Optional[Function], ascending: bool):
        self.selector, self.comparer, self.ascending = selector, comparer, ascending


def _as_function(value: Any) -> Function:
    value = force(value)
    if not isinstance(value, Function):
        raise _cast(value, "Function")
    return value


def _is_key_selector(f: Function) -> bool:
    return f.max_args == 1                               # FunctionType.ParameterCount == 1, optionals counted


def _equals_ascending(value: Any) -> bool:
    from .evaluate import _equal
    from .table_ops import ASCENDING
    return _equal(value, ASCENDING)                      # Value.Equals(Order.Ascending)


def _criterion(value: Any) -> _SortOrder:
    """CreateSortCriterion(Value) (LX28)."""
    if not isinstance(value, Function):
        return _SortOrder(None, None, value is None or _equals_ascending(value))
    if _is_key_selector(value):
        return _SortOrder(value, None, True)
    return _SortOrder(None, value, True)


def _criterion_from_list(items: list) -> _SortOrder:
    """CreateSortCriterion(ListValue) (LX30)."""
    n = len(items)
    if n == 0:
        raise MError("Expression.Error", "We expected a ListComparisonCriteria value.", items)
    if n == 1:
        return _criterion(force(items[0]))
    selector = _as_function(items[0])
    if n == 2:
        second = force(items[1])
        if _is_number(second):
            return _SortOrder(selector, None, _equals_ascending(second))
        return _SortOrder(selector, _as_function(second), True)
    ascending = _equals_ascending(force(items[1]))
    return _SortOrder(selector, _as_function(items[2]), ascending)


def _sort_criteria(value: Any) -> list[_SortOrder]:
    """CreateSortCriteria (LX28, LX29)."""
    if not isinstance(value, list):
        return [_criterion(value)]
    if len(value) >= 2:
        second = force(value[1])
        if _is_number(second) or (isinstance(second, Function) and not _is_key_selector(second)):
            return [_criterion_from_list(value)]
    out = []
    for item in value:
        item = force(item)
        if isinstance(item, list):
            out.append(_criterion_from_list(item))
        else:
            out.append(_SortOrder(_as_function(item), None, True))
    return out


def _negate32(c: int) -> int:
    return c if c == -2 ** 31 else -c                    # C#'s unchecked negation of an Int32


def _comparer(orders: Optional[list[_SortOrder]]):
    """TableSortOrder.ToComparer (LX31); None is the lax default."""
    from .table_ops import lax_compare
    if orders is None:
        return lax_compare

    def one(order: _SortOrder):
        sel, cmp = order.selector, order.comparer
        if sel is None and cmp is None:
            base = lax_compare
        elif sel is None:
            def base(x: Any, y: Any) -> int:
                return _int32(force(cmp.invoke([x, y])))
        elif cmp is None:
            def base(x: Any, y: Any) -> int:
                return lax_compare(force(sel.invoke([x])), force(sel.invoke([y])))
        else:
            def base(x: Any, y: Any) -> int:
                return _int32(force(cmp.invoke([force(sel.invoke([x])), force(sel.invoke([y]))])))
        if order.ascending:
            return base
        return lambda x, y: _negate32(base(x, y))

    comparers = [one(o) for o in orders]
    if len(comparers) == 1:
        return comparers[0]

    def each(x: Any, y: Any) -> int:
        for c in comparers:
            n = c(x, y)
            if n != 0:
                return n
        return 0
    return each


class _Sorted(_Streamed):
    """SortListValue (LX32): every enumeration reads every item's value, copies them and sorts the copy with .NET's
    Array.Sort (introsort, not stable); its count is the source's, unsorted. Typed as the source (LX35)."""

    def __init__(self, source: list, compare: Any):
        super().__init__(source)
        self._compare = compare

    def _enumerate(self):
        from .table_ops import BadComparer, introsort
        values = [force_keep(item) for item in _refs(self._source)]   # ToArray: an error item fails it; items kept (MD37)
        try:
            introsort(values, self._compare)
        except BadComparer:
            raise Refusal("Expression.Error", "List.Sort: a comparer giving inconsistent results isn't supported "
                                             "yet.") from None   # LX33: Desktop's answer unmeasured
        return iter(values)

    def __len__(self) -> int:
        return len(self._source)                         # LargeCount: the source's


# --- the functions ------------------------------------------------------------------------------------------------

def _first_n(items: Any, count_or_condition: Any) -> list:
    items = _list_arg(items)
    c = force(count_or_condition)
    if _is_number(c):                                    # Take (LX8)
        if c < 0:
            raise _out_of_range("count", c)
        if _is_column(items):
            return _column_typed(_Take(items, _int64(c)), items)   # LX10
        return _source_type(_Take(items, _int32(c)), items)
    if isinstance(c, Function):
        return _source_type(_TakeWhile(items, c), items)          # LX9
    raise _not_count_or_condition(items)


def _last_n(items: Any, count_or_condition: Any = None) -> list:
    items = _list_arg(items)
    c = force(count_or_condition)
    if _is_number(c):                                    # LX12
        n = _int64(c)
        if n < 0 or n > _INT32_MAX:
            raise _out_of_range("count", c)
        if n == 0:
            return []
        return list(deque(_refs(items), maxlen=n))       # the ring buffer's last n, in order
    if isinstance(c, Function):                          # LX13: buffered, walked from the end
        buffered = list(_refs(items))
        run = []
        for item in reversed(buffered):
            value = force_keep(item)                     # the items kept (MD37)
            if not _logical(c.invoke([value])):
                break
            run.append(value)
        run.reverse()
        return run
    raise _not_count_or_condition(items)                 # LX14: null and the one-argument form too


def _skip(items: Any, count_or_condition: Any = None) -> list:
    items = _list_arg(items)
    c = force(count_or_condition)
    if c is None:
        c = 1                                            # LX15: null is one
    if _is_number(c):
        if c < 0:
            raise _out_of_range("countOrCondition", c)
        if _is_column(items):
            return _column_typed(_Skip(items, _int64(c)), items)
        return _source_type(_Skip(items, _int32(c)), items)
    if isinstance(c, Function):
        return _source_type(_SkipWhile(items, c), items)          # LX16
    raise _not_count_or_condition(items)


def _alternate(items: Any, count: Any, repeat_interval: Any = None, offset: Any = None) -> list:
    items = _list_arg(items)
    count = _number_arg(count)
    repeat_interval = _nullable_number_arg(repeat_interval)
    offset = _nullable_number_arg(offset)
    if repeat_interval is None and offset is None:
        return _skip(items, count)                       # LX21
    if count < 0:                                        # LX22, in the code's order
        raise _out_of_range("count", count)
    if repeat_interval is None:
        raise _cast(None, "Number")                      # repeatInterval.AsNumber
    if repeat_interval < 0:
        raise _out_of_range("repeatInterval", repeat_interval)
    if offset is not None and offset < 0:
        raise _out_of_range("offset", offset)
    initial = _int32(offset) if offset is not None else 0
    return _source_type(_Alternate(items, initial, _int32(count), _int32(repeat_interval)), items)


def _split(items: Any, page_size: Any) -> list:
    items = _list_arg(items)
    page_size = _number_arg(page_size)                   # LX1: TypeValue.Int32, a kind check
    n = _int32(page_size)
    if n < 1:
        raise _out_of_range("pageSize", page_size)
    return _Split(items, n)                              # the outer list: type list (TY9)


def _buffer(items: Any) -> list:
    from .list_types import TypedList, list_type_of
    items = _list_arg(items)
    kept = list(_refs(items))                            # LX24: at the call, references only
    out = TypedList(kept, list_type_of(items))           # NewType(list.Type), read at the call
    from .metadata import is_empty, meta_of, new_meta
    m = meta_of(items)
    return out if is_empty(m) else new_meta(out, m)      # NewMeta(list.MetaValue) (MD27)


def _reverse(items: Any) -> list:
    return _Reversed(_list_arg(items))                   # LX19


def _combine(lists: Any) -> list:
    return _Combined(_list_arg(lists))                   # LX26: nothing read at the call


def _sort(items: Any, comparison_criteria: Any = None) -> list:
    items = _list_arg(items)
    criteria = force(comparison_criteria)
    if _is_column(items):                                # LX34: TryGetSortOrder
        orders = _sort_criteria(criteria)
        if len(orders) == 1 and orders[0].selector is None and orders[0].comparer is None:
            return _column_typed(_Sorted(items, _comparer(orders)), items)
    orders = None if criteria is None else _sort_criteria(criteria)   # CreateComparer (LX28)
    return _source_type(_Sorted(items, _comparer(orders)), items)


# List.Range and List.RemoveLastN: ListModule's M, as Desktop's library defines them.
_RANGE_M = """(list as list, offset as number, optional count as number) as list =>
let
    skippedInput = List.Skip(list, offset)
in
    if (count = null) then skippedInput
    else List.FirstN(skippedInput, count)"""

_REMOVE_LAST_N_M = """(list as list, optional countOrCondition) as list =>
    List.Reverse(List.Skip(List.Reverse(list), countOrCondition))"""


def _m_defined(source: str):
    def factory(evaluator: Any) -> Function:
        from .evaluate import _Scope, compile_document
        return evaluator.eval(compile_document(source), _Scope({}, None))   # the library's names, not the user's
    return factory


_SKIP = Function("List.Skip", _skip, 1, 2)

# LX1: the declared return types (FirstN and LastN `as any`, the rest `as list`)
DECLARED_SLICES: dict[str, Any] = {}

LIST_SLICES: dict[str, Any] = {
    "List.Buffer": Function("List.Buffer", _buffer, 1, 1),
    "List.Sort": Function("List.Sort", _sort, 1, 2),
    "List.Reverse": Function("List.Reverse", _reverse, 1, 1),
    "List.FirstN": Function("List.FirstN", _first_n, 2, 2),
    "List.LastN": Function("List.LastN", _last_n, 1, 2),
    "List.Skip": _SKIP,
    "List.RemoveFirstN": _SKIP,                          # LX1: the same function value
    "List.Range": _m_defined(_RANGE_M),
    "List.RemoveLastN": _m_defined(_REMOVE_LAST_N_M),
    "List.Alternate": Function("List.Alternate", _alternate, 2, 4),
    "List.Split": Function("List.Split", _split, 2, 2),
    "List.Combine": Function("List.Combine", _combine, 1, 1),
}


def _declare() -> None:
    from .list_types import LIST
    from .values import ANY
    for name in LIST_SLICES:
        DECLARED_SLICES[name] = ANY if name in ("List.FirstN", "List.LastN") else LIST


_declare()
