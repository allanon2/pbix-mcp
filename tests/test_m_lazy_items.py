"""pivot-studio #403: a list literal's items as Desktop delays them.

Compiler.CompileList wraps each item ``CanThrow`` holds (anything but a constant, a function, an identifier, a list, a
record, or ``=``/``<>`` over those) in a closure; ListInstruction's RuntimeListValue runs it when the item is first
read and keeps its value or error (Force), and an item read while it runs is a cyclic reference. So an unread item
that refuses (#399) no longer refuses the list, and an item reading its own query after the query is made reads it.
From Desktop's code (Compiler.cs 562-582, 793-822; ListInstruction.cs), not measured.
"""
import json
import os
import tempfile
import uuid

import pytest

from pbix_mcp.m import CellError, MError, Refusal, evaluate
from pbix_mcp.m import ast
from pbix_mcp.m.check import compile_document

REFUSES = "Text.From(#time(1, 2, 3))"          # a conversion the fork refuses (#399), so a refusal is visible
CYCLIC = "A cyclic reference was encountered during evaluation."


# --- an unread item that refuses --------------------------------------------------------------------------------

def test_the_issues_example_answers_the_item_read():
    assert evaluate(f"List.First({{7, {REFUSES}}})") == 7


def test_reading_the_refusing_item_still_refuses():
    with pytest.raises(Refusal):
        evaluate(f"{{7, {REFUSES}}}{{1}}")


def test_a_try_never_absorbs_the_refusal():
    with pytest.raises(Refusal):
        evaluate(f"try {{7, {REFUSES}}}{{1}} otherwise 0")


def test_each_read_refuses_again():
    # a refusal is no M error, so no M expression catches the first read: read the item twice from here
    items = evaluate(f"{{7, {REFUSES}}}")
    for _ in range(2):
        with pytest.raises(Refusal):
            items[1]


def test_counting_reads_no_item():
    assert evaluate(f"List.Count({{{REFUSES}, {REFUSES}}})") == 2


@pytest.mark.parametrize("m, expected", [
    (f"List.First(List.Skip({{{REFUSES}, 7}}, 1))", 7),
    (f"List.Count(List.Reverse({{{REFUSES}, 1}}))", 2),
    (f"List.First(List.FirstN({{7, {REFUSES}}}, 2))", 7),
    (f"List.Buffer({{{REFUSES}, 7}}){{1}}", 7),
    (f"List.Combine({{{{{REFUSES}}}, {{7}}}}){{1}}", 7),
])
def test_the_slices_move_items_unread(m, expected):
    assert evaluate(m) == expected


def test_a_slice_counts_its_items_unread():
    assert evaluate(f"List.Count(List.Skip({{7, {REFUSES}}}, 0))") == 2


def test_a_slice_of_a_slice_moves_items_unread():
    assert evaluate(f"List.First(List.Skip(List.Skip({{{REFUSES}, 7}}, 0), 1))") == 7


def test_an_errors_detail_holds_values():
    with pytest.raises(MError) as e:
        evaluate('List.FirstN({1 + 1}, "x")')
    assert e.value.detail == [2]


def test_a_results_computed_field_holds_values():
    r = evaluate("let r = [a = {1 + 1}] in if List.Count(r[a]) = 1 then r else null")
    assert r["a"] == [2]


@pytest.mark.parametrize("m, expected", [
    # a reader taking one item reads only it, through a lazy list too (#403's review, finding 2)
    (f"List.First(List.Skip({{0, {{7, {REFUSES}}}}}, 1)){{0}}", 7),
    (f"List.First(List.Reverse({{{{7, {REFUSES}}}}})){{0}}", 7),
    (f"List.First(List.Transform({{1}}, each {{_, {REFUSES}}})){{0}}", 1),
    (f"List.Count(List.Select({{{{7, {REFUSES}}}}}, each true))", 1),
    (f"List.First({{{{7, {REFUSES}}}}}){{0}}", 7),
])
def test_a_nested_lists_items_stay_unread(m, expected):
    assert evaluate(m) == expected


