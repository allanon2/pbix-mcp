"""Joins as Power Query evaluates them locally (pivot-studio #105, covid batch, audit J). Every expected value is
worked out by hand from the audit's rules (J1-J24), the row orders by stepping the hash join's prologue (J9) and
the index join's 25-key batches (J12) on paper; none is pasted from the code under test."""
import pytest

from pbix_mcp.m import MError, evaluate
from pbix_mcp.m.values import CellError, Table, force

JOIN_KIND = "The specified join kind isn't valid."
COMPARERS = "Local evaluation of Table.Join or Table.NestedJoin with key equality comparers is not supported."


def err(expr: str) -> MError:
    with pytest.raises(MError) as e:
        evaluate(expr)
    return e.value


def col(t: Table, name: str) -> list:
    i = t.columns.index(name)
    return [force(r[i]) for r in t.rows]


def counts(t: Table, name: str = "n") -> list:
    return [len(n.rows) for n in col(t, name)]


def tab(name: str, keys: list) -> str:
    return "#table({\"%s\"}, {%s})" % (name, ", ".join("{%s}" % ("null" if k is None else f'"{k}"' if isinstance(k, str)
                                                                   else k) for k in keys))


def nj(left: list, right: list, kind: str = "", extra: str = "") -> str:
    k = f", JoinKind.{kind}" if kind else ""
    return f'Table.NestedJoin({tab("k", left)}, {{"k"}}, {tab("r", right)}, {{"r"}}, "n"{k}{extra})'


def expand(inner: str, fields: str = '{"r"}') -> str:
    return f'Table.ExpandTableColumn({inner}, "n", {fields})'


# --- J1-J3 ------------------------------------------------------------------------------------------------------------

class TestArguments:
    def test_arity(self):
        assert "4 arguments were passed to a function which expects between 5 and 7." in err(f'Table.NestedJoin({tab("k", [])}, "k", {tab("r", [])}, "r")').message
        assert "3 arguments were passed to a function which expects between 4 and 7." in err(f'Table.Join({tab("k", [])}, "k", {tab("r", [])})').message

    def test_parameter_types(self):
        assert err(f'Table.NestedJoin(1, "k", {tab("r", [])}, "r", "n")').message == \
            "We cannot convert the value 1 to type Table."
        assert err(f'Table.NestedJoin({tab("k", [])}, "k", {tab("r", [])}, "r", null)').message == \
            "We cannot convert the value null to type Text."
        assert err(f'Table.NestedJoin({tab("k", [])}, "k", {tab("r", [])}, "r", "n", "x")').message == \
            'We cannot convert the value "x" to type Number.'
        assert err(f'Table.NestedJoin({tab("k", [])}, "k", {tab("r", [])}, "r", "n", null, "x")').message == \
            'We cannot convert the value "x" to type List.'

    def test_join_kinds(self):
        assert evaluate("{JoinKind.Inner, JoinKind.LeftOuter, JoinKind.RightOuter, JoinKind.FullOuter, "
                        "JoinKind.LeftAnti, JoinKind.RightAnti, JoinKind.LeftSemi, JoinKind.RightSemi}") == list(range(8))
        assert evaluate("{JoinAlgorithm.Dynamic, JoinAlgorithm.PairwiseHash, JoinAlgorithm.SortMerge, "
                        "JoinAlgorithm.LeftHash, JoinAlgorithm.RightHash, JoinAlgorithm.LeftIndex, "
                        "JoinAlgorithm.RightIndex}") == list(range(7))

    def test_default_is_left_outer(self):
        assert counts(evaluate(nj(["A", "Z"], ["A"]))) == [1, 0]          # LeftOuter: Z's nested table empty
        assert counts(evaluate(nj(["A", "Z"], ["A"], extra=", 1.0"))) == [1, 0]
        assert counts(evaluate(nj(["A", "Z"], ["A"], extra=", null"))) == [1, 0]
        assert counts(evaluate(nj(["A", "Z"], ["A"], extra=", 6"))) == [1]      # LeftSemi as a literal

    @pytest.mark.parametrize("value", ["8", "-1", "0.5"])
    def test_invalid_kind(self, value):
        e = err(f'Table.NestedJoin({tab("k", [])}, "zz", {tab("r", [])}, "r", "n", {value})')   # before the keys
        assert (e.message, e.detail) == (JOIN_KIND, evaluate(value))


# --- J4 ---------------------------------------------------------------------------------------------------------------

class TestInvocationChecks:
    def test_key1(self):
        assert err(f'Table.NestedJoin({tab("k", [])}, {{1}}, {tab("r", [])}, "r", "n")').message == \
            "We cannot convert the value 1 to type Text."
        assert err(f'Table.NestedJoin({tab("k", [])}, "zz", 1, "r", "n")').message == \
            "The column 'zz' of the table wasn't found."
        t = evaluate('Table.NestedJoin(#table({"a"}, {{1}}), {"a", "a"}, #table({"x", "y"}, {{1, 1}}), {"x", "y"}, "n")')
        assert counts(t) == [1]                                             # a repeated key1 name is allowed

    def test_table2(self):
        assert err(f'Table.NestedJoin({tab("k", [])}, "k", 1, {{"r", "s"}}, "n")').message == \
            "We cannot convert the value 1 to type Table."
        assert err(f'Table.NestedJoin({tab("k", [])}, "k", {tab("r", [])}, "zz", "n")').message == \
            "The column 'zz' of the table wasn't found."

    def test_count(self):
        e = err('Table.NestedJoin(#table({"a", "b"}, {}), {"a", "b"}, #table({"r"}, {}), "r", "n")')
        assert e.message == "A join operation requires the same number and type of columns for each key."
        assert e.detail == ["r"]
        e = err('Table.NestedJoin(#table({"a"}, {}), {"a"}, #table({"r"}, {}), {"r", "r"}, "n")')
        assert e.message.startswith("A join operation requires")             # the count before the repeat

    def test_repeated_key2_then_new_name(self):
        e = err('Table.NestedJoin(#table({"a", "b"}, {}), {"a", "b"}, #table({"r"}, {}), {"r", "r"}, "a")')
        assert e.message == "The field 'r' already exists in the record."
        e = err('Table.NestedJoin(#table({"a"}, {}), {"a"}, #table({"a"}, {}), {"a"}, "a", null, {1})')
        assert (e.message, e.detail) == ("The column 'a' already exists in the table.", None)
        assert evaluate('Table.ColumnNames(Table.NestedJoin(#table({"a"}, {}), {"a"}, #table({"r"}, {}), {"r"}, "r"))') \
            == ["a", "r"]

    def test_comparer_items(self):
        assert err(nj([], [], "Inner", ", {1}")).message == "We cannot convert the value 1 to type Function."
        evaluate(nj([], [], "Inner", ", {null, 1}"))                        # items past the key count unread


# --- J5-J7 ------------------------------------------------------------------------------------------------------------

