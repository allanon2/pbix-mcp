"""Table.Group's accumulator rewrite (audit M.R, MR1-MR12, after the normalizer M.N). Expected values from the rules:
a rewritten List.Select needs a logical on every row (MR8, MR10); anything the rewrite refuses runs the plain
function over the group table, where null drops an item (M21) and List.First stops at the first item (M15)."""
import pytest

from pbix_mcp.m import evaluate
from pbix_mcp.m.accumulate import plan
from pbix_mcp.m.evaluate import force_table
from pbix_mcp.m.values import CellError, MError

NULL_CAST = "We cannot convert the value null to type Logical."


def cells(expr: str) -> list:
    t = evaluate(expr)
    return [r[1:] for r in t.rows]


def one(body: str, rows: str = "{{1, 1}, {1, 2}}", cols: str = '{"k", "v"}', kind: str = "") -> object:
    c = cells(f'Table.Group(#table({cols}, {rows}), {{"k"}}, {{{{"a", {body}}}}}{kind})')
    assert len(c) == 1
    return c[0][0]


def message(cell) -> str:
    assert isinstance(cell, CellError), cell
    return cell.error.message


def test_mr8_a_null_predicate_is_a_cast_error_when_rewritten():
    assert message(one("each List.Sum(List.Select([v], (x) => null))")) == NULL_CAST


def test_mr8_the_plain_path_drops_null():
    # the predicate reads the group (MN19), so the rewrite refuses it (MR5): plain, null drops 2
    assert one("each List.Sum(List.Select([v], (x) => if x = [v]{0} then true else null))") == 1


def test_mr8_a_number_is_a_cast_error_too():
    assert message(one("each List.Sum(List.Select([v], (x) => 1))")) == \
        "We cannot convert the value 1 to type Logical."


def test_mr10_every_row_is_tested_after_list_first_has_its_answer():
    body = "each List.First(List.Select([v], each _ > 1))"
    assert isinstance(one(body, "{{1, 1}, {1, 2}, {1, \"x\"}}"), CellError)
    assert one(body, "{{1, 1}, {1, 2}, {1, 3}}") == 2


def test_mr10_local_groups_too():
    body = "each List.First(List.Select([v], each _ > 1))"
    assert isinstance(one(body, "{{1, 1}, {1, 2}, {1, \"x\"}}", kind=", GroupKind.Local"), CellError)


def test_mr3_a_let_body_takes_the_plain_path():
    assert one("each let s = List.Select([v], each _ > 1) in List.First(s)", "{{1, 1}, {1, 2}, {1, \"x\"}}") == 2


def test_mr4_a_non_constant_argument_refuses_the_rewrite():
    assert one("each List.First(List.Select([v], (x) => null), Table.RowCount(_))") == 2


def test_mr4_a_bad_precision_refuses_the_rewrite():
    assert plan(evaluate("each List.Sum(List.Select([v], (x) => null), 7)"), ["k", "v"]) is None
    assert plan(evaluate("each List.Sum(List.Select([v], (x) => null), 1)"), ["k", "v"]) is not None


def test_mr4_padding_gives_list_first_its_default():
    assert one("each List.First(List.Select([v], each _ > 5), -1)") == -1
    assert one("each List.First(List.Select([v], each _ > 5))") is None


def test_mr4_arity_outside_refuses():
    assert plan(evaluate("each Table.RowCount(_, 1)"), ["k", "v"]) is None


def test_mr4_a_library_function_given_directly_is_rewritten():
    assert plan(evaluate("Table.RowCount"), ["k", "v"]) is not None
    assert one("Table.RowCount") == 2


def test_mr5_an_unknown_column_refuses():
    assert plan(evaluate("each List.Sum([z])"), ["k", "v"]) is None
    assert plan(evaluate("each List.Sum([v]?)"), ["k", "v"]) is None


def test_mr5_a_select_over_a_non_function_refuses():
    assert plan(evaluate("each List.Sum(List.Select([v], 1))"), ["k", "v"]) is None


def test_mr6_two_accumulations_and_an_extractor():
    assert one("each List.Sum(List.Select([v], (x) => null)) ?? 0 + Table.RowCount(_)") is not None
    assert one("each List.Sum([v]) + Table.RowCount(_)") == 5
    p = plan(evaluate("each List.Sum([v]) + Table.RowCount(_)"), ["k", "v"])
    assert len(p.accumulations) == 2