def test_a_function_reading_every_item_refuses_visibly():
    with pytest.raises(Refusal):
        evaluate(f"List.Sum({{1, {REFUSES}}})")


def test_reading_a_result_refuses_at_the_item():
    out = evaluate(f"{{7, {REFUSES}}}")
    assert len(out) == 2 and out[0] == 7
    with pytest.raises(Refusal):
        list(out)


# --- an item's M error ------------------------------------------------------------------------------------------

def test_an_items_error_is_kept_and_raised_when_read():
    assert evaluate('List.Count({1, error "e"})') == 2
    assert evaluate('List.First({1, error "e"})') == 1
    with pytest.raises(MError, match="e"):
        evaluate('List.First({error "e", 1})')
    assert evaluate('try {1, error "e"}{1} otherwise "caught"') == "caught"


def test_a_result_holds_its_failed_item_as_a_cell_error():
    out = evaluate('{1, error "e"}')
    assert out[0] == 1 and isinstance(out[1], CellError) and out[1].error.message == "e"


def test_an_identifier_item_is_made_at_once():
    # CanThrow: an identifier is not delayed; its M error is still that item's, unchanged by #403. UNMEASURED: whether
    # Desktop's member read there fails the whole list instead is open (audit-m-lazy-items LI7, a NUC probe)
    assert evaluate('let x = error "e" in List.Count({1, x})') == 2


# --- an item reading what is being made ----------------------------------------------------------------------------

def test_an_item_read_while_it_runs_is_a_cyclic_reference():
    with pytest.raises(MError) as e:
        evaluate("let l = {1, l{1}} in l{1}")
    assert e.value.message == CYCLIC


@pytest.mark.parametrize("m, expected", [
    # a self-read caught inside the item: the item's own value then replaces the cycle in its slot (Force, LI5)
    ("let l = {1, (try List.Sum(l) otherwise -1)}, a = l{1} in {a, l{1}}", [-1, -1]),
    ("let l = {1, List.Count(List.Select({l}, each true))} in {l{1}, l{1}}", [1, 1]),
    ("let l = {1, Value.Type(l) = type list} in {l{1}, l{1}}", [True, True]),
])
def test_a_caught_self_read_leaves_the_items_value(m, expected):
    assert evaluate(m) == expected


def test_a_caught_self_read_then_a_failure_keeps_the_cycle():
    # Force: the inner read left its ExceptionFunctionValue; the run's own error is raised once, the cycle kept (LI5)
    m = ('let l = {1, error Text.From((try l{1})[Error][Message] = "x")}, a = try l{1}, b = try l{1} '
         "in {a[Error][Message], b[Error][Message]}")
    assert evaluate(m) == ["false", CYCLIC]


def test_an_item_reading_its_own_list_after_it_is_made():
    assert evaluate("let l = {1, List.Count(l)} in l{1}") == 2


def test_a_query_item_reading_its_own_query():
    section = evaluate("section S; Q = {1, List.Count(Q)}; R = Q{1};")
    assert section["R"] == 2


# --- the rule --------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("item, delayed", [
    ("1", False), ('"a"', False), ("null", False), ("x", False), ("(a) => a", False), ("each _", False),
    ("{1, 2}", False), ("[a = 1]", False), ("1 = 1", False), ("x <> y", False),
    ("1 + 1", True), ("-1", True), ("f(1)", True), ("x = f(1)", True), ("1 & 2", True), ("x and y", True),
    ("if x then 1 else 2", True), ("x[a]", True), ("x{0}", True), ('error "e"', True), ("try x", True),
    ("let a = 1 in a", True), ("1 as number", True), ("#date(2020, 1, 1)", True),
    ("S!x", True), ("x ?? 1", True), ("1 meta [a = 1]", True), ("...", True), ("@x", False), ("not x", True),
    ("type number", True), ("x is number", True), ("_", False),
])
def test_can_throw(item, delayed):
    import sys
    tree = compile_document(f"{{{item}}}")
    assert isinstance(tree, ast.ListExpr)
    assert sys.modules["pbix_mcp.m.evaluate"]._can_throw(tree.items[0]) is delayed