class TestLeftOuter:
    def test_order_and_nested(self):
        t = evaluate(nj(["A", "Z", "B"], ["B", "A", "C", "A"]))
        assert col(t, "k") == ["A", "Z", "B"] and counts(t) == [2, 0, 1]
        assert t.columns == ["k", "n"]
        assert col(t, "n")[1].columns == ["r"]                              # empty, never null

    def test_key_equality(self):
        assert counts(evaluate(nj([None, 1], [None, 1.0, "1"]))) == [1, 1]
        assert counts(evaluate(nj(["a"], ["A"]))) == [0]

    def test_nan_matches_nothing(self):
        from pbix_mcp.m.joins import _nested_join
        nan = float("nan")
        t = _nested_join(Table(["k"], [[nan], [1]]), "k", Table(["r"], [[nan], [1]]), "r", "n")
        assert counts(t) == [0, 1]
        t = _nested_join(Table(["k"], [[nan]]), "k", Table(["r"], [[nan]]), "r", "n", 0)
        assert t.rows == []

    def test_types(self):
        t = evaluate('Table.NestedJoin(#table(type table [k = text], {}), {"k"}, '
                     '#table(type table [r = text, v = number], {}), {"r"}, "n", JoinKind.FullOuter)')
        assert [(x.kind, x.nullable) for x in t.types] == [("text", False), ("table", False)]
        assert [(n, x.kind) for n, x in t.types[1].fields] == [("r", "text"), ("v", "number")]

    def test_table1_key_error_fails_the_read_count_is_known(self):
        m = 'Table.NestedJoin(#table({"k"}, {{error "x"}}), {"k"}, #table({"r"}, {}), {"r"}, "n"%s)'
        assert evaluate(f"Table.RowCount({m % ''})") == 1                          # J5: table1's count
        assert evaluate(f"Table.RowCount({m % ', null, {null}'})") == 1
        assert evaluate(f'try Table.RowCount(Table.Buffer({m % ""})) otherwise "e"') == "e"
        assert evaluate(f'try Table.RowCount({m % ", JoinKind.Inner"}) otherwise "e"') == "e"

    def test_table2_key_error_only_in_the_nested_table(self):
        m = 'Table.NestedJoin(#table({"k"}, {{"A"}}), {"k"}, #table({"r"}, {{error "x"}}), {"r"}, "n")'
        assert evaluate(f"Table.RowCount(Table.Buffer({m}))") == 1
        assert evaluate(f'try Table.RowCount({m}{{0}}[n]) otherwise "e"') == "e"


# --- J8 ---------------------------------------------------------------------------------------------------------------

class TestGroupJoin:
    def test_inner_order_is_the_hash_joins(self):
        assert col(evaluate(nj(["A", "B", "C"], ["C", "B", "A", "D"], "Inner")), "k") == ["A", "C", "B"]
        assert col(evaluate(nj(["X", "B", "A"], ["A", "B"], "Inner")), "k") == ["A", "B"]
        assert len(evaluate(nj([None, 1], [None, 1.0, "1"], "Inner")).rows) == 2

    def test_right_outer_unmatched_one_row(self):
        t = evaluate(nj(["A"], ["B", "A", "C"], "RightOuter"))
        assert col(t, "k") == ["A", None]
        assert [col(n, "r") for n in col(t, "n")] == [["A"], ["B", "C"]]

    def test_right_anti(self):
        assert len(evaluate(nj(["A"], ["B", "C"], "RightAnti")).rows) == 1
        assert len(evaluate(nj(["A"], ["A"], "RightAnti")).rows) == 0
        assert len(evaluate(nj(["A"], [], "RightAnti")).rows) == 0

    def test_full_outer_one_null_row(self):
        t = evaluate(nj(["A", "Z"], ["B", "A"], "FullOuter"))
        assert col(t, "k") == ["A", None, "Z"] and counts(t) == [1, 1, 1]
        assert col(col(t, "n")[2], "r") == [None]

    def test_left_anti_and_semis(self):
        t = evaluate(nj(["Z"], ["A"], "LeftAnti"))
        assert counts(t) == [1] and col(col(t, "n")[0], "r") == [None]
        t = evaluate(nj(["A", "Z"], ["A", "A"], "LeftSemi"))
        assert col(t, "k") == ["A"] and col(col(t, "n")[0], "r") == [None]
        t = evaluate(nj(["A", "Z"], ["A", "B", "A"], "RightSemi"))
        assert col(t, "k") == [None] and col(col(t, "n")[0], "r") == ["A", "A"]

    def test_scalar_cell_errors_fail_the_table(self):
        typed = ('Table.NestedJoin(#table(type table [k = text, v = number], {{"A", error "x"}}), {"k"}, '
                 '#table({"r"}, {{"A"}}), {"r"}, "n", JoinKind.%s)')
        assert evaluate(f'try Table.RowCount({typed % "Inner"}) otherwise "e"') == "e"
        t = evaluate(typed % "LeftOuter")                                   # J7 reads only the key cells
        assert isinstance(t.rows[0][1], CellError)
        right_err = 'Table.NestedJoin(#table({"k"}, {{"A"}}), {"k"}, #table({"r"}, {{error "y"}}), {"r"}, "n", 0)'
        assert evaluate(f'try Table.RowCount({right_err}) otherwise "e"') == "e"


# --- J10, J11 ---------------------------------------------------------------------------------------------------------

class TestComparersAndFunctions:
    @pytest.mark.parametrize("comparers", ["{(x, y) => x = y}", "{}", "{null}"])
    @pytest.mark.parametrize("kind", ["LeftOuter", "Inner"])
    def test_comparers_refused_on_read(self, comparers, kind):
        m = nj(["a"], ["A"], kind, ", " + comparers)
        assert evaluate(f"Table.ColumnNames({m})") == ["k", "n"]
        assert evaluate(f"(try Table.RowCount(Table.Buffer({m})))[Error][Message]") == COMPARERS
        assert evaluate(f"(try Table.RowCount({expand(m)}))[Error][Message]") == COMPARERS

    def test_table2_function(self):
        m = 'Table.NestedJoin(#table({"k"}, {{"A"}}), {"k"}, () => #table({"r"}, {{"A"}}), {"r"}, "n", JoinKind.%s)'
        assert counts(evaluate(m % "Inner")) == [1] and counts(evaluate(m % "LeftOuter")) == [1]
        missing = m.replace('{"r"}, "n"', '{"zz"}, "n"')
        assert evaluate(f"Table.ColumnNames({missing % 'Inner'})") == ["k", "n"]
        assert evaluate(f"(try Table.RowCount({missing % 'Inner'}))[Error][Message]") == \
            "The column 'zz' of the table wasn't found."

    def test_cyclic_in_a_left_outer_read(self):
        # J27: a LeftOuter read's own holder: the function reading that read's nested table is a cycle
        m = ('let r = Table.NestedJoin(#table({"k"}, {{"A"}}), {"k"}, () => Table.Buffer(n0), {"k"}, "n"), '
             'n0 = r{0}[n] in (try Table.RowCount(n0))[Error][Message]')
        assert evaluate(m) == "A cyclic reference was encountered during evaluation."

    def test_group_join_has_no_cycle_guard(self):
        # J28: the query's holder has no guard: a self-reading function recurses (the NUC settles the message)
        m = ('let a = #table({"k"}, {{"A"}}), r = Table.NestedJoin(a, {"k"}, () => Table.Buffer(r), {"k"}, "n", '
             'JoinKind.Inner) in Table.RowCount(r)')
        assert err(m).message == "Evaluation nested too deeply."


# --- J12: Table.Join --------------------------------------------------------------------------------------------------

LEFT30 = tab("k", list(range(1, 31)))
RIGHT30 = tab("r", list(range(30, 0, -1)))


