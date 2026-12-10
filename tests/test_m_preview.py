"""preview_step: a query's value at one step, as Power Query's editor previews it, without changing the model."""
import json
import os
import tempfile
import uuid

import pytest

from pbix_mcp.m import CellError
from pbix_mcp.refresh import preview_step

QUERY = ('let\n    Source = #table(type table [a = Int64.Type, b = text], {{1, "x"}, {2, "y"}, {3, "z"}}),\n'
         '    Kept = Table.SelectColumns(Source, {"a"}),\n'
         '    Doubled = Table.AddColumn(Kept, "c", each [a] * 2, Int64.Type)\nin\n    Doubled')


@pytest.fixture
def model():
    from pbix_mcp import server
    from pbix_mcp.builder import PBIXBuilder
    b = PBIXBuilder("Preview")
    b.add_table("Sales", [{"name": "a", "data_type": "Int64"}], rows=[{"a": 7}])
    b.add_table("Other", [{"name": "n", "data_type": "Int64"}], rows=[{"n": 1}])
    b.add_measure("Sales", "Total", "SUM('Sales'[a])")
    path = os.path.join(tempfile.mkdtemp(), "preview.pbix")
    with open(path, "wb") as f:
        f.write(b.build())
    alias = f"preview-{uuid.uuid4().hex[:12]}"
    assert json.loads(server.pbix_open(path, alias))["success"]
    assert json.loads(server.pbix_set_partition_m(alias, "Other", '#table({"n"}, {{10}, {20}})'))["success"]
    yield alias
    server.pbix_close(alias, force=True)


def rows(p):
    return [[c for c in r] for r in p.rows]


def test_each_step(model):
    p = preview_step(model, QUERY, "Source")
    assert p.kind == "table" and [n for n, _ in p.columns] == ["a", "b"] and rows(p) == [[1, "x"], [2, "y"], [3, "z"]]
    assert p.columns[0][1].facet == "Int64.Type" and p.columns[1][1].kind == "text"
    p = preview_step(model, QUERY, "Kept")
    assert rows(p) == [[1], [2], [3]]
    p = preview_step(model, QUERY, "Doubled")
    assert [n for n, _ in p.columns] == ["a", "c"] and rows(p) == [[1, 2], [2, 4], [3, 6]]
    assert rows(preview_step(model, QUERY)) == rows(p)           # no step: the whole query


def test_the_models_other_queries_by_name(model):
    p = preview_step(model, "let S = Other, T = 1 + 1 in T", "S")
    assert rows(p) == [[10], [20]]
    v = preview_step(model, "let S = Other, T = 1 + 1 in T", "T")
    assert (v.kind, v.value) == ("value", 2)


def test_the_first_rows_and_whether_there_are_more(model):
    q = 'let S = #table({"n"}, {{1}, {2}, {3}, {4}, {5}}) in S'
    p = preview_step(model, q, "S", limit=3)
    assert (rows(p), p.more) == ([[1], [2], [3]], True)
    assert preview_step(model, q, "S", limit=5).more is False


def test_an_error_step_and_an_error_cell(model):
    p = preview_step(model, 'let S = error "boom" in S', "S")
    assert (p.kind, p.reason, p.message) == ("error", "Expression.Error", "boom")
    p = preview_step(model, 'let S = #table({"a"}, {{1}, {0}}), T = Table.AddColumn(S, "q", each if [a] = 0 then error "bad" else [a]) in T', "T")
    assert p.kind == "table" and p.rows[0] == [1, 1] and isinstance(p.rows[1][1], CellError)
    assert p.rows[1][1].error.message == "bad"


def test_functions_not_implemented_yet_are_named(model):
    p = preview_step(model, 'let S = Other, T = Xml.Tables(S), U = Web.Page(T) in U', "U")
    assert (p.kind, p.names) == ("unsupported", ["Xml.Tables", "Web.Page"])
    assert preview_step(model, 'let S = Other, T = Xml.Tables(S) in T', "S").kind == "table"