@pytest.mark.parametrize("m", [
    '#table({"a"}, {{1 + 1}})',
    '#table({"a"}, List.Transform({1}, each {_ + 1}))',
    '#table({"a"}, List.Skip({{1 + 1}}, 0))',
    '#table({"a"}, List.Select({{1 + 1}}, each true))',
    '#table({"a"}, List.Distinct({{1 + 1}}))',
    '#table({"a"}, List.Union({{{1 + 1}}}))',
    'Table.FromRows(List.Reverse({{1 + 1}}))',
])
def test_a_tables_cells_are_values(m):
    # every table builder reads its rows' items: a list argument's are settled at the call, a lazy list's as it yields
    assert [[type(c) for c in r] for r in evaluate(m).rows] == [[int]]


def test_table_from_list_reads_the_splitters_items():
    t = evaluate("Table.FromList({1, 2}, each {_, _ * 10})")
    assert t.rows == [[1, 10], [2, 20]]


# --- the outside review (Sol, Neon, Opus): every Python read sees values ------------------------------------------

@pytest.mark.parametrize("m, expected", [
    ("let l = {if true then l else null} in Value.Type(l) = type list", True),            # S1, N1: no walk
    ("let l = {1, if true then l else {}} in List.Count(l)", 2),
    (f"Value.Type({{{REFUSES}}}) = type list", True),                                     # S2: nothing read
    (f"Table.FromList({{1}}, each {{_, {REFUSES}}}, {{\"A\"}}, null, ExtraValues.Ignore){{0}}[A]", 1),   # S6
    ("let l = {l{1}, if Value.Type(l) = type list then 42 else 0}, a = l{1} in a", 42),   # N2
    (f"List.Count(List.Select(List.Skip({{{{7, {REFUSES}}}}}, 0), each false)) = 0", True),  # N3 (no List.IsEmpty here)
    (f"List.Count(List.Skip(List.Select({{{{7, {REFUSES}}}}}, each true), 1)) = 0", True),
    (f"List.Sum(List.Transform(List.Transform({{1}}, each {{_, {REFUSES}}}), each List.First(_)))", 1),
    (f"List.Transform(List.Skip({{{REFUSES}, 7}}, 0), each _){{1}}", 7),                  # N7, O2
    (f"List.First({{7, {{1..List.Count({{{REFUSES}}})}}}})", 7),                           # N8: a range list is delayed
    ("let Q = {1, {1..List.Count(Q)}} in Q{1}", [1, 2]),
    (f"let p = List.Split({{{REFUSES}, 7}}, 2){{0}}, a = List.Count(p), b = List.Count(p) in a + b", 4),   # O3
    ('Table.ExpandTableColumn(Table.AddColumn(#table({"a"},{{1}}), "x", each {[f = 1] & [g = 2]}), "x", {"f"})'
     "{0}[f]", 1),                                                                        # O1
])
def test_the_outside_reviews_cases(m, expected):
    assert evaluate(m) == expected


def test_a_self_read_caught_by_another_function_keeps_both_items():
    # N2: a function reading the list while an item runs leaves no cycle behind in its slots
    assert evaluate("let l = {l{1}, if Value.Type(l) = type list then 42 else 0}, a = l{1} in {a, l{0}}") == [42, 42]
    m = ('let l = {1, if Value.Type(l) = type list then error "boom" else 0}, a = try l{1}, b = try l{1} '
         "in {a[Error][Message], b[Error][Message]}")
    assert evaluate(m) == ["boom", "boom"]
    m = "let inner = {outer{1}}, outer = {inner, try List.Sum(outer) otherwise -1}, a = outer{1} in {a, inner{0}}"
    assert evaluate(m) == [-1, -1]


