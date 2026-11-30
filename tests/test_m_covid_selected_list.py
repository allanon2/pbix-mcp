"""List.Select's list (M19) holds no items of its own: every list method must read through its enumeration, so no
reader sees an empty list. Each public method is run on a SelectedList and on list(x), and the answers compared."""
import copy
import json
import pickle

import pytest

from pbix_mcp.m import MError, evaluate
from pbix_mcp.m.covid_lists import SelectedList, plain


def selected() -> SelectedList:
    v = evaluate("List.Select({3, 1, 4, 1, 5, 9, 2, 6}, each _ > 1)")
    assert type(v) is SelectedList
    return v


EXPECTED = [3, 4, 5, 9, 2, 6]

READERS = {
    "len": lambda x: len(x),
    "bool": lambda x: bool(x),
    "iter": lambda x: [*iter(x)],
    "contains_hit": lambda x: 9 in x,
    "contains_miss": lambda x: 1 in x,
    "reversed": lambda x: list(reversed(x)),
    "index": lambda x: x.index(5),
    "index_range": lambda x: x.index(9, 1, 5),
    "count": lambda x: x.count(4),
    "copy": lambda x: x.copy(),
    "getitem": lambda x: x[2],
    "getitem_negative": lambda x: x[-1],
    "slice": lambda x: x[1:4],
    "add": lambda x: x + [0],
    "radd": lambda x: [0] + x,
    "mul": lambda x: x * 2,
    "rmul": lambda x: 2 * x,
    "eq": lambda x: x == EXPECTED,
    "ne": lambda x: x != EXPECTED,
    "lt": lambda x: x < [3, 4],
    "le": lambda x: x <= EXPECTED,
    "gt": lambda x: x > [3, 4, 5],
    "ge": lambda x: x >= [9],
    "list": lambda x: list(x),
    "tuple": lambda x: tuple(x),
    "star": lambda x: [*x],
    "sorted": lambda x: sorted(x),
    "set": lambda x: set(x) == set(EXPECTED),
    "sum": lambda x: sum(x),
    "max": lambda x: max(x),
    "copy.copy": lambda x: copy.copy(x),
    "copy.deepcopy": lambda x: copy.deepcopy(x),
    "pickle": lambda x: pickle.loads(pickle.dumps(x)),
    "json.dumps(plain)": lambda x: json.dumps(plain(x)),
    "join(plain)": lambda x: ",".join(map(str, plain(x))),
}

MUTATORS = {
    "append": lambda x: x.append(7),
    "extend": lambda x: x.extend([7, 8]),
    "insert": lambda x: x.insert(1, 7),
    "pop": lambda x: x.pop(),
    "pop_index": lambda x: x.pop(0),
    "remove": lambda x: x.remove(4),
    "reverse": lambda x: x.reverse(),
    "sort": lambda x: x.sort(),
    "clear": lambda x: x.clear(),
    "setitem": lambda x: x.__setitem__(0, 7),
    "delitem": lambda x: x.__delitem__(1),
    "iadd": lambda x: x.__iadd__([7]),
    "imul": lambda x: x.__imul__(2),
}


def test_the_list_holds_the_expected_items():
    assert list(selected()) == EXPECTED


@pytest.mark.parametrize("name", sorted(READERS))
def test_every_reader_sees_the_items(name):
    assert READERS[name](selected()) == READERS[name](list(EXPECTED))


@pytest.mark.parametrize("name", sorted(MUTATORS))
def test_every_mutator_applies_to_the_items(name):
    x, y = selected(), list(EXPECTED)
    rx, ry = MUTATORS[name](x), MUTATORS[name](y)
    assert list(x) == y and len(x) == len(y) and json.dumps(x) == json.dumps(y)
    assert (rx is x) if ry is y else (rx == ry)


def test_every_public_list_method_is_covered():
    public = {n for n in dir(list) if not n.startswith("_")}
    covered = {n.split("_")[0] for n in READERS} | {n.split("_")[0] for n in MUTATORS}
    assert public <= covered, public - covered


def test_overrides_cover_every_list_dunder_reading_storage():
    for name in ("__contains__", "__reversed__", "__iter__", "__len__", "__getitem__", "__eq__", "__ne__", "__lt__",
                 "__le__", "__gt__", "__ge__", "__add__", "__mul__", "__rmul__", "__iadd__", "__imul__",
                 "__setitem__", "__delitem__", "__reduce_ex__", "__bool__"):
        assert getattr(SelectedList, name) is not getattr(list, name, None), name


def test_a_failed_enumeration_raises_from_every_whole_list_reader():
    x = evaluate('List.Select({1, "a"}, each _ > 0)')
    for read in (len, list.__len__ and (lambda v: 2 in v), lambda v: v.count(1), lambda v: v.copy(), plain,
                 lambda v: copy.copy(v)):
        with pytest.raises(MError):
            read(x)