class TestTableJoin:
    @pytest.mark.parametrize("algorithm, order", [
        ("null", ["A", "C", "B"]), ("JoinAlgorithm.Dynamic", ["A", "C", "B"]),
        ("JoinAlgorithm.PairwiseHash", ["A", "C", "B"]), ("JoinAlgorithm.LeftHash", ["C", "B", "A"]),
        ("JoinAlgorithm.RightHash", ["A", "B", "C"]), ("JoinAlgorithm.SortMerge", ["C"]),
        ("JoinAlgorithm.LeftIndex", ["A", "C", "B"]), ("JoinAlgorithm.RightIndex", ["A", "C", "B"]),
    ])
    def test_inner_orders(self, algorithm, order):
        t = evaluate(f'Table.Join({tab("k", ["A", "B", "C"])}, "k", {tab("r", ["C", "B", "A", "D"])}, "r", null, '
                     f'{algorithm})')
        assert col(t, "k") == order and col(t, "r") == order

    def test_index_batches_of_25(self):
        left_index = [1, 25, 2, 24, 3, 23, 4, 22, 5, 21, 6, 20, 7, 19, 8, 18, 9, 17, 10, 16, 11, 15, 12, 14, 13,
                      26, 30, 27, 29, 28]
        dynamic = [1, 30, 2, 29, 3, 28, 4, 27, 5, 26, 6, 25, 7, 24, 8, 23, 9, 22, 10, 21, 11, 20, 12, 19, 13, 18,
                   14, 17, 15, 16]
        assert col(evaluate(f'Table.Join({LEFT30}, "k", {RIGHT30}, "r", JoinKind.Inner, JoinAlgorithm.LeftIndex)'),
                   "k") == left_index
        assert col(evaluate(f'Table.Join({LEFT30}, "k", {RIGHT30}, "r")'), "k") == dynamic

    def test_sort_merge_outer(self):
        t = evaluate(f'Table.Join({tab("k", ["A", "B", "D"])}, "k", {tab("r", ["B", "C", "D"])}, "r", '
                     'JoinKind.FullOuter, JoinAlgorithm.SortMerge)')
        assert col(t, "k") == ["A", "B", None, "D"] and col(t, "r") == [None, "B", "C", "D"]

    def test_outer_orders(self):
        t = evaluate(f'Table.Join({tab("k", ["A", "Z", "B"])}, "k", {tab("r", ["B", "A", "C"])}, "r", JoinKind.LeftOuter)')
        assert col(t, "k") == ["A", "B", "Z"] and col(t, "r") == ["A", "B", None]
        t = evaluate(f'Table.Join({tab("k", ["A", "Z"])}, "k", {tab("r", ["A", "Y", "X"])}, "r", JoinKind.LeftAnti)')
        assert col(t, "k") == ["Z"] and col(t, "r") == [None]
        t = evaluate(f'Table.Join({tab("k", ["A"])}, "k", {tab("r", ["B", "A", "C"])}, "r", JoinKind.RightOuter, '
                     'JoinAlgorithm.LeftHash)')
        assert col(t, "r") == ["B", "A", "C"]

    def test_algorithm_errors(self):
        base = f'Table.Join({tab("k", [])}, "k", {tab("r", [])}, "r", '
        e = err(base + "JoinKind.LeftAnti, JoinAlgorithm.PairwiseHash)")
        assert (e.message, e.detail) == ("The specified join algorithm doesn't support the specified join kind.", 1)
        assert err(base + "JoinKind.RightOuter, JoinAlgorithm.LeftIndex)").detail == 5
        assert err(base + "JoinKind.LeftOuter, JoinAlgorithm.RightIndex)").detail == 6
        evaluate(base + "JoinKind.RightOuter, JoinAlgorithm.RightIndex)")
        evaluate(base + "JoinKind.RightSemi, JoinAlgorithm.Dynamic)")
        e = err(base + "null, 7)")
        assert (e.message, e.detail) == ("The specified join algorithm isn't valid.", 7)
        assert err(base + "9, 7)").message == JOIN_KIND                     # the kind first

    def test_columns(self):
        t = evaluate('Table.Join(#table({"k", "a"}, {{1, "x"}}), "k", #table({"k", "b"}, {{1.0, "y"}}), "k")')
        assert t.columns == ["k", "a", "b"] and type(t.rows[0][0]) is int
        e = err('Table.Join(#table({"k", "v"}, {}), "k", #table({"k", "v"}, {}), "k")')
        assert e.message == 'A join operation cannot result in a table with duplicate column names ("v").'
        assert err('Table.Join(#table({"k"}, {}), "k", #table({"k"}, {}), "k", JoinKind.LeftOuter)').message == \
            'A join operation cannot result in a table with duplicate column names ("k").'
        e = err('Table.Join(#table({"a", "b"}, {}), {"a", "b"}, #table({"r"}, {}), "r")')
        assert e.detail == "r"

    def test_types_and_comparers(self):
        m = ('Table.Join(#table(type table [k = text], {}), "k", #table(type table [r = text], {}), "r", JoinKind.%s)')
        assert [x.nullable for x in evaluate(m % "Inner").types] == [False, False]
        assert [x.nullable for x in evaluate(m % "LeftOuter").types] == [False, True]
        assert [x.nullable for x in evaluate(m % "RightOuter").types] == [True, False]
        c = f'Table.Join({tab("k", ["a"])}, "k", {tab("r", ["a"])}, "r", null, null, {{null}})'
        assert evaluate(f"(try Table.RowCount({c}))[Error][Message]") == COMPARERS


# --- J13-J19: Table.ExpandTableColumn ---------------------------------------------------------------------------------

class TestExpandFlat:
    def test_left_outer_order(self):
        t = evaluate(expand(nj(["A", "Z", "B"], ["B", "A", "C"], "LeftOuter")))
        assert col(t, "k") == ["A", "B", "Z"] and col(t, "r") == ["A", "B", None]

    def test_buffer_between_is_the_generic_path(self):
        t = evaluate(expand(f'Table.Buffer({nj(["A", "Z", "B"], ["B", "A", "C"], "LeftOuter")})'))
        assert col(t, "k") == ["A", "Z", "B"] and col(t, "r") == ["A", None, "B"]

    def test_kinds(self):
        t = evaluate(expand(nj(["A", "Z"], ["B", "A"], "FullOuter")))
        assert col(t, "k") == ["A", None, "Z"] and col(t, "r") == ["A", "B", None]
        t = evaluate(expand(nj(["A", "Z"], ["A"], "LeftAnti")))
        assert t.rows == [["Z", None]]
        assert len(evaluate(expand(nj(["A"], ["A", "A"], "Inner"))).rows) == 2

    def test_missing_field_is_a_null_column(self):
        t = evaluate(expand(nj(["A"], ["A"], "Inner"), '{"r", "zz"}'))
        assert t.columns == ["k", "r", "zz"] and col(t, "zz") == [None] and t.types[2].kind == "null"

    def test_types(self):
        m = ('Table.ExpandTableColumn(%sTable.NestedJoin(#table(type table [k = text], {{"A"}}), {"k"}, '
             '#table(type table [r = text, v = number], {{"A", 1}}), {"r"}, "n", JoinKind.%s)%s, "n", {"v"})')
        assert [(x.kind, x.nullable) for x in evaluate(m % ("", "Inner", "")).types] == \
            [("text", False), ("number", False)]
        assert [x.nullable for x in evaluate(m % ("", "LeftOuter", "")).types] == [False, True]
        assert [x.nullable for x in evaluate(m % ("", "RightOuter", "")).types] == [True, False]
        assert [x.nullable for x in evaluate(m % ("Table.Buffer(", "Inner", ")")).types] == [False, True]

    def test_resorted_by_table1s_sort(self):
        inner = ('Table.NestedJoin(Table.Sort(#table({"k"}, {{"B"}, {"A"}}), {"k"}), {"k"}, '
                 '#table({"r"}, {{"A"}, {"B"}}), {"r"}, "n", JoinKind.LeftOuter)')
        assert col(evaluate(expand(inner)), "k") == ["A", "B"]

    def test_new_names(self):
        t = evaluate(expand(nj(["A"], ["A"], "Inner"), '{"r"}, {"x"}'))
        assert t.columns == ["k", "x"]
        assert err(expand(nj(["A"], ["A"], "Inner"), '{"r", "r"}')).message == \
            "The field 'r' already exists in the record."
        assert err(expand(nj(["A"], ["A"], "Inner"), '{"r"}, {"k"}')).message == \
            "The field 'k' already exists in the record."