def test_no_such_step(model):
    p = preview_step(model, QUERY, "Missing")
    assert (p.kind, p.message) == ("error", "The query has no step named 'Missing'.")
    assert preview_step(model, "1 + 1", "S").kind == "error"           # no let at all


def test_a_file_the_caller_doesnt_map(model):
    p = preview_step(model, 'let S = Csv.Document(File.Contents("C:\\src\\x.csv")) in S', "S")
    assert (p.kind, p.path) == ("unmapped", "C:\\src\\x.csv")


def test_the_model_is_unchanged(model):
    from pbix_mcp import server
    preview_step(model, QUERY, "Doubled")
    out = json.loads(server.pbix_evaluate_dax(model, "Total"))
    assert [(r["name"], r["value"]) for r in out["results"]] == [("Total", 7)]


def test_a_duplicate_name_fails_every_step_before_it_runs(model):
    # #354: the query's partition is compiled first, so even a step that doesn't read the duplicate fails
    for step in ("S", "T", None):                               # one partition: the whole member
        p = preview_step(model, "let S = 1, T = 2, S = 3 in T + 0", step)
        assert (p.kind, p.reason, p.message) == ("error", "Expression.Error", "The name 'S' is defined more than once.")
    # split: T's partition is its own text, and the let's duplicate isn't in it (measured, u354_split_dup_let)
    for step in ("T", None):
        p = preview_step(model, "let S = 1, T = 2, S = 3 in T", step)
        assert (p.kind, p.value) == ("value", 2)



def test_a_duplicate_in_a_query_read_fails_only_where_it_is_read(model):
    from pbix_mcp import server
    m = 'let a = 1, a = 2, b = #table({"n"}, {{5}}) in b'
    assert json.loads(server.pbix_set_partition_m(model, "Other", m))["success"]
    p = preview_step(model, "let S = Other in S", "S")
    assert p.kind == "table" and rows(p) == [[5]]
    p = preview_step(model, "let S = Other in S", None)
    assert p.kind == "table" and rows(p) == [[5]]


def test_a_refreshed_tables_own_duplicate_fails_its_refresh(model):
    from pbix_mcp import server
    from pbix_mcp.refresh import RefreshError, refresh_tables
    m = 'let a = 1, a = 2, b = #table({"n"}, {{5}}) in Table.Buffer(b)'
    assert json.loads(server.pbix_set_partition_m(model, "Other", m))["success"]
    with pytest.raises(RefreshError, match="The name 'a' is defined more than once."):
        refresh_tables(model, ["Other"])
    # split: the body variable's partition holds no duplicate (measured, u354_split_dup_*)
    for m in ('let a = 1, a = 2, b = #table({"n"}, {{5}}) in b', 'let a = [x = 1, x = 2], b = #table({"n"}, {{5}}) in b'):
        assert json.loads(server.pbix_set_partition_m(model, "Other", m))["success"]
        assert refresh_tables(model, ["Other"]).tables == {"Other": 1}


def test_a_refresh_reads_a_query_with_a_duplicate_it_never_reads(model):
    from pbix_mcp import server
    from pbix_mcp.refresh import refresh_tables
    assert json.loads(server.pbix_set_partition_m(model, "Other", 'let a = 1, a = 2, b = #table({"n"}, {{5}}) in b'))["success"]
    assert json.loads(server.pbix_set_partition_m(model, "Sales", 'if Other{0}[n] = 5 then #table({"a"}, {{1}}) else error "not read"'))["success"]
    assert refresh_tables(model, ["Sales"]).tables == {"Sales": 1}


UNKNOWN = "The name 'Foo' wasn't recognized.  Make sure it's spelled correctly."


