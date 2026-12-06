"""List.Union (pivot-studio #400), as Desktop's UnionFunctionValue (Library.cs BagOperationFunctionValue): a bag per
list by the criteria's equality, merged keeping each value's larger count; the lists combined, each item yielded
while its value's count lasts. Expected values: Desktop's own example, and hand traces of that algorithm."""
import pytest

from pbix_mcp.m import MError, evaluate
from pbix_mcp.m.values import CellError


def ev(m):
    v = evaluate(m)
    return [x.error if isinstance(x, CellError) else x for x in v] if isinstance(v, list) else v


@pytest.mark.parametrize("m, want", [
    ("List.Union({{1..5}, {2..6}, {3..7}})", [1, 2, 3, 4, 5, 6, 7]),     # FunctionConstStrings List_Union_Example1
    ("List.Union({{1, 1, 2}, {1, 3}})", [1, 1, 2, 3]),                     # 1 keeps its larger count, 2
    ("List.Union({{1, 3}, {1, 1, 2}})", [1, 3, 1, 2]),                     # first appearance order in the lists combined
    ("List.Union({{2, 1}, {1, 2, 2}, {3}})", [2, 1, 2, 3]),
    ("List.Union({{1, 2}})", [1, 2]),
    ("List.Union({{1, 1}})", [1, 1]),                                       # one list: its own counts, no distinct
    ("List.Union({})", []),
    ("List.Union({{}, {}})", []),
    ('List.Union({{"a", "b"}, {"A", "c"}})', ["a", "b", "A", "c"]),
    ('List.Union({{"a", "b"}, {"A", "c"}}, Comparer.OrdinalIgnoreCase)', ["a", "b", "c"]),
    ('List.Union({{"a", "b"}, {"B", "A", "A"}}, Comparer.OrdinalIgnoreCase)', ["a", "b", "A"]),
    ("List.Union({{1, 2}, {3, 4}}, each _ > 2)", [1, 2, 3, 4]),            # a key selector: false x2, true x2
    ('List.Union({{[k = 1, v = "x"]}, {[k = 1, v = "y"]}}, each [k])', [{"k": 1, "v": "x"}]),
    ("List.Union({{1, null}, {null, null}})", [1, None, None]),
    # NaN equals nothing under the default equality (List.Distinct keeps both): no key is ever found again, so
    # every count read is 0 and nothing is yielded (Dictionary semantics, code-read)
    ("List.Union({{#nan}, {#nan}})", []),
    ("List.Union({{1, #nan}})", [1]),
])
def test_union(m, want):
    got = ev(m)
    got = [dict((k, x[k]) for k in x.fields) if hasattr(x, "fields") else x for x in got]
    assert got == want


def test_the_items_are_the_lists_own():
    assert ev('Value.Metadata(List.Union({{1 meta [t = 1]}, {1 meta [t = 2]}}){0})[t]') == 1
    assert ev('Value.Metadata(List.Union({{true meta [t = 3]}}){0})[t]') == 3          # a logical carrier too (MD37)


def test_it_is_lazy_and_fails_before_its_first_item():
    v = evaluate("List.Union({{1}, 2})")                                     # no error until read
    with pytest.raises(MError, match="We cannot convert the value 2 to type List"):
        v[0]
    assert ev("try List.Count(List.Union({{1}, 2})) otherwise -1") == -1
    for m in ('List.Union({{1}, {error "x"}})', 'List.Union({{1, 2}}, each if _ = 2 then error "x" else _)'):
        got = ev(m)
        assert len(got) == 1 and isinstance(got[0], MError) and got[0].message == "x"   # before the first item
    with pytest.raises(MError, match="We cannot convert the value 1 to type List"):
        evaluate("List.Union(1)")                                            # lists itself: at the call


def test_a_domain_merge_is_list_union():
    m = ('let r = Type.Union({type [a = (Int64.Type meta [DomainValues = {1, 2}])], '
         'type [a = (Int32.Type meta [DomainValues = {2, 3, 1}])]}) in '
         'Value.Metadata(Type.RecordFields(r)[a][Type])[DomainValues]')
    assert ev(m) == [1, 2, 3]


def test_a_key_equal_to_nothing_doesnt_multiply():
    # the review of pin .21: merging into the bag in place doubled #nan's entries per list (2^30 here); Desktop merges
    # into a new dictionary, one entry per key read
    lists = ", ".join(["{#nan}"] + ["{}"] * 30)
    assert ev(f"List.Count(List.Union({{{lists}}}))") == 0