def test_a_caught_self_read_through_a_sum_keeps_the_cycle():
    # S3: the slot keeps the inner read's cycle; a later direct read raises it (LI5)
    m = ('let l = {error Text.From((try l{0})[Error][Message] = "x")}, a = try List.Sum(l), b = try l{0} '
         "in {a[Error][Message], b[Error][Message]}")
    assert evaluate(m) == ["false", CYCLIC]


@pytest.mark.parametrize("read", [
    lambda: evaluate("{List.FirstN({1 + 1}, \"x\")}")[0].error.detail[0],              # S4
    lambda: next(iter(evaluate("List.Transform({1}, each {_ + 1})")))[0],                 # S5
    lambda: evaluate('Table.AddColumn(#table({"a"}, {{1}}), "b", each {1 + 1})').rows[0][1][0],          # N4
    lambda: evaluate("Table.FromList({1}, each {[a = {_ + 1}]})").rows[0][0]["a"][0],
    lambda: evaluate("[a = {1 + 1}]")["a"][0],                                           # N5, O4
    lambda: evaluate("section S; Q = {1, List.Count(Q)};")["Q"][1],
    lambda: evaluate('try error [Reason = "R", Message = "M", Detail = [a = {1 + 1}]] catch (e) => e[Detail][a]')[0],
    lambda: evaluate("List.Skip({{1 + 1}}, 0)").items()[0][0],                           # N6
    lambda: list(evaluate("List.Skip({1 + 1, 2 + 1}, 0)"))[0],
    lambda: list(evaluate("List.Reverse({1 + 2, 1 + 1})"))[1],
    lambda: evaluate("List.Select({{1 + 1}}, each true)").items()[0][0],
    lambda: evaluate('Table.AddColumn(#table({"a"},{{1}}), "x", each {_[a] + 1})').rows[0][1][0],   # O5
    lambda: evaluate("Value.ReplaceType({1 + 1}, type {number})")[0],
    lambda: evaluate("{1 + 1} meta [m = 1]")[0],
    lambda: evaluate("{1 + 1} & {2 + 1}")[1],
])
def test_a_python_read_gets_a_value(read):
    from pbix_mcp.m.values import Delayed
    v = read()
    assert not isinstance(v, Delayed) and v in (2, 3)


def test_every_python_operation_on_a_literal_reads_values():
    from pbix_mcp.m.values import Delayed, LazyItems
    out = evaluate("{1 + 1, 3, 1 + 3}")
    assert type(out) is LazyItems
    assert out[0] == 2 and out[-1] == 4 and list(out) == [2, 3, 4] and list(reversed(out)) == [4, 3, 2]
    assert out[1:] == [3, 4] and type(out[1:]) is LazyItems
    assert 2 in out and out.index(4) == 2 and out.count(2) == 1
    assert out == [2, 3, 4] and not (out != [2, 3, 4]) and [2, 3, 4] == out
    assert (out + [5])[3] == 5 and ([0] + out)[1] == 2 and type([0] + out) is LazyItems
    assert (out * 2)[3] == 2 and out.copy() == [2, 3, 4]
    assert all(not isinstance(x, Delayed) for x in [*out, *(out + out), *out.copy()])


def test_python_operations_read_only_what_they_need():
    # the second outside review (Sol, Neon): pop, sort, ordering, a bounded index, a short-circuit ==, copy, * and +
    import copy
    from pbix_mcp.m.values import Delayed
    assert evaluate("{1 + 1}").pop() == 2
    out = evaluate("{2 + 1, 1 + 1}")
    out.sort()
    assert out == [2, 3] and all(not isinstance(x, Delayed) for x in list.__iter__(out))
    assert evaluate("{1 + 1}") < [3] and evaluate("{1 + 1}") >= [2]
    lazy = evaluate(f"{{7, {REFUSES}}}")
    assert lazy.index(7, 0, 1) == 0 and lazy.index(7) == 0
    assert evaluate(f"{{{REFUSES}, 7}}").index(7, 1) == 1          # the item before start is never read
    assert lazy != [8, 0] and not (lazy == [7]) and not (lazy == [8, 0])
    assert copy.copy(lazy)[0] == 7 and len(copy.copy(lazy)) == 2
    removed = evaluate("{1 + 1, 3}")
    removed.remove(2)
    assert removed == [3]
    with pytest.raises(TypeError):
        evaluate("{1 + 1}") * 1.5
    joined = evaluate("{1 + 1}") + evaluate(f"List.Skip({{{REFUSES}, 7}}, 0)")
    assert len(joined) == 3 and joined[0] == 2 and joined[2] == 7