def test_an_unknown_name_fails_every_step_before_it_runs(model):
    # #369 (measured on Desktop 2.157): the linker's error, even where no step reads it; the model's queries are known
    for step in ("S", "T", None):                               # one partition: the whole member
        p = preview_step(model, "let S = Foo, T = Other in Table.Buffer(T)", step)
        assert (p.kind, p.reason, p.message) == ("error", "Expression.Error", UNKNOWN)
    # split (the body names a step): each step's partition is its own text, so only S's is the linker's error
    assert preview_step(model, "let S = Foo, T = Other in T", "S").message == UNKNOWN
    for step in ("T", None):
        assert preview_step(model, "let S = Foo, T = Other in T", step).kind == "table"
    assert preview_step(model, "let S = Other, T = Xml.Tables in S", "S").kind == "table"   # Desktop's: not unknown


def test_an_unknown_name_in_a_query_read_is_not_the_linkers_error(model):
    # Desktop throws only the evaluated partition's source errors (measured, #369's leftovers 2 and 4): a read query's
    # unread Foo gives its value, a read one the evaluator's error where it is read
    from pbix_mcp import server
    assert json.loads(server.pbix_set_partition_m(model, "Other", 'let a = Foo, b = #table({"n"}, {{5}}) in b'))["success"]
    p = preview_step(model, "let S = Other in S", "S")
    assert p.kind == "table" and rows(p) == [[5]]
    assert json.loads(server.pbix_set_partition_m(model, "Other", "let a = Foo in a"))["success"]
    p = preview_step(model, "let S = Other in S", "S")
    assert (p.kind, p.reason, p.message) == ("error", "Expression.Error", "The name 'Foo' wasn't recognized.")
    # a name Desktop knows and the evaluator lacks is still named, not run
    assert json.loads(server.pbix_set_partition_m(model, "Other", "let a = Xml.Tables in a"))["success"]
    p = preview_step(model, "let S = Other in S", "S")
    assert p.kind == "unsupported" and p.names == ["Xml.Tables"]


def test_a_refreshed_tables_own_unknown_name_fails_its_refresh(model):
    from pbix_mcp import server
    from pbix_mcp.refresh import RefreshError, refresh_tables
    assert json.loads(server.pbix_set_partition_m(model, "Other", 'let a = Foo, b = #table({"n"}, {{5}}) in Table.Buffer(b)'))["success"]
    with pytest.raises(RefreshError) as e:
        refresh_tables(model, ["Other"])
    assert e.value.message.endswith(UNKNOWN)
    # split: the unread step's Foo never reaches the linker (measured, u369_split_unread)
    assert json.loads(server.pbix_set_partition_m(model, "Other", 'let a = Foo, b = #table({"n"}, {{5}}) in b'))["success"]
    assert refresh_tables(model, ["Other"]).tables == {"Other": 1}


def test_an_edited_querys_own_stored_copy_isnt_another_query(model):
    from pbix_mcp import server
    assert json.loads(server.pbix_set_partition_m(model, "Other", 'let a = Foo, b = #table({"n"}, {{5}}) in b'))["success"]
    edited = 'let a = Foo, b = #table({"n"}, {{6}}) in Table.Buffer(b)'
    p = preview_step(model, edited, None, query="Other")         # only this query uses Foo: Desktop's error
    assert (p.kind, p.message) == ("error", UNKNOWN)
    p = preview_step(model, edited, None)                         # Other's stored copy uses it too: the same error
    assert (p.kind, p.message) == ("error", UNKNOWN)                    # (measured, #369's leftover 1)


# #398: a query reading its own name, while it's evaluated, is Desktop's cyclic reference (RecordValue's recursion
# guard, RecordInstruction.Force, the firewall's cyclic partition: one text), not Python's recursion limit
CYCLIC = "A cyclic reference was encountered during evaluation."


