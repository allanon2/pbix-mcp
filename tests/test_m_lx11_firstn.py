"""List.FirstN inside Table.Group's accumulator rewrite (pivot-studio #396; audit-m-lists LX11, measured by #394).

Desktop's FirstN reads ``countOrCondition.AsNumber`` and Take's ``AsInteger32`` to build its accumulator; where either
throws the invocation isn't rewritten (MR4), so a condition takes the plain path (Desktop's ``3``). A count has no
negative check: chained it selects nothing (Desktop's ``null``, an empty sum), and as the outer accumulator
``new List<IValueReference>(-1)`` fails the whole refresh with .NET's message."""
import pytest

from pbix_mcp.m import EngineFailure, evaluate
from pbix_mcp.m.accumulate import plan
from pbix_mcp.m.values import CellError, MError, force

COLS = ["k", "v"]


def cells(expr: str) -> list:
    return [r[1:] for r in evaluate(expr).rows]


def one(body: str, rows: str = "{{1, 1}, {1, 2}}") -> object:
    c = cells(f'Table.Group(#table({{"k", "v"}}, {rows}), {{"k"}}, {{{{"a", {body}}}}})')
    assert len(c) == 1
    return c[0][0]


def items(value) -> list:
    assert isinstance(value, list), value
    return [force(x) for x in value]


def test_desktops_measured_answers():
    # lx11_group_rewrite: a condition is the plain path's 3; a negative count chained is an empty sum, null
    c = cells('Table.Group(#table({"g", "v"}, {{1, 1}, {1, 2}}), {"g"}, {{"a", each List.Sum(List.FirstN([v], '
              'each _ > 0)), type any}, {"b", each List.Sum(List.FirstN([v], -1)), type any}})')
    assert c == [[3, None]]


def test_a_count_is_rewritten_a_condition_null_fraction_or_wide_count_is_not():
    assert plan(evaluate("each List.Sum(List.FirstN([v], 1))"), COLS) is not None
    assert plan(evaluate("each List.FirstN([v], 1)"), COLS) is not None
    assert plan(evaluate("each List.FirstN([v], -1)"), COLS) is not None     # no negative check
    for count in ("(x) => true", "null", "1.5", "2147483648", '"1"'):
        assert plan(evaluate(f"each List.Sum(List.FirstN([v], {count}))"), COLS) is None, count
        assert plan(evaluate(f"each List.FirstN([v], {count})"), COLS) is None, count


def test_the_terminal_negative_count_fails_the_whole_evaluation_not_a_cell():
    with pytest.raises(EngineFailure) as e:
        one("each List.FirstN([v], -1)", "{{1, 1}}")
    assert e.value.message == "Non-negative number required.\r\nParameter name: capacity"
    assert not isinstance(e.value, MError)                    # no try absorbs it
    with pytest.raises(EngineFailure):           # a try around the table doesn't absorb it either
        evaluate('try Table.Group(#table({"k", "v"}, {{1, 1}}), {"k"}, {{"a", each List.FirstN([v], -1)}}){0} '
                 'otherwise 0')
    # a try inside the body isn't rewritten (MR3): the plain path's M error, which the try absorbs
    assert one("each try List.FirstN([v], -1) otherwise 0", "{{1, 1}}") == 0


def test_the_terminal_negative_count_over_no_groups_creates_no_accumulator():
    assert cells('Table.Group(#table({"k", "v"}, {}), {"k"}, {{"a", each List.FirstN([v], -1)}})') == []


def test_the_terminal_count_keeps_its_first_items_unread():
    assert items(one("each List.FirstN([v], 2)", "{{1, 1}, {1, 2}, {1, 3}}")) == [1, 2]
    assert items(one("each List.FirstN([v], 0)")) == []
    # an error cell past the count is never pushed into the buffer; one inside it raises only when read
    assert items(one("each List.FirstN([v], 1)", '{{1, 1}, {1, error "e"}}')) == [1]
    v = one("each List.FirstN([v], 2)", '{{1, error "e"}, {1, 2}}')
    assert not isinstance(v, CellError) and v[1] == 2
    # a transformed item's error is the item's, not the cell's
    w = one('each List.FirstN(List.Transform([v], each if _ = 1 then error "t" else _ * 10), 2)', "{{1, 1}, {1, 2}}")
    assert not isinstance(w, CellError)
    got = list(w)
    assert isinstance(got[0], CellError) and got[0].error.message == "t" and got[1] == 20
    assert one("each List.Count(List.FirstN([v], 2))", '{{1, error "e"}, {1, 2}}') == 2
    with pytest.raises(MError) as e:
        items(v)
    assert e.value.message == "e"