class TestExpandGeneric:
    CELLS = '#table({"n"}, {{#table({"x"}, {{1}})}, {null}, {#table({"x"}, {})}, {{[x = 2]}}, {{}}, {{[x = 3], [x = 4]}}})'

    def test_cells(self):
        t = evaluate(f'Table.ExpandTableColumn({self.CELLS}, "n", {{"x"}})')
        assert col(t, "x") == [1, None, None, 2, None, 3, 4]

    def test_count_check(self):
        e = err('Table.ExpandTableColumn(#table({"n"}, {}), "n", {"x"}, {"a", "b"})')
        assert (e.message, e.detail) == ("We expected newColumnNames to have the same number of items as columnNames.",
                                         None)
        assert err('Table.ExpandTableColumn(#table({"n"}, {}), "zz", {"x"}, {"a", "b"})').message == \
            "The column 'zz' of the table wasn't found."
        assert err('Table.ExpandTableColumn(#table({"n", "x"}, {}), "n", {"x"})').message == \
            "The field 'x' already exists in the record."
        assert err('Table.ExpandTableColumn(#table({"n"}, {}), 1, {"x"})').message == \
            "We cannot convert the value 1 to type Text."

    def test_bad_cells_fail_the_read(self):
        m = 'Table.ExpandTableColumn(#table({"n"}, {{"text"}}), "n", {"x"})'
        assert evaluate(f"Table.ColumnNames({m})") == ["x"]
        assert evaluate(f"(try Table.RowCount({m}))[Error][Message]") == 'We cannot convert the value "text" to type Table.'
        m = 'Table.ExpandTableColumn(#table({"n"}, {{error "boom"}}), "n", {"x"})'
        assert evaluate(f"(try Table.RowCount({m}))[Error][Message]") == "boom"

    def test_item_not_a_record(self):
        t = evaluate('Table.ExpandTableColumn(#table({"n"}, {{{1}}}), "n", {"x"})')
        assert isinstance(t.rows[0][0], CellError)
        assert t.rows[0][0].error.message == "We cannot convert the value 1 to type Record."

    def test_nested_read_error(self):
        m = ('Table.ExpandTableColumn(Table.Buffer(Table.NestedJoin(#table({"k"}, {{"A"}}), {"k"}, '
             '#table({"r"}, {{error "x"}}), {"r"}, "n")), "n", {"r"})')
        assert evaluate(f'try Table.RowCount({m}) otherwise "e"') == "e"


# --- J20-J24 ----------------------------------------------------------------------------------------------------------

ERRS = '#table({"a", "b"}, {{1, error "x"}, {error "y", 2}, {{error "z"}, 3}, {[q = error "w"], 4}})'
ROW_ERR = "Table.FromList({1, 2}, each if _ = 1 then {_} else {_, _}, 1)"


class TestRowsWithErrors:
    def test_remove(self):
        assert evaluate(f"Table.RowCount(Table.RemoveRowsWithErrors({ERRS}))") == 2
        assert evaluate(f'Table.RowCount(Table.RemoveRowsWithErrors({ERRS}, {{"a"}}))') == 3
        assert evaluate(f'Table.RowCount(Table.RemoveRowsWithErrors({ERRS}, {{"a", "a"}}))') == 3
        assert evaluate(f"Table.RowCount(Table.RemoveRowsWithErrors({ERRS}, {{}}))") == 4

    def test_row_error_dropped(self):
        assert evaluate(f"Table.RemoveRowsWithErrors({ROW_ERR}, {{}})").rows == [[1]]

    def test_argument_errors(self):
        assert err(f'Table.RemoveRowsWithErrors({ERRS}, "a")').message == 'We cannot convert the value "a" to type List.'
        assert err(f"Table.RemoveRowsWithErrors({ERRS}, {{1}})").message == "We cannot convert the value 1 to type Text."
        assert err(f'Table.RemoveRowsWithErrors({ERRS}, {{"zz"}})').message == "The column 'zz' of the table wasn't found."
        assert err('Table.RemoveRowsWithErrors(1)').message == "We cannot convert the value 1 to type Table."

    def test_input_failure_propagates(self):
        m = 'Table.RemoveRowsWithErrors(Table.ExpandTableColumn(#table({"n"}, {{"t"}}), "n", {"x"}))'
        assert evaluate(f'try Table.RowCount({m}) otherwise "e"') == "e"

    def test_types_kept(self):
        t = evaluate('Table.RemoveRowsWithErrors(#table(type table [a = text], {{"x"}}))')
        assert t.types[0].kind == "text" and t.columns == ["a"]

    def test_select(self):
        assert evaluate(f'Table.RowCount(Table.SelectRowsWithErrors({ERRS}))') == 2
        assert evaluate(f'Table.RowCount(Table.SelectRowsWithErrors({ERRS}, {{"b"}}))') == 1

    def test_select_row_error_selected(self):
        # TableModule ErrorFilteringEnumerator.MoveNext reads the row (Value.AsRecord) inside its try, so a row that is
        # itself an error is selected on a direct read; it stays an error row (reading it fails with its error)
        assert evaluate(f"Table.RowCount(Table.SelectRowsWithErrors({ROW_ERR}))") == 1
        assert evaluate(f"Table.RowCount(Table.Buffer(Table.SelectRowsWithErrors({ROW_ERR})))") == 1
        assert evaluate(f"Table.RowCount(Table.SelectRowsWithErrors({ROW_ERR}, {{}}))") == 1
        assert evaluate(f'(try Table.SelectRowsWithErrors({ROW_ERR}){{0}})[Error][Message]') == \
            "There were more columns in the result than expected."


# --- J9's streamed side, by hand from the prologue ---------------------------------------------------------------------

def test_streamed_left_marks_its_group_seen():
    # prologue: A | C, B | (right ends); left streams C into C's group: no right row is appended again at the end
    t = evaluate(f'Table.Join({tab("k", ["A", "B", "C"])}, "k", {tab("r", ["C"])}, "r", JoinKind.FullOuter)')
    assert col(t, "k") == ["A", "B", "C"] and col(t, "r") == [None, None, "C"]


def test_streamed_right_marks_its_group_seen():
    # prologue: C | A, (left ends) B; right streams C into C's group: C isn't appended as unmatched
    t = evaluate(f'Table.Join({tab("k", ["C"])}, "k", {tab("r", ["A", "B", "C"])}, "r", JoinKind.LeftOuter)')
    assert t.rows == [["C", "C"]]