def test_a_query_reading_itself_is_a_cyclic_reference(model):
    from pbix_mcp import server
    assert json.loads(server.pbix_set_partition_m(model, "Other", "let a = Other in a"))["success"]
    p = preview_step(model, "let S = Other in S", "S")
    assert (p.kind, p.reason, p.message) == ("error", "Expression.Error", CYCLIC)
    p = preview_step(model, "let a = Other in a", None, query="Other")      # the query's own edited copy
    assert (p.kind, p.reason, p.message) == ("error", "Expression.Error", CYCLIC)


def test_two_queries_reading_each_other_are_a_cyclic_reference(model):
    from pbix_mcp import server
    assert json.loads(server.pbix_set_partition_m(model, "Other", "Sales"))["success"]
    assert json.loads(server.pbix_set_partition_m(model, "Sales", "Other"))["success"]
    p = preview_step(model, "let S = Other in S", "S")
    assert (p.kind, p.reason, p.message) == ("error", "Expression.Error", CYCLIC)


def test_a_refreshed_query_reading_itself_fails_its_refresh_with_the_cyclic_reference(model):
    from pbix_mcp import server
    from pbix_mcp.refresh import RefreshError, refresh_tables
    assert json.loads(server.pbix_set_partition_m(model, "Other", "let a = Other in a"))["success"]
    with pytest.raises(RefreshError) as e:
        refresh_tables(model, ["Other"])
    assert e.value.message.endswith(CYCLIC)


def test_a_function_query_calling_itself_is_no_cycle(model):
    # its value is the function: a call after the query is evaluated reads a value that exists
    from pbix_mcp import server
    assert json.loads(server.pbix_set_partition_m(model, "Sales", "(n) => if n = 0 then 0 else 1 + Sales(n - 1)"))["success"]
    p = preview_step(model, "let S = Sales(3) in S", "S")
    assert (p.kind, p.value) == ("value", 3)
    # a call made while the query itself is still evaluating reads it unfinished: the cyclic reference
    assert json.loads(server.pbix_set_partition_m(model, "Other", "let f = (n) => Table.RowCount(Other) in f(1)"))["success"]
    p = preview_step(model, "let S = Other in S", "S")
    assert (p.kind, p.message) == ("error", CYCLIC)


def test_the_cyclic_reference_has_no_detail(model):
    from pbix_mcp import server
    from pbix_mcp.refresh import _Section
    from pbix_mcp.m import MError
    section = _Section()
    section.running.add("Q")
    with pytest.raises(MError) as e:
        section.member("Q", "Q", lambda: 1)
    assert (e.value.reason, e.value.message, e.value.detail) == ("Expression.Error", CYCLIC, None)


def test_a_failing_query_read_twice_keeps_its_own_error(model):
    # the in-progress mark is cleared when a query fails: a second read is its error again, never a cycle
    from pbix_mcp import server
    assert json.loads(server.pbix_set_partition_m(model, "Other", 'error "x"'))["success"]
    p = preview_step(model, "let a = try Other otherwise 0, b = Other in b", "b")
    assert (p.kind, p.message) == ("error", "x")


def test_a_query_that_failed_on_a_cycle_keeps_that_failure(model, monkeypatch):
    # Desktop keeps a member's failure in its slot (RecordInstruction.Force): Sales failed reading Other while Other
    # was in progress, and a later read of Sales is that failure, not a fresh evaluation. With the firewall on, the
    # static check fails the whole preview first (#409): this is Ignore privacy levels (fastCombine)
    from pbix_mcp import refresh, server
    monkeypatch.setattr(refresh, "_firewall_on", lambda meta: False)
    assert json.loads(server.pbix_set_partition_m(model, "Other", "let r = try Sales otherwise 0 in r + 1"))["success"]
    assert json.loads(server.pbix_set_partition_m(model, "Sales", "Other"))["success"]
    p = preview_step(model, "let a = Other, b = Sales in {a, b}", None)
    assert p.kind == "value" and p.value[0] == 1
    assert isinstance(p.value[1], CellError) and p.value[1].error.message == CYCLIC


