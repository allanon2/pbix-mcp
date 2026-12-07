"""The query rewrites normalise with their parameter's type, as QueryExpressionBuilder does (QEB 44-58; pivot-studio
#389, audit-m-normalize.md NZ11, NZ21-NZ23). Measured on Desktop 2.157: nz24 (a join's filter), nz25 (a transformed
column), nz26 (Table.Group's accumulators)."""
import pytest

from pbix_mcp.m import evaluate

J = ('Table.SelectRows(Table.NestedJoin(#table({"k", "f"}, {{"A", 1}, {error "x", 0}}), {"k"}, #table({"r"}, {{"A"}}), '
     '{"r"}, "n", JoinKind.Inner), %s)')


def cell(m):
    return evaluate(f'try Text.From({m}) otherwise "e"')


@pytest.mark.parametrize("condition", [
    "each ([f] as number) = 1",                        # Value.As(_[f], number): an invocation, it translates
    "(r as record) => r[f] = 1",                      # Value.As(r, record) drops: the row is a record
    "each ([f] is number) and [f] = 1",
    "(r as nullable record) => r[f] = 1",
])
def test_a_join_filter_moves_below_the_join(condition):
    assert cell(f"Table.RowCount({J % condition})") == "1"     # the key's error row is dropped first (nz24)


@pytest.mark.parametrize("m, expected", [
    # Value.As(_[a], number) drops over Int64.Type: the constant, the cell never read
    ('Table.TransformColumns(#table(type table [a = Int64.Type], {{error "x"}}), {"a", (x as number) => 1}){0}[a]', "1"),
    ('Table.TransformColumns(#table({"a"}, {{error "x"}}), {"a", (x as number) => 1}){0}[a]', "e"),       # any: kept
    ('Table.TransformColumns(#table(type table [a = Int64.Type], {{error "x"}}), {"a", (x as text) => 1}){0}[a]', "e"),
    ('Table.TransformColumns(#table(type table [a = nullable number], {{error "x"}}), {"a", (x as nullable number) '
     '=> 1}){0}[a]', "1"),
])
def test_a_transformed_column_reads_its_cell_only_when_the_check_stays(m, expected):
    assert cell(m) == expected                                  # nz25


@pytest.mark.parametrize("aggregation", [
    '(g as table) => List.First(List.Select(g[v], each _ > 1))',
    'each List.First(List.Select([v], each _ > 1)) as number',
    'each List.First(List.Select([v], each (_ as number) > 1))',
])
def test_a_typed_group_aggregation(aggregation):
    t = '#table({"k", "v"}, {{1, 1}, {1, 2}, {1, "x"}})'
    assert cell(f'Table.Group({t}, {{"k"}}, {{{{"f", {aggregation}}}}}){{0}}[f]') == "e"     # nz26


def test_the_group_parameter_is_a_table():
    # `_` in an aggregation is the group's table: `_[v]` is a column's list, never the column's type (NZ21)
    from pbix_mcp.m.normalize import flow_type, normalize, _ROW
    from pbix_mcp.m import ast
    from pbix_mcp.m.values import MType
    token = _ROW.set(("_", {"v": MType("number")}, "table"))
    try:
        assert flow_type(ast.FieldAccess(ast.Identifier("_"), "v")).kind == "any"
        assert flow_type(ast.Identifier("_")).kind == "table"
    finally:
        _ROW.reset(token)
    token = _ROW.set(("_", {"v": MType("number")}, "record"))
    try:
        assert flow_type(ast.FieldAccess(ast.Identifier("_"), "v")).kind == "number"
        assert flow_type(ast.Identifier("_")).kind == "record"
    finally:
        _ROW.reset(token)


def test_a_typed_group_aggregation_is_rewritten():
    # `as` on an aggregation is Value.As (NZ11, with the group's table type), an invocation that converts: the
    # aggregation is rewritten (MR10), every row read, so the comparison error on "x" comes before `a`'s, as for the
    # untyped form (mn_let_error, measured); plain, List.First would stop at 2 and `a` would raise "e". Code-read
    a = ('let a = error "e" in (try Table.Group(#table({"k", "v"}, {{1, 1}, {1, 2}, {1, "x"}}), {"k"}, '
         '{{"f", %s}}){0}[f])[Error][Message]')
    untyped = evaluate(a % 'each List.First(List.Select([v], each _ > 1)) + a')
    typed = evaluate(a % 'each (List.First(List.Select([v], each _ > 1)) + a) as number')
    assert untyped != "e" and typed == untyped


def test_a_nested_parameter_named_like_the_row_keeps_typed_functions_rewritten():
    # TypeRemovalVisitor runs at compile time (NZ11): a typed literal inside a function rebinding `_` is still a
    # Value.As check, which drops over Int64.Type once inlined; code-read
    t = 'let c = Table.Column(#table(type table [a = Int64.Type], {{1}}), "a") in '
    assert evaluate(t + 'Type.ListItem(Value.Type(List.Transform(c, each ((_) => ((y as number) => y)(_))(_)))) '
                        '= Int64.Type') is True


def test_a_refused_member_never_read_stays_unread():
    # a captured let member the fork refuses (Python.Execute) stays the record's field read: a helper that never
    # reads it still inlines, and the query answers (db64e8a's leftovers review)
    m = ('let p = Python.Execute("x"), h = (x) => if false then p else x, '
         'c = Table.Column(#table(type table [a = Int64.Type], {{1}}), "a") in '
         'Type.ListItem(Value.Type(List.Transform(c, h))) = Int64.Type')
    assert evaluate(m) is True