def test_table_join_default_inner():
    assert evaluate(f'Table.Join({tab("k", ["A", "Z"])}, "k", {tab("r", ["A"])}, "r")').rows == [["A", "A"]]


def test_flat_expand_reads_table2_unordered():
    m = ('Table.ExpandTableColumn(Table.NestedJoin(#table({"k"}, {{"A"}}), {"k"}, '
         'Table.Sort(#table({"r", "v"}, {{"A", 2}, {"A", 1}}), {"v"}), {"r"}, "n", JoinKind.Inner), "n", {"v"})')
    assert col(evaluate(m), "v") == [2, 1]


def test_prologue_with_an_empty_side_stops_reading():
    # table1 empty, Inner: the prologue reads one table2 row and stops; the second (an error) is never read
    assert evaluate('Table.RowCount(Table.Join(#table({"k"}, {}), "k", #table({"r"}, {{"A"}, {error "x"}}), "r"))') == 0


def test_right_outer_unmatched_appended_when_left_streams():
    # prologue: A | Z, B | (right ends); left streams C; Z never met a left row: appended last
    t = evaluate(f'Table.Join({tab("k", ["A", "B", "C"])}, "k", {tab("r", ["Z"])}, "r", JoinKind.RightOuter)')
    assert t.rows == [[None, "Z"]]


def test_flat_expand_resort_moves_unmatched_rows():
    # unordered, the flat join puts unmatched A after B (both sides end together); table1's sort puts it back first
    m = ('Table.ExpandTableColumn(Table.NestedJoin(Table.Sort(#table({"k"}, {{"B"}, {"A"}}), {"k"}), {"k"}, '
         '#table({"r"}, {{"B"}, {"X"}}), {"r"}, "n", JoinKind.LeftOuter), "n", {"r"})')
    assert col(evaluate(m), "k") == ["A", "B"]


# --- J25: a filter straight over a nested join ------------------------------------------------------------------------

T1F = '#table({"k", "f"}, {{"A", 1}, {error "x", 0}})'


def test_filter_below_changes_the_inner_order():
    # table1 filtered to {B, C} first: prologue B | C, C | B, (left ends) A: groups B, C
    m = f'Table.SelectRows({nj(["A", "B", "C"], ["C", "B", "A", "D"], "Inner")}, each [k] <> "A")'
    assert col(evaluate(m), "k") == ["B", "C"]


def test_filter_below_drops_a_key_error_first():
    m = f'Table.SelectRows(Table.NestedJoin({T1F}, {{"k"}}, {tab("r", ["A"])}, {{"r"}}, "n", JoinKind.%s), %s)'
    assert len(evaluate(m % ("Inner", "each [f] = 1")).rows) == 1
    assert evaluate(f'try Table.RowCount({m % ("RightOuter", "each [f] = 1")}) otherwise "e"') == "e"   # not moved
    assert evaluate(f'try Table.RowCount({m % ("Inner", "each Table.RowCount([n]) > 0 and [f] = 1")}) '
                    'otherwise "e"') == "e"                     # the leading conjunct reads n: nothing moves
    # ((R and F) and F) splits breadth-first as F, R, F: F leads, so it moves
    assert len(evaluate(m % ("Inner", "each Table.RowCount([n]) > 0 and [f] = 1 and [f] = 1")).rows) == 1


def test_filter_split_before_and_after():
    t1 = '#table({"k", "f"}, {{"A", 1}, {"Z", 1}, {"B", 0}})'
    m = f'Table.SelectRows(Table.NestedJoin({t1}, {{"k"}}, {tab("r", ["A"])}, {{"r"}}, "n"), ' \
        'each [f] = 1 and Table.RowCount([n]) > 0)'
    assert col(evaluate(m), "k") == ["A"]


def test_filter_below_keeps_the_flat_expansion():
    t1 = '#table({"k", "f"}, {{"A", 1}, {"Z", 1}, {"B", 1}})'
    inner = f'Table.SelectRows(Table.NestedJoin({t1}, {{"k"}}, {tab("r", ["B", "A", "C"])}, {{"r"}}, "n"), each [f] = 1)'
    assert col(evaluate(expand(inner)), "k") == ["A", "B", "Z"]          # still J14's flat order
    after = inner.replace("each [f] = 1", "each [f] = 1 and Table.RowCount([n]) >= 0")
    assert col(evaluate(expand(after)), "k") == ["A", "Z", "B"]          # a filter above: the generic path


# --- J29: a sort straight over a LeftOuter nested join ----------------------------------------------------------------

def test_sort_below_then_flat_expansion():
    t1 = '#table({"k", "v"}, {{"Z", 1}, {"A", 1}})'
    inner = f'Table.NestedJoin({t1}, {{"k"}}, {tab("r", ["A", "Y"])}, {{"r"}}, "n", JoinKind.%s)'
    # moved below: the flat join gives A then Z (Z unmatched, last), re-sorted by v (all equal): A, Z
    assert col(evaluate(expand(f'Table.Sort({inner % "LeftOuter"}, {{"v"}})')), "k") == ["A", "Z"]
    assert col(evaluate(expand(f'Table.Sort({inner % "LeftOuter"}, each [v])')), "k") == ["A", "Z"]
    # a key reading n, or another kind: the sort stays above, and the generic expansion keeps Z, A
    assert col(evaluate(expand(f'Table.Sort({inner % "LeftOuter"}, each Table.RowCount([n]) * 0)')), "k") == ["Z", "A"]
    # FullOuter stays above too: the generic expansion keeps table1's types (the flat join would make k nullable)
    typed = inner.replace(t1, '#table(type table [k = text, v = number], {{"Z", 1}, {"A", 1}})')
    t = evaluate(expand(f'Table.Sort({typed % "FullOuter"}, {{"v"}})'))
    assert col(t, "k") == [None, "A", "Z"] and t.types[0].nullable is False
    assert evaluate(expand(f'Table.Sort({typed % "LeftOuter"}, {{"v"}})')).types[0].nullable is False


# --- J27: a LeftOuter's function table2, invoked per read -------------------------------------------------------------

def test_function_table2_invoked_per_read():
    from pbix_mcp.m.joins import _nested_join
    from pbix_mcp.m.values import Function
    calls = []
    f = Function("f", lambda: (calls.append(1), Table(["r"], [["A"]]))[1], 0, 0)
    t = _nested_join(Table(["k"], [["A"], ["B"]]), "k", f, "r", "n")
    rows = t.rows
    assert calls == []                                         # the rows alone don't invoke it
    assert [len(r[1].rows) for r in rows] == [1, 0] and len(calls) == 1      # one read, one invocation
    assert len(t.rows[0][1].rows) == 1 and len(calls) == 2     # a fresh read invokes it again
    calls.clear()
    t = _nested_join(Table(["k"], [["A"]]), "k", f, "r", "n", 0)
    assert len(t.rows) == 1 and len(t.rows) == 1 and len(calls) == 1         # the group join keeps it


# --- J26: keys ----------------------------------------------------------------------------------------------------

def right_outer_rows(t1: str) -> list:
    t = evaluate(f'Table.NestedJoin({t1}, {{"k"}}, {tab("r", [None, "B"])}, {{"r"}}, "n", JoinKind.RightOuter)')
    return [col(n, "r") for n in col(t, "n")]