def test_a_refreshed_table_failing_on_a_cycle_through_another_query(model):
    from pbix_mcp import server
    from pbix_mcp.refresh import RefreshError, refresh_tables
    assert json.loads(server.pbix_set_partition_m(model, "Other", "Sales"))["success"]
    assert json.loads(server.pbix_set_partition_m(model, "Sales", "Other"))["success"]
    with pytest.raises(RefreshError) as e:
        refresh_tables(model, ["Other"])
    assert e.value.message.endswith(CYCLIC)


def test_a_lazy_self_read_past_evaluation_is_an_error_never_a_crash(model):
    # #398's review: the query's value returns before its cells are read; a cell reading the query's own rows recurses.
    # Desktop's lazy cells answer 1 (RowCount forces none); the fork's eager cells can't, and say so as evaluate does
    from pbix_mcp import server
    m = 'Table.AddColumn(#table({"a"}, {{1}}), "n", each Table.RowCount(Other))'
    assert json.loads(server.pbix_set_partition_m(model, "Other", m))["success"]
    p = preview_step(model, "let S = Other in S", "S")
    assert (p.kind, p.message) == ("error", "Evaluation nested too deeply.")


def test_the_edited_query_is_the_member_in_progress(model):
    # outside review (Sol, Neon, Opus): with `query`, the previewed text IS that member, so reading its name, directly
    # or through another query, is the cyclic reference, never the stored copy's value
    from pbix_mcp import server
    assert json.loads(server.pbix_set_partition_m(model, "Other", '#table({"n"}, {{5}})'))["success"]
    assert json.loads(server.pbix_set_partition_m(model, "Sales", "Other"))["success"]
    for text in ("let a = Other in a", "let a = Sales in a"):
        p = preview_step(model, text, None, query="Other")
        assert (p.kind, p.message) == ("error", CYCLIC), text
        assert preview_step(model, text, None).kind == "table", text      # no query named: the stored copy, as before


def test_a_refreshed_tables_self_read_is_a_cycle_even_after_another_table_read_it(model):
    # Sol: Sales' refresh evaluated Other (catching Other's own cycle); Other's own refresh must not read that copy
    from pbix_mcp import server
    from pbix_mcp.refresh import refresh_tables
    m = ('if (try Table.RowCount(Other) otherwise -1) = -1 then #table({"n"}, {{0}}) '
         'else #table({"n"}, {{1}, {2}})')
    assert json.loads(server.pbix_set_partition_m(model, "Other", m))["success"]
    assert json.loads(server.pbix_set_partition_m(model, "Sales", 'Table.RenameColumns(Other, {{"n", "a"}})'))["success"]
    assert refresh_tables(model, ["Sales", "Other"]).tables == {"Sales": 1, "Other": 1}


def test_each_refreshed_table_is_its_own_evaluation(model, monkeypatch):
    # Sol, Neon: a cycle is path-dependent; a failure met while refreshing one table never answers for another. The
    # run-time check, so Ignore privacy levels (fastCombine): with the firewall on, the static check fails both (#409)
    from pbix_mcp import refresh, server
    monkeypatch.setattr(refresh, "_firewall_on", lambda meta: False)
    from pbix_mcp.refresh import refresh_tables
    assert json.loads(server.pbix_set_partition_m(model, "Sales", 'try Other otherwise #table({"a"}, {{1}})'))["success"]
    assert json.loads(server.pbix_set_partition_m(
        model, "Other", 'if Table.RowCount(Sales) = 1 then #table({"n"}, {{2}}) else #table({"n"}, {})'))["success"]
    assert refresh_tables(model, ["Sales", "Other"]).tables == {"Sales": 1, "Other": 1}
    assert refresh_tables(model, ["Other"]).tables == {"Other": 1}