def test_mr6_a_group_reference_outside_falls_back_whole():
    assert plan(evaluate("each List.Sum([v]) + [v]{0}"), ["k", "v"]) is None
    assert plan(evaluate("each List.Sum([v]) + Table.RowCount(_) + List.First(_)"), ["k", "v"]) is not None  # _ chains
    assert one("each List.Sum(List.Select([v], (x) => null)) + [v]{0}") is None   # plain: null + 1


def test_mr9_an_error_is_that_cell_only():
    c = cells('Table.Group(#table({"k","v","w"}, {{1, 1, error "e"}, {1, 2, 3}}), {"k"}, '
              '{{"s", each List.Sum([v]) + List.Sum([w])}, {"n", Table.RowCount}})')
    assert message(c[0][0]) == "e" and c[0][1] == 2


def test_mr9_the_first_error_stops_the_accumulation():
    # row 2's null stops it; row 3's "x" would give a comparison error instead
    assert message(one("each List.Sum(List.Select([v], (x) => if x = 1 then true else if x = 2 then null "
                       "else x > 1))", "{{1, 1}, {1, 2}, {1, \"x\"}}")) == NULL_CAST


def test_mr7_list_first_keeps_an_error_cell_unread_until_used():
    assert message(one("each List.First([v])", '{{1, error "e"}, {1, 2}}')) == "e"
    assert one("each Table.RowCount(_)", '{{1, error "e"}, {1, 2}}') == 2


def test_mr7_an_unused_error_cell_is_never_read():
    assert one("each List.First(List.Select([v], (x) => true), 0) + 0", '{{1, 1}, {1, 2}}') == 1


def test_mr2_rewritten_and_plain_aggregations_side_by_side():
    c = cells('Table.Group(#table({"k","v"}, {{1, 1}, {1, 2}, {2, 5}}), {"k"}, '
              '{{"r", each List.Sum(List.Select([v], (x) => null))}, '
              '{"p", each List.Sum(List.Select([v], (x) => if x = [v]{0} then true else null))}, '
              '{"q", each let n = Table.RowCount(_) in n}})')
    assert [message(c[0][0]), c[0][1], c[0][2]] == [NULL_CAST, 1, 2]
    assert [message(c[1][0]), c[1][1], c[1][2]] == [NULL_CAST, 5, 1]


def test_mr12_a_step_predicate_is_a_constant():
    t = cells('let p = (x) => null in Table.Group(#table({"k","v"}, {{1, 1}}), {"k"}, '
              '{{"a", each List.Sum(List.Select([v], p))}})')
    assert message(t[0][0]) == NULL_CAST


def test_mr3_an_accumulation_inside_a_let_is_not_rewritten():
    assert one("each let s = List.Sum(List.Select([v], (x) => null)) in s") is None   # plain: nothing kept


def test_mr9_list_sum_fails_at_the_push_of_a_text_value():
    # the accumulator is chosen and added to at each push: "a" fails before the error cell is reached
    cell = one("each List.Sum([v])", '{{1, "a"}, {1, error "e"}}')
    assert isinstance(cell, CellError) and cell.error.message != "e"
    assert message(one("each List.Sum([v])", '{{1, error "e"}, {1, "a"}}')) == "e"


def test_mn14_an_expanded_sum_is_rewritten():
    assert message(one("each List.Sum({List.Sum(List.Select([v], (x) => null))})")) == NULL_CAST


def test_mn13_an_if_comparison_dropping_the_group_is_a_constant():
    assert one("each (if List.Sum([v]) > 1 then 1 else 2) > 0", '{{1, error "e"}}') is True


def test_mr4_list_sum_keeps_its_precision():
    assert one("each List.Sum([v], Precision.Decimal)", "{{1, 0.1}, {1, 0.2}}") == 0.3
    assert one("each List.Sum([v])", "{{1, 0.1}, {1, 0.2}}") == 0.1 + 0.2


def test_mr9_an_error_cell_after_numbers_is_its_own_error():
    assert message(one("each List.Sum([v])", '{{1, 1}, {1, error "e"}, {1, 2}}')) == "e"
    assert message(one("each List.Sum([v])", '{{1, null}, {1, error "e"}}')) == "e"