def test_a_key_is_the_group_identity():
    # flat rows: (null row, null), (no row, B); with k a key both group under k = null
    assert right_outer_rows('Table.Distinct(#table({"k"}, {{null}, {"A"}}))') == [[None, "B"]]
    assert right_outer_rows('#table({"k"}, {{null}, {"A"}})') == [[None], ["B"]]
    assert right_outer_rows('Table.SelectRows(Table.Sort(Table.Distinct(#table({"k"}, {{null}, {"A"}})), {"k"}), '
                            'each true)') == [[None, "B"]]
    g = 'Table.Group(#table({"k", "v"}, {{null, 1}, {"A", 2}}), {"k"}, {{"c", each Table.RowCount(_)}}%s)'
    assert right_outer_rows(g % "") == [[None, "B"]]
    assert right_outer_rows(g % ", GroupKind.Local") == [[None], ["B"]]


def test_keys_carried():
    from pbix_mcp.m.table_ops import table_keys
    d1 = 'Table.Distinct(#table({"k", "v"}, {}), {"k"})'
    d2 = 'Table.Distinct(#table({"r", "w"}, {}), {"r"})'
    assert table_keys(evaluate(f'Table.NestedJoin({d1}, "k", {d2}, "r", "n", JoinKind.Inner)')) == [([0], True)]
    assert table_keys(evaluate(f'Table.NestedJoin({d1}, "k", {d2}, "r", "n", JoinKind.RightOuter)')) == []
    assert table_keys(evaluate(f'Table.Join({d1}, "k", {d2}, "r")')) == [([2], True), ([0], False)]
    assert table_keys(evaluate(f'Table.Join({d1}, "k", {d2}, "r", JoinKind.LeftOuter)')) == [([2], False), ([0], False)]
    d1b = 'Table.Distinct(#table({"k", "v"}, {}))'
    d2b = 'Table.Distinct(#table({"r", "w"}, {}))'
    assert table_keys(evaluate(f'Table.Join({d1b}, "k", {d2}, "r")')) == [([0, 1], True)]
    assert table_keys(evaluate(f'Table.Join({d1b}, "k", {d2b}, "r")')) == [([0, 1, 2, 3], True)]


# --- J30: SortMerge compares strictly ---------------------------------------------------------------------------------

def test_sort_merge_strict_comparison():
    m = 'Table.Join(#table({"k"}, {%s}), "k", #table({"r"}, {{1}}), "r", JoinKind.Inner, JoinAlgorithm.SortMerge)'
    e = evaluate(f'(try Table.RowCount({m % "{1}, {\"a\"}"}))[Error]')
    assert e["Message"] == "We cannot apply operator < to types Text and Number."
    assert evaluate(f'(try Table.RowCount({m % "{null}, {1}"}))[Error][Message]') == \
        "We cannot apply operator < to types Number and Null."
    assert len(evaluate(m % "{1}, {1}, {2}").rows) == 2


def test_filter_below_needs_field_reads_of_a_translatable_condition():
    m = f'Table.SelectRows(Table.NestedJoin({T1F}, {{"k"}}, {tab("r", ["A"])}, {{"r"}}, "n", JoinKind.Inner), %s)'
    # a bare row use isn't a table1 column read: nothing moves, the key error is read
    assert evaluate(f'try Table.RowCount({m % "each _ <> null and [f] = 1"}) otherwise "e"') == "e"
    # an untranslatable condition (``as``) is one opaque conjunct: nothing moves. Desktop's builder sees Value.As
    # (TypeRemovalVisitor, audit-m-normalize.md NZ11), which the rewrites don't model yet without the row type (#389
    # leftover)
    assert evaluate(f'try Table.RowCount({m % "each ([f] as number) = 1"}) otherwise "e"') == "e"
    # the row as Table.RowCount's argument counts as safe: the conjunct moves, the error row is dropped first
    assert len(evaluate(m % "each (if false then Table.RowCount(_) > 0 else true) and [f] = 1").rows) == 1


# --- J26: each registered step's keys, seen through the group join's null-key merge -----------------------------------

D = 'Table.Distinct(#table({"k", "v"}, {{null, 1}, {"A", 2}}), {"k"})'          # key {k}
DKV = 'Table.Distinct(#table({"k", "v"}, {{null, 1}, {"A", 2}}))'                # key {k, v}
MERGED, SPLIT = [[None, "B"]], [[None], ["B"]]


def merged(t1: str, key: str = "k") -> list:
    t = evaluate(f'Table.NestedJoin({t1}, {{"{key}"}}, {tab("r", [None, "B"])}, {{"r"}}, "n", JoinKind.RightOuter)')
    return [col(n, "r") for n in col(t, "n")]


@pytest.mark.parametrize("step, key, expected", [
    (D, "k", MERGED),
    (f'Table.AddColumn({D}, "x", each 1)', "k", MERGED),
    (f'Table.AddIndexColumn({D}, "i", 0, 1, type any)', "k", MERGED),
    (f'Table.Buffer({D})', "k", MERGED),
    (f'Table.Buffer({D}, [BufferMode = BufferMode.Delayed])', "k", MERGED),
    (f'Table.RemoveColumns({D}, {{"v"}})', "k", MERGED),
    (f'Table.RemoveColumns({DKV}, {{"v"}})', "k", SPLIT),
    (f'Table.SelectColumns({D}, {{"k"}})', "k", MERGED),
    (f'Table.SelectColumns(Table.AddColumn({D}, "x", each 1), {{"x", "k"}})', "k", MERGED),
    (f'Table.SelectColumns({DKV}, {{"k"}})', "k", SPLIT),
    (f'Table.RenameColumns({D}, {{"k", "k2"}})', "k2", MERGED),
    ('Table.PromoteHeaders(Table.Distinct(#table({"a", "b"}, {{"k", "v"}, {null, 1}, {"A", 2}}), {"a"}))', "k", MERGED),
    (f'Table.TransformColumnTypes({D}, {{"v", type any}})', "k", MERGED),
    (f'Table.TransformColumnTypes({D}, {{"k", type any}})', "k", SPLIT),
    ('Table.ExpandRecordColumn(Table.Distinct(#table({"rec", "k"}, {{[a = 1, b = 1], null}, {[a = 2, b = 2], "A"}}), '
     '{"k"}), "rec", {"a", "b"})', "k", MERGED),      # the key moves from 1 to 2 (a wrong 1 would be a, not null)
    ('Table.ExpandRecordColumn(Table.Distinct(#table({"k", "rec"}, {{null, [a = null]}, {"A", [a = 2]}}), {"rec"}), '
     '"rec", {"a"})', "k", SPLIT),                    # the key on rec is dropped (kept on a, null would merge)
    (f'Table.RemoveRowsWithErrors({D})', "k", MERGED),
    ('Table.SelectRowsWithErrors(Table.Distinct(#table({"k", "v"}, {{null, error "x"}, {"A", 2}}), {"k"}))', "k", MERGED),
    (f'Table.Combine({{{D}}})', "k", SPLIT),
    ('Table.ExpandTableColumn(Table.Distinct(#table({"k", "n0"}, {{null, #table({"x"}, {{1}})}}), {"k"}), "n0", {"x"})',
     "k", SPLIT),
])
def test_step_keys(step, key, expected):
    assert merged(step, key) == expected