def test_a_select_under_the_terminal_count_tests_every_row():
    # rewritten, every row is pushed through the selection (MR10): row 3's "x" > 0 fails it, past the count
    assert isinstance(one("each List.FirstN(List.Select([v], each _ > 0), 1)", '{{1, 1}, {1, 2}, {1, "x"}}'),
                      CellError)


def test_a_chained_count_stops_what_reaches_the_stages_after_it():
    # FirstN closer to the source: row 2's "x" never reaches the selection
    assert one("each List.Sum(List.Select(List.FirstN([v], 1), each _ > 0))", '{{1, 1}, {1, "x"}}') == 1
    # FirstN after the selection counts only what the selection kept
    assert one("each List.Sum(List.FirstN(List.Select([v], each _ > 1), 2))", "{{1, 1}, {1, 2}, {1, 3}, {1, 4}}") \
        == 5
    assert one("each List.Sum(List.FirstN([v], 0))") is None


def test_each_group_counts_afresh():
    c = cells('Table.Group(#table({"k", "v"}, {{1, 1}, {2, 10}, {1, 2}, {2, 20}}), {"k"}, '
              '{{"a", each List.Sum(List.FirstN([v], 1))}, {"b", each List.Count(List.FirstN([v], 5))}})')
    assert c == [[1, 2], [10, 2]]


FAILING = 'Table.Group(#table({"k"}, {{1}}), {"k"}, {{"a", each List.FirstN([k], -1)}}){0}[a]'


def test_a_transformed_item_is_read_only_when_used():
    # the buffer holds references unread (LL 914): a transform that would fail the refresh runs only on a read
    w = one(f"each List.FirstN(List.Transform([v], (x) => {FAILING}), 1)", "{{1, 1}}")
    assert not isinstance(w, CellError) and len(w) == 1
    with pytest.raises(EngineFailure):
        list(w)


def test_the_failure_comes_as_the_first_row_arrives_before_a_later_key_is_read():
    # GroupQuery creates a group's accumulator when its key is first seen: row 2's key error is never reached
    for kind in ("", ", GroupKind.Local"):
        with pytest.raises(EngineFailure):
            evaluate('Table.Group(#table({"k", "v"}, {{1, 1}, {error "x", 2}}), {"k"}, '
                     f'{{{{"a", each List.FirstN([v], -1)}}}}{kind})').rows


def test_a_count_too_large_to_reserve_fails_the_refresh_or_is_refused():
    # measured at 2147483647 (u396_huge_count); past 0x7FEFFFFF no .NET array holds it (code): the same failure
    for count in ("2147483647", "2146435072"):
        with pytest.raises(EngineFailure) as e:
            one(f"each List.FirstN([v], {count})", "{{1, 1}}")
        assert e.value.message == "Evaluation ran out of memory and can't continue."
    for count in ("2146435071", "268435456"):        # depends on the GC's settings and the memory free: refused
        with pytest.raises(EngineFailure) as e:      # by a failure no try absorbs (the review of .18)
            one(f"each List.FirstN([v], {count})", "{{1, 1}}")
        assert "not supported yet" in e.value.message
    with pytest.raises(EngineFailure):
        evaluate('try Table.Group(#table({"k", "v"}, {{1, 1}}), {"k"}, {{"a", each List.FirstN([v], 100000000)}})'
                 '{0}[a] otherwise 0')
    assert items(one("each List.FirstN([v], 16777216)", "{{1, 1}}")) == [1]
    assert one("each List.Sum(List.FirstN([v], 2147483647))", "{{1, 1}}") == 1    # chained reserves nothing


def test_each_row_is_pushed_as_it_arrives_before_the_next_key_is_read():
    # GroupQuery: AccumulateNext on each row before the next row's key (the review of .18): row 1's selection fails
    # the refresh (a nested negative FirstN) before row 2's key error is reached
    nested = f"(x) => Table.RowCount({FAILING.replace('{0}[a]', '')}) > 0"
    for kind in ("", ", GroupKind.Local"):
        with pytest.raises(EngineFailure):
            evaluate('Table.Group(#table({"k", "v"}, {{1, 1}, {error "later key", 2}}), {"k"}, '
                     f'{{{{"a", each List.FirstN(List.Select([v], {nested}), 1)}}}}{kind})').rows