def test_a_failure_met_in_one_tables_refresh_never_answers_for_another(monkeypatch):
    # Neon: refreshing Other met a cycle in Sales (caught there); Summary, refreshed after, reads Sales afresh. The
    # run-time check, so fastCombine: with the firewall on, the static check fails all three (#409)
    from pbix_mcp import refresh, server
    monkeypatch.setattr(refresh, "_firewall_on", lambda meta: False)
    from pbix_mcp.builder import PBIXBuilder
    from pbix_mcp.refresh import refresh_tables
    b = PBIXBuilder("Three")
    for t, c in (("Sales", "a"), ("Other", "n"), ("Summary", "s")):
        b.add_table(t, [{"name": c, "data_type": "Int64"}], rows=[{c: 1}])
    path = os.path.join(tempfile.mkdtemp(), "three.pbix")
    with open(path, "wb") as f:
        f.write(b.build())
    alias = f"three-{uuid.uuid4().hex[:12]}"
    assert json.loads(server.pbix_open(path, alias))["success"]
    try:
        for t, m in (("Other", 'let r = try Table.RowCount(Sales) otherwise 0 in #table({"n"}, {{r}})'),
                     ("Sales", 'Table.RenameColumns(Other, {{"n", "a"}})'),
                     ("Summary", 'Table.RenameColumns(Sales, {{"a", "s"}})')):
            assert json.loads(server.pbix_set_partition_m(alias, t, m))["success"]
        assert refresh_tables(alias, ["Other", "Sales", "Summary"]).tables == {"Other": 1, "Sales": 1, "Summary": 1}
    finally:
        server.pbix_close(alias, force=True)


# #409 (measured on Desktop 2.157, c409_*): with the firewall on, a partition reaching a cross-query reference cycle
# fails before it runs, through function bodies and unread steps, and no try inside it catches it
def _set(model, **queries):
    from pbix_mcp import server
    for name, m in queries.items():
        assert json.loads(server.pbix_set_partition_m(model, name, m))["success"]


def test_a_cycle_through_function_bodies_fails_before_it_runs(model):
    _set(model, Sales="(n) => if n = 0 then 0 else Other(n - 1)", Other="(n) => Sales(n)")
    p = preview_step(model, "let S = Sales(3) in S", "S")
    assert (p.kind, p.reason, p.message) == ("error", "Expression.Error", CYCLIC)
    p = preview_step(model, "let S = Sales is function in S", "S")    # never called: still a cycle
    assert (p.kind, p.message) == ("error", CYCLIC)


def test_a_cycle_only_in_an_unread_step_or_inside_try(model):
    _set(model, Sales="let unused = Other in 1", Other="let u = Sales in 2")
    assert (preview_step(model, "let S = Sales in S", "S").message) == CYCLIC
    _set(model, Sales="Other", Other="Sales")
    p = preview_step(model, "let S = try Sales otherwise 7 in S", "S")
    assert (p.kind, p.message) == ("error", CYCLIC)


def test_a_cycle_the_partition_never_reaches_is_no_error(model):
    _set(model, Sales="Other", Other="Sales")
    p = preview_step(model, "let S = 1 in S", "S")
    assert (p.kind, p.value) == ("value", 1)


def test_a_split_lets_unread_step_is_its_own_partition(model):
    # MemberLet1: a let whose body names a variable is one partition per variable; a reference reaches the body's
    _set(model, Sales="let unused = Other, r = 1 in r", Other="let u = Sales in 2")
    p = preview_step(model, "let S = Sales in S", "S")
    assert (p.kind, p.value) == ("value", 1)
    _set(model, Sales="let x = Other, r = x in r", Other="Sales")
    p = preview_step(model, "let S = try Sales otherwise 7 in S", "S")
    assert (p.kind, p.message) == ("error", CYCLIC)


def test_a_refreshed_table_reaching_a_cycle_fails_before_it_runs(model):
    from pbix_mcp.refresh import RefreshError, refresh_tables
    _set(model, Sales="let unused = Other in #table({\"a\"}, {{1}})", Other="let u = Sales in 2")
    with pytest.raises(RefreshError) as e:
        refresh_tables(model, ["Sales"])
    assert e.value.message.endswith(CYCLIC)