def test_flat_expansion_keys():
    from pbix_mcp.m.table_ops import table_keys
    nj2 = (f'Table.NestedJoin({D}, {{"k"}}, Table.Distinct(#table({{"r", "w"}}, {{}}), {{"r"}}), {{"r"}}, "n", '
           'JoinKind.Inner)')
    assert table_keys(evaluate(f'Table.ExpandTableColumn({nj2}, "n", {{"w", "r"}})')) == [([3], True), ([0], False)]
    assert table_keys(evaluate(f'Table.ExpandTableColumn({nj2}, "n", {{"w"}})')) == [([0], False)]


# --- J31: Table.AddColumn straight over a nested join -----------------------------------------------------------------

def test_add_column_below_is_a_table1_column():
    t1 = '#table({"k", "v"}, {{"A", error "e"}})'
    m = f'Table.AddColumn(Table.NestedJoin({t1}, {{"k"}}, {tab("r", ["A"])}, {{"r"}}, "n", JoinKind.Inner), "x", ' \
        'each [v] + 1%s)'
    assert evaluate(f'try Table.RowCount({m % ", type number"}) otherwise "e"') == "e"   # a scalar table1 column: read
    t = evaluate(m % "")
    assert t.columns == ["k", "v", "n", "x"] and len(t.rows) == 1
    after = m.replace("each [v] + 1%s", "each Table.RowCount([n])")
    assert evaluate(f"Table.ColumnNames({after})") == ["k", "v", "n", "x"]


def test_add_column_copy_of_the_nested_column_is_a_nested_join():
    inner = nj(["A", "Z", "B"], ["B", "A", "C"], "LeftOuter")
    m = f'Table.ExpandTableColumn(Table.AddColumn({inner}, "m", each [n]), "m", {{"r"}})'
    assert col(evaluate(m), "k") == ["A", "B", "Z"]                     # J14's flat order over the copy
    g = f'Table.ExpandTableColumn(Table.AddColumn({inner}, "m", each [n]?), "m", {{"r"}})'
    assert col(evaluate(g), "k") == ["A", "Z", "B"]                     # not exactly [n]: added above


# --- J33: a LeftOuter nested join as Table.Join's left side ----------------------------------------------------------

def test_join_with_a_nested_join_on_the_left():
    inner = 'Table.NestedJoin(#table({"k"}, {{"A"}}), {"k"}, #table({"r"}, {{"A"}, {null}}), {"r"}, "n", JoinKind.%s)'
    m = f'Table.Join({inner}, "k", #table({{"z"}}, {{{{"B"}}}}), "z", JoinKind.RightOuter)'
    t = evaluate(m % "LeftOuter")
    assert t.columns == ["k", "n", "z"] and col(t, "z") == ["B"]
    assert col(col(t, "n")[0], "r") == [None]                # nested over the joined row: k null matches r null
    t = evaluate(m % "Inner")
    assert col(t, "n") == [None]                             # an Inner nested join stays whole: the cell is null


# --- J34: an expansion through the projection a rewrite leaves over a nested join --------------------------------------

def test_expansion_through_the_add_column_projection():
    inner = nj(["A", "Z", "B"], ["B", "A", "C"], "LeftOuter")
    t = evaluate(f'Table.ExpandTableColumn(Table.AddColumn({inner}, "x", each 1), "n", {{"r", "s"}})')
    assert t.columns == ["k", "r", "s", "x"]
    assert col(t, "k") == ["A", "B", "Z"] and col(t, "r") == ["A", "B", None] and col(t, "x") == [1, 1, 1]
    g = f'Table.ExpandTableColumn(Table.AddColumn({inner}, "x", each Table.RowCount([n])), "n", {{"r"}})'
    assert col(evaluate(g), "k") == ["A", "Z", "B"]                     # added above: no projection, generic


def test_expansion_through_the_join_projection():
    inner = nj(["A", "Z", "B"], ["B", "A", "C"], "LeftOuter")
    t = evaluate(f'Table.ExpandTableColumn(Table.Join({inner}, "k", {tab("z", ["A", "Z", "B"])}, "z"), "n", {{"r"}})')
    assert t.columns == ["k", "r", "z"] and col(t, "k") == ["A", "B", "Z"]


def test_expansion_of_another_column_of_the_projection_is_generic():
    inner = nj(["A", "Z"], ["A"], "LeftOuter")
    t = evaluate(f'Table.ExpandTableColumn(Table.AddColumn({inner}, "x", each #table({{"q"}}, {{{{1}}}})), "x", {{"q"}})')
    assert t.columns == ["k", "n", "q"] and col(t, "k") == ["A", "Z"] and col(t, "q") == [1, 1]


def test_distinct_key_only_for_plain_column_criteria():
    # J26 with comparers (DistinctQuery.TableKeys / TableDistinct.TryGetColumns): a key only when every criterion is
    # a column access with no comparer.
    from pbix_mcp.m.table_ops import table_keys
    src = '#table({"a", "b"}, {{"x", 1}, {"X", 2}})'
    assert table_keys(evaluate(f'Table.Distinct({src}, "a")')) == [([0], True)]
    assert table_keys(evaluate(f'Table.Distinct({src}, {{"b", "a", "b"}})')) == [([1, 0], True)]
    assert table_keys(evaluate(f'Table.Distinct({src}, {{"a", Comparer.OrdinalIgnoreCase}})')) == []
    assert table_keys(evaluate(f'Table.Distinct({src}, {{{{each [b], Comparer.Ordinal}}}})')) == []
    assert table_keys(evaluate(f'Table.Distinct({src}, Comparer.Ordinal)')) == []


# --- J14's unordered read and re-sort through other steps (review F2) --------------------------------------------------
# NestedJoinQuery's flat join reads LeftQuery.Unordered() and RightTable.Query.Unordered(), then re-sorts by
# LeftQuery.SortOrder when known. SortOrder passes through SelectRows (SelectRowsQuery 92), AddColumns
# (AddColumnsQuery 378) and a projection keeping the sort's columns (ProjectColumnsQuery 138-145); Unordered() strips
# the sort below each of them (SelectRowsQuery 224, AddColumnsQuery 581, ProjectColumnsQuery 483, SortQuery 254).
# Orders stepped by hand from J9: table1 unordered {B, A} against {B, X, Y} (LeftOuter) is B, A; re-sorted A, B.

S2 = 'Table.Sort(#table({"k", "x"}, {{"B", 1}, {"A", 2}}), "k")'
R3 = '#table({"r"}, {{"B"}, {"X"}, {"Y"}})'


def flat_k(left: str, right: str = R3, kind: str = "LeftOuter", field: str = "r", column: str = "k") -> list:
    return col(evaluate(f'Table.ExpandTableColumn(Table.NestedJoin({left}, {{"k"}}, {right}, {{"r"}}, "n", '
                        f'JoinKind.{kind}), "n", {{"{field}"}})'), column)


@pytest.mark.parametrize("left", [
    f'Table.RemoveColumns({S2}, {{"x"}})',
    f'Table.SelectColumns({S2}, {{"k"}})',
    f'Table.AddColumn({S2}, "c", each 1)',
    f'Table.AddColumn(Table.SelectRows({S2}, each [x] > 0), "c", each 1)',
    f'Table.SelectRows(Table.AddColumn({S2}, "c", each 1), each [c] = 1)',
])
def test_flat_join_resorts_through_steps(left):
    assert flat_k(left) == ["A", "B"]


