"""The #105e probes on the normalizer (review 2026-12-01, x2): Desktop's answers from the NUC, fixtures in
pivot-studio's python/tests/fixtures/m-desktop/e_*.json (Desktop 2.157.1354.0)."""
import pytest

from pbix_mcp.m import evaluate
from pbix_mcp.m.normalize import expression_of, normalize, show
from pbix_mcp.m.values import CellError, MError


def group_s(m: str):
    rows = evaluate(m).rows
    assert len(rows) == 1
    return rows[0][1]


def n(text: str) -> str:
    fn = evaluate(text)
    return show(normalize(expression_of(fn), fn.closure[0]))


def test_e_b_s2_an_inlined_argument_is_not_captured_by_a_let():
    # e_B_S2.json: s = true
    assert group_s('let f = (a) => let x = false in a in Table.Group(#table({"k", "v"}, {{1, true}}), {"k"}, '
                   '{{"s", each List.First(List.Select([v], (x) => f(x)), false)}})') is True


def test_e_b_n2_nor_by_a_let_or_a_record():
    # e_B_N2.json, e_B_N2_record.json: s = null
    assert group_s('let f = (x) => let y = 99 in x in Table.Group(#table({"k", "v"}, {{1, 10}}), {"k"}, '
                   '{{"s", each List.Sum(List.Select([v], (y) => f(y) > 50))}})') is None
    assert group_s('let f = (x) => [y = 99, r = x][r] in Table.Group(#table({"k", "v"}, {{1, 10}}), {"k"}, '
                   '{{"s", each List.Sum(List.Select([v], (y) => f(y) > 50))}})') is None


def test_a_record_keeps_its_own_members_when_renamed():
    # code (CMP 119-131: a member is read as the record's own field): y inside is the field (99), x the argument
    assert group_s('let f = (x) => [y = 99, z = y, r = x + z][r] in Table.Group(#table({"k", "v"}, {{1, 10}}), '
                   '{"k"}, {{"s", each List.Sum(List.Select([v], (y) => f(y) = 109))}})') == 10
    assert evaluate('let f = (x) => [y = 99, r = x][r] in ((y) => f(y))(10)') == 10


def test_e_b_n5_let_a_compiled_let_of_constants_folds():
    # e_B_N5_let.json: a = 1 (the cell's error is never read)
    t = evaluate('Table.TransformColumns(#table({"a"}, {{error "e"}}), {"a", each let x = 1 in x})')
    assert t.rows[0][0] == 1
    assert n("each let x = 1 in x") == "(_) => <1>"
    assert n("each let x = 1, y = x in y").startswith("(_) => let ")                    # y isn't a constant
    assert n("each let x = 1 in x + [v]").startswith("(_) => let ")                     # the body isn't a variable


@pytest.mark.parametrize("fn", ["each try _ otherwise 0", 'each error "f"'])
def test_e_b_n5_a_transform_that_reads_the_cell_keeps_its_error(fn):
    # e_B_N5_try.json, e_B_N5_error.json: the cell's error "e"
    cell = evaluate(f'Table.TransformColumns(#table({{"a"}}, {{{{error "e"}}}}), {{"a", {fn}}})').rows[0][0]
    assert isinstance(cell, CellError) and cell.error.message == "e"


def test_e_b_n4_a_normalizer_error_fails_the_transformed_table():
    # e_B_N4.json: the table fails with "e"
    t = evaluate('let xs = {error "e"} in Table.TransformColumns(#table({"a"}, {{error "cell"}}), '
                 '{"a", each if false then List.Contains(xs, _) else 1})')
    with pytest.raises(MError) as e:
        t.rows
    assert e.value.message == "e"