def test_ignore_privacy_levels_has_no_static_check(model, monkeypatch):
    from pbix_mcp import refresh
    monkeypatch.setattr(refresh, "_firewall_on", lambda meta: False)
    _set(model, Sales="let unused = Other in 1", Other="let u = Sales in 2")
    p = preview_step(model, "let S = Sales in S", "S")
    assert (p.kind, p.value) == ("value", 1)


def test_the_partitions():
    from pbix_mcp.refresh import _partition_graph, _reaches_a_cycle
    g, specific = _partition_graph({"A": ["let x = B, r = x in r"], "B": ["A"], "C": ["let f = (n) => @f(n) in 1"],
                                    "D": ["Section1!A"], "E": ["let in"]})
    assert specific == {"A": ("A", "r"), "B": ("B", None), "C": ("C", None), "D": ("D", None), "E": ("E", None)}
    assert g == {("A", "x"): {("B", None)}, ("A", "r"): {("A", "x")}, ("B", None): {("A", "r")},
                 ("C", None): set(), ("D", None): {("A", "r")}, ("E", None): set()}
    assert _reaches_a_cycle(g, ("D", None)) and not _reaches_a_cycle(g, ("C", None))


def test_a_partition_reached_twice_is_no_cycle():
    # a diamond: C is walked by A, then met again from B finished (FirewallPlanBuilder's walked set), not in progress
    from pbix_mcp.refresh import _partition_graph, _reaches_a_cycle
    g, specific = _partition_graph({"T": ["{A, B}"], "A": ["C"], "B": ["C"], "C": ["1"]})
    assert not _reaches_a_cycle(g, specific["T"])


def test_a_previewed_step_is_its_own_partition(model):
    # the editor previews a split let's step as that step's partition (code-read, MemberLet1): an earlier step that
    # reaches no cycle answers, the body variable's does not
    _set(model, Other="Sales")
    p = preview_step(model, "let s = 1, r = Other in r", "s", query="Sales")
    assert (p.kind, p.value) == ("value", 1)
    p = preview_step(model, "let s = 1, r = Other in r", "r", query="Sales")
    assert (p.kind, p.message) == ("error", CYCLIC)


def test_the_firewall_follows_the_models_fast_combine():
    import sqlite3
    from pbix_mcp.refresh import _Metadata, _firewall_on
    for options, on in ((None, True), ('{"fastCombine": false}', True), ('{"fastCombine": true, "returnErrorValuesAsNull": true}', False)):
        conn = sqlite3.connect(":memory:")
        conn.executescript("create table Model (DataAccessOptions text, Culture text); create table [Table] (ID, Name);"
                           "create table Partition (ID, TableID, Type, QueryDefinition);"
                           "create table [Column] (ID, TableID, ExplicitName, InferredName, SourceColumn, Type, "
                           "ExplicitDataType, InferredDataType, Expression);")
        conn.execute("insert into Model values (?, 'en-US')", (options,))
        meta = _Metadata.__new__(_Metadata)
        meta._read(conn)
        assert _firewall_on(meta) is on


def test_a_split_variable_naming_itself_reaches_the_member():
    # Environment's exclusion (VisitInitializer): a plain own name steps past the binding to the member of that name;
    # @ is the binding itself (#409's review)
    from pbix_mcp.refresh import _partition_graph, _reaches_a_cycle
    g, specific = _partition_graph({"A": ["let B = () => B, r = B in r"], "B": ["A"]})
    assert g[("A", "B")] == {("B", None)} and _reaches_a_cycle(g, specific["A"])
    g, specific = _partition_graph({"A": ["let B = () => @B, r = B in r"], "B": ["A"]})
    assert g[("A", "B")] == set() and not _reaches_a_cycle(g, specific["A"])
    g, _ = _partition_graph({"A": ["let x = (n) => @x(n) + B, r = x in r"], "B": ["1"]})
    assert g[("A", "x")] == {("B", None)}