def test_a_literal_with_nothing_delayed_is_a_plain_list():
    assert type(evaluate('{1, "a", null, {2}, [a = 1]}')) is list


# --- the editor's preview --------------------------------------------------------------------------------------

@pytest.fixture
def model():
    from pbix_mcp import server
    from pbix_mcp.builder import PBIXBuilder
    b = PBIXBuilder("Lazy")
    b.add_table("Other", [{"name": "n", "data_type": "Int64"}], rows=[{"n": 1}])
    path = os.path.join(tempfile.mkdtemp(), "lazy.pbix")
    with open(path, "wb") as f:
        f.write(b.build())
    alias = f"lazy-{uuid.uuid4().hex[:12]}"
    assert json.loads(server.pbix_open(path, alias))["success"]
    yield alias
    server.pbix_close(alias, force=True)


def test_the_preview_of_a_query_whose_item_counts_it(model):
    from pbix_mcp import server
    from pbix_mcp.refresh import preview_step
    assert json.loads(server.pbix_set_partition_m(model, "Other", "{1, List.Count(Other)}"))["success"]
    p = preview_step(model, "let S = Other in S", "S")
    assert (p.kind, p.value) == ("value", [1, 2])
    p = preview_step(model, "{1, List.Count(Other)}", None, query="Other")   # the edited copy, made, then read
    assert (p.kind, p.value) == ("value", [1, 2])


def test_the_preview_of_an_unread_refusing_item(model):
    from pbix_mcp.refresh import preview_step
    p = preview_step(model, f"let l = {{7, {REFUSES}}} in List.First(l)", None)
    assert (p.kind, p.value) == ("value", 7)


def test_a_refreshs_next_table_evaluates_a_list_again(model, monkeypatch):
    # Opus's review: Q's list was shared across a refresh's tables with A's caught cycle kept in its item; Desktop
    # evaluates each partition on its own, so B reads Q{1} afresh (1 row in A). The run-time check, so Ignore privacy
    # levels (fastCombine): with the firewall on, A and B reach the A-Q cycle and fail before they run (#409)
    from pbix_mcp import refresh, server
    monkeypatch.setattr(refresh, "_firewall_on", lambda meta: False)
    from pbix_mcp.builder import PBIXBuilder
    from pbix_mcp.refresh import refresh_tables
    b = PBIXBuilder("O1")
    for n in ("A", "B", "Q"):
        b.add_table(n, [{"name": "c", "data_type": "Int64"}], rows=[{"c": 0}])
    path = os.path.join(tempfile.mkdtemp(), "o1.pbix")
    with open(path, "wb") as f:
        f.write(b.build())
    alias = f"o1-{uuid.uuid4().hex[:12]}"
    assert json.loads(server.pbix_open(path, alias))["success"]
    try:
        for n, m in (("Q", "{1, Table.RowCount(A)}"), ("A", 'let n = try Q{1} otherwise -1 in #table({"c"}, {{n}})'),
                     ("B", '#table({"c"}, {{Q{1}}})')):
            assert json.loads(server.pbix_set_partition_m(alias, n, m))["success"]
        refresh_tables(alias, ["A", "B"])
        rows = {n: server._get_dax_context(alias)["tables"][n]["rows"] for n in ("A", "B")}
        assert rows == {"A": [[-1]], "B": [[1]]}
    finally:
        server.pbix_close(alias, force=True)