def test_mn1_a_failing_step_is_rewritten_and_read_by_the_extractor():
    rows = '{{1, 1}, {1, 2}, {1, "x"}}'
    expr = ('let a = error "e" in Table.Group(#table({"k","v"}, ' + rows + '), {"k"}, '
            '{{"f", each List.First(List.Select([v], each _ > 1)) + a}})')
    cell = evaluate(expr).rows[0][1]
    assert isinstance(cell, CellError) and cell.error.message != "e"     # MR10's comparison error comes first
    expr = 'let a = error "e" in Table.Group(#table({"k","v"}, {{1, 1}}), {"k"}, {{"s", each List.Sum([v]) + a}})'
    assert message(evaluate(expr).rows[0][1]) == "e"


def test_mn13_temporal_fold_drops_the_group_reference(monkeypatch):
    from pbix_mcp.m.evaluate import LIBRARY
    from pbix_mcp.m.values import Function
    monkeypatch.setitem(LIBRARY, "DateTime.From", Function("DateTime.From", lambda v: v, 1, 2))
    expr = ('let d = (x) as date => x in Table.Group(#table({"k","v"}, {{1, error "e"}}), {"k"}, '
            '{{"x", each DateTime.From(d(List.First([v]))) = #datetime(2024, 1, 1, 12, 0, 0)}})')
    assert evaluate(expr).rows[0][1] is False


def test_mn9_an_untyped_left_and_false_is_evaluated_not_folded():
    # MN9 needs the left typed logical or null; List.First([v]) is any, so the extractor computes 1 and false,
    # and BinaryOperator.LogicalAnd casts 1 to logical (CastTypeMismatch)
    assert message(one("each List.First([v]) and false")) == "We cannot convert the value 1 to type Logical."
    assert message(one("each List.First([v]) or true")) == "We cannot convert the value 1 to type Logical."
    assert message(one('each List.First([v]) and false', rows='{{1, error "e"}}')) == "e"
    assert one("each List.First([v]) = 1 and false") is False


SECTION = '''section S;
Bad = error [Reason = "R", Message = "member failed", Detail = 7];
G = Table.Group(#table({"k","v"},{{1,1},{1,2}}), {"k"}, {{"f", each List.First(List.Select([v], (x) => x > Bad))}});
P = Table.Group(#table({"k","v"},{{1,1},{1,2}}), {"k"}, {{"f", each List.Sum([v]) + Bad}});
'''


def test_mn1_a_failing_section_member_raises_its_own_error_where_it_is_read():
    # MN1: a section member is an import element access (Compiler 75-90); folding leaves it when it raises (MN10),
    # and reading it raises the member's error, in a collapsed nested predicate (MN19) and on the plain path alike
    r = evaluate(SECTION)
    for name in ("G", "P"):
        cell = r[name].rows[0][1]
        assert isinstance(cell, CellError) and cell.error.message == "member failed", (name, cell)
        assert cell.error.reason == "R" and cell.error.detail == 7



def test_review_mn10_a_failed_optional_access_keeps_null():
    """B-S1 (review 2026-12-01; code: CFV 324-338): `{1}{5}?` stays optional, so the predicate is true."""
    assert one("each List.Sum(List.Select([v], (x) => {1}{5}? = null))", rows="{{1, 1}}") == 1


@pytest.mark.parametrize("bad,dead", [('{error "e"}', "List.Contains(bad, 0)"), ('{1, error "e"}', "List.Sum(bad)")])
def test_review_a_normalizer_error_fails_the_group(bad, dead):
    """B-S4, B-N3, B-N4 (review 2026-12-01): rests on Desktop's code, not measured (probes e_B-S4, e_B-N3). Reading
    the constant list's error item escapes the normalizer (CFV 262-273, 636-644), the rewriter catches only its own
    NotSupportedException (ARW 20-35), and the accumulable is made in GroupQuery.GetRows (322): enumerating the
    grouped table raises "e", not MR8's cast error nor the plain path's null."""
    m = ('let bad = ' + bad + ' in Table.Group(#table({"k", "v"}, {{1, 1}}), {"k"}, {{"s", each if true '
         'then List.Sum(List.Select([v], (x) => null)) else ' + dead + '}})')
    t = evaluate(m)
    with pytest.raises(MError) as e:
        t.rows
    assert e.value.message == "e"