def test_a_split_querys_partition_is_its_variables_text(model):
    # measured (u369_split_*): with the firewall on, an unknown name in an unread step of a split let is never the
    # linker's error; read, it is the evaluator's where it is read. Without the firewall, the whole member's
    from pbix_mcp import refresh
    from pbix_mcp.refresh import compile_evaluated
    p = preview_step(model, 'let a = Foo, r = #table({"v"}, {{1}}) in r', None, query="Other")
    assert p.kind == "table" and rows(p) == [[1]]
    p = preview_step(model, 'let a = Foo, r = a in r', None, query="Other")
    assert (p.kind, p.message) == ("error", "The name 'Foo' wasn't recognized.")
    p = preview_step(model, 'let a = Foo, r = 1 in r', "a", query="Other")      # the step's own text: its error
    assert (p.kind, p.message) == ("error", UNKNOWN)
    with pytest.raises(Exception) as e:
        compile_evaluated('let a = Foo, r = 1 in r', lambda n: False, firewall=False)
    assert UNKNOWN in str(e.value)
    with pytest.raises(Exception):
        compile_evaluated('let a = 1, r = Foo in r', lambda n: False, firewall=True)
    compile_evaluated('let a = 1, r = a + @r in r', lambda n: False, firewall=True)     # siblings and @self known
    # the partition's own name without @ is the member's, and Section1! names members only (measured on Desktop 2.157,
    # u369_split_own_bare and u369_split_section_sibling: each the linker's error, unread under `if false` too)
    for m, message in (('let r = if false then r else 1 in r', UNKNOWN.replace("Foo", "r")),
                       ('let x = 1, r = if false then Section1!x else 1 in r',
                        "The name 'x' in section 'Section1' wasn't recognized.  Make sure it's spelled correctly.")):
        with pytest.raises(Exception) as e:
            compile_evaluated(m, lambda n: False, firewall=True)
        assert message in str(e.value)
        p = preview_step(model, m, None, query="Other")
        assert (p.kind, p.message) == ("error", message)
    compile_evaluated('let x = 1, r = if false then Section1!x else 1 in r', lambda n: n == "x", firewall=True)  # a member x
    compile_evaluated('let r = if false then r else 1 in r', lambda n: n == "r", firewall=True)    # a member r


def test_a_previewed_step_reading_its_own_query_at_run_time_is_the_cyclic_reference(model):
    # #412 (code, unmeasured): Desktop previews step S of Q as Q itself: MemberLetPartitionedDocument.ReferencePartition
    # rewrites Q's `in` to S and evaluates `Section1!Q`, so a read of Q while S runs meets Q in progress (RecordValue's
    # recursion guard), never Q's whole value. Here the read is a function query called by a non-final step.
    from pbix_mcp import server
    assert json.loads(server.pbix_set_partition_m(model, "Sales", "() => Table.RowCount(Other)"))["success"]
    p = preview_step(model, "let a = 1, b = Sales(), c = a in c", "b", query="Other")
    assert (p.kind, p.reason, p.message) == ("error", "Expression.Error", CYCLIC)
    # no query named: the text stands for no member, so Sales reads Other's stored copy
    assert (lambda p: (p.kind, p.value))(preview_step(model, "let a = 1, b = Sales(), c = a in c", "b")) == ("value", 2)


def test_shared_is_not_a_way_around_the_cycle(model):
    # #412, #378: #shared is Desktop's route to Q at run time: its member Q is Q in progress, so the read is the cycle,
    # never a stored copy
    p = preview_step(model, "let a = 1, b = #shared[Other], c = a in c", "b", query="Other")
    assert (p.kind, p.reason, p.message) == ("error", "Expression.Error", CYCLIC)