def test_flat_join_sort_lost_by_projection():
    # the sort's column dropped: SortOrder unknown (no re-sort), the read still unordered: Inner {B, A} x {A, B} is B, A
    left = 'Table.RemoveColumns(Table.Sort(#table({"x", "k"}, {{2, "B"}, {1, "A"}}), "x"), {"x"})'
    assert flat_k(left, '#table({"r"}, {{"A"}, {"B"}})', "Inner") == ["B", "A"]


def test_flat_join_renamed_sort_column():
    left = f'Table.RenameColumns(Table.RenameColumns({S2}, {{"k", "q"}}), {{"q", "k"}})'
    assert flat_k(left) == ["A", "B"]


def test_flat_join_computed_sort_unordered():
    # a computed sort key is a projection over the sort (hidden columns): unknown order, unordered read
    left = 'Table.Sort(#table({"k"}, {{"B"}, {"A"}}), each [k] & "")'
    assert flat_k(left, '#table({"r"}, {{"A"}, {"B"}})', "Inner") == ["B", "A"]


@pytest.mark.parametrize("step", ['Table.AddColumn(%s, "c", each 1)', 'Table.RemoveColumns(%s, {"w"})',
                                  'Table.SelectRows(%s, each true)'])
def test_flat_join_reads_table2_unordered(step):
    right = step % 'Table.Sort(#table({"r", "v", "w"}, {{"A", 2, 0}, {"A", 1, 0}}), "v")'
    assert flat_k('#table({"k"}, {{"A"}})', right, "Inner", "v", "v") == [2, 1]


# --- J7: a row's key cells are read when that row is read (review F3) --------------------------------------------------
# IndexNestedJoinAlgorithm's enumerator reads a table1 row and its key cells in Current, MoveNext reads nothing: a key
# error fails that row's read only. ErrorFilteringEnumerator takes Current outside its try, so
# Table.RemoveRowsWithErrors and Table.SelectRowsWithErrors let that failure through.

KEY_ERR = 'Table.NestedJoin(#table({"k", "v"}, {{"A", 1}, {error "x", 2}, {"B", 3}}), {"k"}, #table({"r"}, {{"A"}}), {"r"}, "n")'


def test_left_outer_key_error_fails_its_row_only():
    assert evaluate(f"{KEY_ERR}{{0}}[v]") == 1
    assert evaluate(f"{KEY_ERR}{{2}}[v]") == 3
    assert evaluate(f"Table.RowCount({KEY_ERR}{{0}}[n])") == 1
    assert evaluate(f"Table.RowCount({KEY_ERR}{{2}}[n])") == 0
    assert evaluate(f"(try {KEY_ERR}{{1}})[Error][Message]") == "x"
    assert evaluate(f"(try {KEY_ERR}{{1}}[v])[Error][Message]") == "x"


def test_left_outer_key_error_not_caught_by_rows_with_errors():
    for fn in ("Table.RemoveRowsWithErrors", "Table.SelectRowsWithErrors"):
        assert evaluate(f'(try Table.RowCount({fn}({KEY_ERR})))[Error][Message]') == "x"


def test_flat_join_renamed_field_sort_key():
    # a sort by a field read follows its column through a rename (ProjectColumnsQuery adjusts the selector)
    left = 'Table.RenameColumns(Table.Sort(#table({"j", "x"}, {{"B", 1}, {"A", 2}}), each [j]), {"j", "k"})'
    assert flat_k(left) == ["A", "B"]


def test_flat_join_sort_key_moved_by_projection():
    # sorted by "k" (column 1); the projection puts k first and x second: the re-sort is by k, not by column 1
    left = 'Table.SelectColumns(Table.Sort(#table({"x", "k"}, {{1, "B"}, {2, "A"}}), "k"), {"k", "x"})'
    assert flat_k(left) == ["A", "B"]
    assert flat_k(left, column="x") == [2, 1]


def test_flat_join_unordered_rebuilds_renamed_steps():
    # the steps are made again over the unordered input: an added column reading the renamed name still works
    left = ('Table.AddColumn(Table.RenameColumns(Table.Sort(#table({"j"}, {{"B"}, {"A"}}), "j"), {"j", "k"}), '
            '"c", each [k] & "!")')
    assert flat_k(left, column="c") == ["A!", "B!"]


# --- J14 through Table.Distinct, Table.TransformColumnTypes and Table.Buffer -------------------------------------------
# DistinctQuery passes SortOrder (113) and Unordered() (143-145) through. Table.TransformColumnTypes is TableValue's
# ReplaceColumns (TableValue 1064-1145: AddColumns, ReorderColumns, RemoveColumns, RenameColumns; no query of its own):
# unordered through it, a sort kept only on columns it doesn't convert. Table.Buffer's TransformedTableValue over a
# FromRecords table keeps TableValue's SortOrder None and Unordered() = itself: read as buffered, never re-sorted.

def test_flat_join_through_distinct():
    assert flat_k(f'Table.Distinct(Table.AddColumn({S2}, "c", each 1))') == ["A", "B"]


def test_flat_join_through_transform_column_types():
    assert flat_k(f'Table.TransformColumnTypes({S2}, {{"x", type number}})') == ["A", "B"]
    # the sort's own column converted: order unknown, read unordered: Inner {B, A} x {A, B} is B, A
    left = 'Table.TransformColumnTypes(Table.Sort(#table({"x", "k"}, {{2, "B"}, {1, "A"}}), "x"), {"x", type text})'
    assert flat_k(left, '#table({"r"}, {{"A"}, {"B"}})', "Inner") == ["B", "A"]


def test_flat_join_buffer_stops_both():
    # read in its buffered (sorted) order {A, B} against {B, X, Y}: B, then A last; no re-sort
    assert flat_k(f'Table.Buffer({S2})') == ["B", "A"]


@pytest.mark.parametrize("step", ['Table.Distinct(Table.AddColumn(%s, "c", each 1))',
                                  'Table.TransformColumnTypes(%s, {"w", type text})'])
def test_flat_join_reads_table2_unordered_through(step):
    right = step % 'Table.Sort(#table({"r", "v", "w"}, {{"A", 2, 0}, {"A", 1, 0}}), "v")'
    assert flat_k('#table({"k"}, {{"A"}})', right, "Inner", "v", "v") == [2, 1]


def test_load_reads_a_key_error_row_as_cell_errors():
    # TableValueDataReader reads the row (Current) in each cell's GetValue; DataReaderPageReader keeps each failure as
    # a cell error: null with errors as null, else the error
    from pbix_mcp.m.load import load_rows
    t = evaluate(KEY_ERR)
    assert load_rows(t, [("v", "double")], errors_as_null=True) == [[1.0], [None], [3.0]]
    with pytest.raises(MError) as e:
        load_rows(t, [("v", "double")], errors_as_null=False)
    assert e.value.message == "x"


def test_flat_join_steps_made_again_over_the_unordered_read():
    # the unordered read is the same steps without the sort: duplicates still removed, values still converted
    dup = 'Table.Sort(#table({"k"}, {{"B"}, {"A"}, {"B"}}), "k")'
    assert flat_k(f'Table.Distinct(Table.AddColumn({dup}, "c", each 1))') == ["A", "B"]
    assert flat_k(f'Table.TransformColumnTypes({S2}, {{"x", type text}})', column="x") == ["2", "1"]
