"""What Table.Sort's and Table.SelectRows' query-expression builder translates, after the normalizer (audit M.N:
MN11 a constant list or record literal folds to a constant, MN18 a let is never inlined and stays a let, MN19 a
nested function collapses to a constant, MN7 an invocation of constants is evaluated). Expected values from the
rules through J25 (a translatable table1 filter moves below a nested join) and J31 (a translatable table1
generator is added below it)."""
from pbix_mcp.m import evaluate
from pbix_mcp.m.table_ops import _key_kind

T1F = '#table({"k", "f"}, {{"A", 1}, {error "x", 0}})'
R = '#table({"r"}, {{"A"}})'


def filtered(cond: str) -> object:
    """1 when the filter moved below the join (the key error's row dropped first, J25), "e" when it stayed above."""
    m = f'Table.SelectRows(Table.NestedJoin({T1F}, {{"k"}}, {R}, {{"r"}}, "n", JoinKind.Inner), {cond})'
    return evaluate(f'try Table.RowCount({m}) otherwise "e"')


def test_j25_a_let_body_never_translates():
    assert filtered("each [f] = 1") == 1
    assert filtered("each let one = 1 in [f] = one") == "e"           # MN18
    assert filtered("each let one = 1 in one = 1") == "e"             # even one not reading the row


def test_j25_a_list_or_record_translates_once_constant():
    assert filtered("each List.Contains({1, 2}, [f])") == 1             # MN11
    assert filtered("each [f] = [a = 1][a]") == 1                      # MN11, MN12
    assert filtered("each List.Contains({[f]}, 1)") == "e"             # reads the row: stays a list
    assert filtered("each [f] = [a = [f]][a]") == "e"


def test_j31_a_let_generator_is_added_above():
    t1 = '#table({"k", "v"}, {{"A", error "e"}})'
    m = f'Table.AddColumn(Table.NestedJoin({t1}, {{"k"}}, {R}, {{"r"}}, "n", JoinKind.Inner), "x", %s, type number)'
    assert evaluate(f'try Table.RowCount({m % "each [v] + 1"}) otherwise "e"') == "e"            # below: read
    assert evaluate(f'try Table.RowCount({m % "each let one = 1 in [v] + one"}) otherwise "e"') == 1   # MN18


def test_sort_key_kinds_after_the_normalizer():
    cols = ["v"]
    assert _key_kind(evaluate("each [v]"), cols) == "column"
    assert _key_kind(evaluate("each if true then [v] else [w]"), cols) == "column"              # B-N7: MN13 first
    inner = evaluate('Table.AddColumn(#table({"v"}, {{1}}), "f", each (x) => [v]){0}[f]')     # an outer each's [v]
    assert _key_kind(inner, cols) == "constant"                                                # B-N7
    assert _key_kind(evaluate("(x) => x[v]"), cols) == "column"
    assert _key_kind(evaluate("each let a = [v] in a"), cols) == "untranslatable"               # MN18
    assert _key_kind(evaluate("each [v] + List.Sum({1, 2})"), cols) == "computed"
    assert _key_kind(evaluate("each {[v]}{0}"), cols) == "untranslatable"                       # MN11
    assert _key_kind(evaluate("each [a = 1][a]"), cols) == "constant"
    assert _key_kind(evaluate("each List.Select({1, 2}, (y) => y > 1){0} + [v]"), cols) == "computed"   # MN19, MN7
    # MN19: a nested function reading the row is a constant invoked with the parameter: an invocation translates
    assert _key_kind(evaluate("each List.Select({1, 2}, (y) => y > [v])"), cols) == "computed"


def test_j25_splits_the_normalized_body():
    # MN13: the constant if folds away, leaving [f] = 1 and Table.RowCount([n]) > 0: [f] = 1 leads and moves below
    assert filtered("each if true then [f] = 1 and Table.RowCount([n]) > 0 else false") == 1
    # MN9: x and false is false, one constant conjunct reading no row: it moves below and keeps nothing
    assert filtered("each Table.RowCount([n]) > 0 and false") == 0
    # without a fold the leading conjunct reads n: nothing moves, the key error is read
    assert filtered("each Table.RowCount([n]) > 0 and [f] = 1") == "e"


def test_j25_a_whole_row_count_reads_only_table1():
    # Table.RowCount is compiled to a constant (MN1); a whole-row use as its argument still counts as table1's, so
    # both conjuncts lead (breadth-first: [f] = 2, then the count) and nothing is left above
    from pbix_mcp.m.joins import _split
    before, after = _split(evaluate("each Table.RowCount(_) = 0 and [f] = 2"), ["k", "f"])
    assert (len(before), len(after)) == (2, 0)
    # (a List.Count case was dropped: List.Count isn't in the fork's library, and its unknown name translated
    # only through review L7's defect)
    before, after = _split(evaluate("each Table.RowCount([n]) = 0 and [f] = 2"), ["k", "f"])
    assert (len(before), len(after)) == (0, 2)


def test_mr3_a_failing_section_member_does_not_translate():
    # an import element access doesn't convert (QueryExpressionBuilder: only binary, constant, field access, if,
    # invocation, unary and the parameter), so a key reading one is untranslatable, as convertible() says
    from pbix_mcp.m.table_ops import translates
    r = evaluate('section S; Bad = error "e"; K = each [v] + Bad; J = each [v] + 1;')
    assert translates(r["K"]) is None
    assert translates(r["J"]) is True


def test_j25_a_whole_row_use_outside_a_count_stays_above():
    # J25: a whole-row use counts as table1's only as Table.RowCount's or List.Count's argument (NJQ 525-547,
    # QueryExpression AllAccess); List.First(_) reads the whole row, so its conjunct can't move, and nothing after a
    # conjunct that can't move moves either
    from pbix_mcp.m.joins import _split
    before, after = _split(evaluate("each List.First(_) = 0 and [f] = 2"), ["k", "f"])
    assert (len(before), len(after)) == (0, 2)
    before, after = _split(evaluate("each [f] = 2 and List.First(_) = 0"), ["k", "f"])
    assert (len(before), len(after)) == (1, 1)
