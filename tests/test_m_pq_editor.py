"""Table.SelectRows, Table.Group, Table.FromColumns (pbix_mcp.m.table_ops) and List.Sum, List.Numbers,
Text.ToBinary (pbix_mcp.m.lists): Power Query's rules as its engine states them. Each expected value is written out
by hand from those rules (or computed from the rule's own formula), never by the code under test."""
import datetime as dt
import math

import pytest

from pbix_mcp.m import MError, Refusal, evaluate
from pbix_mcp.m.evaluate import force_table
from pbix_mcp.m.values import CellError, LazyTable, Table
from tests.tick_values import ticked  # #407: expected values as M's tick types

T = '#table({"k", "v"}, {{"b", 1}, {"a", 2}, {"b", 3}, {"c", null}})'
# 17 rows, k = i mod 2: the introsort's order for them (pinned in test_m_table_ops, EXPECTED_17).
EXPECTED_17 = [0, 14, 12, 10, 6, 8, 4, 2, 16, 7, 15, 9, 3, 11, 13, 1, 5]
T17 = "#table({\"k\", \"v\"}, {" + ", ".join("{%d, %d}" % (i % 2, i) for i in range(17)) + "})"


def rows(expr: str) -> list[list]:
    t = evaluate(expr)
    assert isinstance(t, Table)
    return force_table(t, errors_as_null=False)


def err(expr: str) -> MError:
    with pytest.raises(MError) as e:
        t = evaluate(expr)
        if isinstance(t, Table):
            force_table(t, errors_as_null=False)
    return e.value


def cells(expr: str) -> list[list]:
    """The rows as they are, failed cells as CellError."""
    t = evaluate(expr)
    assert isinstance(t, Table)
    return t.rows


def call_err(expr: str) -> MError:
    """The error raised by the call itself, before the table is read."""
    with pytest.raises(MError) as e:
        evaluate(expr)
    return e.value


def call_refusal(expr: str) -> Refusal:
    """The error raised by the call itself, before the table is read."""
    with pytest.raises(Refusal) as e:
        evaluate(expr)
    return e.value


def cast(shown: str, to: str) -> str:
    return f"We cannot convert the value {shown} to type {to}."


# --- Table.SelectRows --------------------------------------------------------------------------------------------------

class TestSelectRows:
    def test_r1_arguments(self):
        assert call_err(f"Table.SelectRows({T}, 1)").message == cast("1", "Function")
        assert call_err('Table.SelectRows(1, each true)').message == cast("1", "Table")

    def test_r2_lazy(self):
        t = evaluate(f'Table.SelectRows({T}, each error "boom")')
        assert isinstance(t, LazyTable)            # nothing ran yet
        assert err(f'Table.SelectRows({T}, each error "boom")').message == "boom"

    def test_r3_true_keeps_null_drops(self):
        assert rows(f'Table.SelectRows({T}, each [v] > 1)') == [["a", 2], ["b", 3]]     # null > 1 is null: dropped
        assert rows(f'Table.SelectRows({T}, each null)') == []

    def test_r3_another_value_fails_the_table(self):
        assert err(f"Table.SelectRows({T}, each 5)").message == cast("5", "Logical")

    def test_r4_a_failed_cell_read_fails_the_table_unread_stays(self):
        t = '#table({"a", "b"}, {{1, 2}, {2, 3}})'
        bad = f'Table.AddColumn({t}, "e", each if [a] = 2 then error "bad" else 0)'
        assert err(f"Table.SelectRows({bad}, each [e] = 0)").message == "bad"
        kept = cells(f"Table.SelectRows({bad}, each [b] > 0)")
        assert kept[0] == [1, 2, 0] and isinstance(kept[1][2], CellError) and kept[1][2].error.message == "bad"

    def test_r6_a_filter_runs_below_a_sort(self):
        # Filtered first, 16 rows: the introsort's insertion sort, stable. Sorted first it would be EXPECTED_17's order.
        got = [r[1] for r in rows(f'Table.SelectRows(Table.Sort({T17}, "k"), each [v] <> 16)')]
        assert got == sorted(range(16), key=lambda i: i % 2)          # evens then odds, each in input order
        assert got != [i for i in EXPECTED_17 if i != 16]

    def test_r6_not_below_a_buffer(self):
        got = [r[1] for r in rows(f'Table.SelectRows(Table.Buffer(Table.Sort({T17}, "k")), each [v] <> 16)')]
        assert got == [i for i in EXPECTED_17 if i != 16]

    def test_r7_columns_and_types_kept(self):
        t = evaluate('Table.SelectRows(#table(type table [k = text, v = number], {{"a", 1}}), each true)')
        assert t.columns == ["k", "v"] and [x.kind for x in t.types] == ["text", "number"]


# --- Table.Group -------------------------------------------------------------------------------------------------------

class TestGroupArguments:
    def test_g1_conversions(self):
        assert call_err(f'Table.Group({T}, "k", "x")').message == cast('"x"', "List")
        assert call_err(f'Table.Group({T}, "k", 5)').message == cast("5", "List")
        assert call_err(f'Table.Group({T}, "k", {{}}, "a")').message == cast('"a"', "Number")
        assert call_err(f'Table.Group({T}, "k", {{}}, null, 1)').message == cast("1", "Function")
        assert call_err('Table.Group(1, "k", {})').message == cast("1", "Table")

    def test_g2_key_columns(self):
        assert call_err(f'Table.Group({T}, "zz", {{1}})').message == "The column 'zz' of the table wasn't found."
        assert call_err(f'Table.Group({T}, 1, {{}})').message == cast("1", "Text")
        assert call_err(f'Table.Group({T}, {{"k", 2}}, {{}})').message == cast("2", "Text")

    def test_g3_forms(self):
        one = evaluate(f'Table.Group({T}, "k", {{"n", each 1}})')
        assert one.columns == ["k", "n"]
        assert evaluate(f'Table.Group({T}, "k", {{{{"n", each 1}}, {{"m", each 2}}}})').columns == ["k", "n", "m"]
        assert rows(f'Table.Group({T}, "k", {{}})') == [["b"], ["a"], ["c"]]

    def test_g3_bad_items(self):
        insufficient = "There weren't enough elements in the enumeration to complete the operation."
        assert call_err(f'Table.Group({T}, "k", {{{{"n"}}}})').message == insufficient
        assert call_err(f'Table.Group({T}, "k", {{{{}}}})').message == insufficient
        assert call_err(f'Table.Group({T}, "k", {{{{1, each 1}}}})').message == cast("1", "Text")
        assert call_err(f'Table.Group({T}, "k", {{{{"n", 1}}}})').message == cast("1", "Function")
        assert call_err(f'Table.Group({T}, "k", {{1}})').message == cast("1", "List")

    def test_g3_type_only_from_three_items(self):
        assert evaluate(f'Table.Group({T}, "k", {{"n", each 1, type text}})').types[1].kind == "text"
        assert evaluate(f'Table.Group({T}, "k", {{"n", each 1, type text, 9}})').types[1].kind == "any"

    def test_g4_names(self):
        assert evaluate(f'Table.Group({T}, {{"v", "k"}}, {{}})').columns == ["v", "k"]
        dup = "The field 'k' already exists in the record."
        assert call_err(f'Table.Group({T}, {{"k", "k"}}, {{}})').message == dup
        assert call_err(f'Table.Group({T}, "k", {{"k", each 1}})').message == dup

    def test_g5_group_kind(self):
        assert call_err(f'Table.Group({T}, "k", {{}}, 2)').message == (
            "The value for a 'GroupKind.Type' enumeration was not one of the allowed values: "
            "'GroupKind.Local, GroupKind.Global'.")
        assert evaluate("GroupKind.Local") == 0 and evaluate("GroupKind.Global") == 1

    def test_g6_types(self):
        t = evaluate('Table.Group(#table(type table [k = text, v = number], {{"a", 1}}), "k", '
                     '{{"n", each List.Sum([v]), type text}, {"m", each 1}})')
        assert [x.kind for x in t.types] == ["text", "text", "any"]


class TestGroupRows:
    def test_g7_global_first_seen_order(self):
        assert rows(f'Table.Group({T}, "k", {{"n", each List.Sum([v])}})') == [["b", 4], ["a", 2], ["c", None]]

    def test_g7_equality(self):
        t = '#table({"k"}, {{1}, {1.0}, {"a"}, {"A"}, {null}, {null}, {#nan}, {#nan}})'
        got = rows(f'Table.Group({t}, "k", {{"c", each Table.RowCount(_)}})')
        assert [r[1] for r in got] == [2, 1, 1, 2, 1, 1]
        assert [r[0] for r in got[:3]] == [1, "a", "A"] and got[3][0] is None
        assert math.isnan(got[4][0]) and math.isnan(got[5][0])         # NaN equals nothing: a group each

    def test_g8_key_cells_from_the_first_row(self):
        t = ('#table({"k"}, {{#datetimezone(2020, 1, 1, 10, 0, 0, 10, 0)}, '
             '{#datetimezone(2020, 1, 1, 0, 0, 0, 0, 0)}})')
        got = rows(f'Table.Group({t}, {{"k"}}, {{"c", each Table.RowCount(_)}})')
        assert len(got) == 1 and got[0][1] == 2 and got[0][0].utcoffset() == dt.timedelta(hours=10)

    def test_g9_local_runs(self):
        t = '#table({"k"}, {{"a"}, {"a"}, {"b"}, {"a"}})'
        assert rows(f'Table.Group({t}, "k", {{"c", each Table.RowCount(_)}}, GroupKind.Local)') == \
            [["a", 2], ["b", 1], ["a", 1]]
        assert rows(f'Table.Group({t}, "k", {{"c", each Table.RowCount(_)}}, GroupKind.Global)') == \
            [["a", 3], ["b", 1]]

    def test_g10_global_reads_every_key(self):
        t = '#table({"a"}, {{1}})'
        bad = f'Table.AddColumn({t}, "e", each error "bad")'
        assert err(f'Table.Group({bad}, {{"e"}}, {{}})').message == "bad"

    def test_g10_every_groups_key_cells_are_read(self):
        # Measured: Desktop 2.157's refresh on the NUC (pivot-studio m_probes.py pq_*, 2026-11-29).
        # pq_group_local_one_error_key, pq_group_local_short_circuit: the step fails, a lone row or not.
        bad = 'Table.AddColumn(#table({"a"}, {{1}}), "e", each error "bad")'
        with pytest.raises(MError, match="bad"):
            evaluate(f'Table.Group({bad}, {{"e"}}, {{}}, GroupKind.Local)').rows
        two = 'Table.AddColumn(#table({"a", "b"}, {{1, 1}, {2, 1}}), "e", each error "bad")'
        with pytest.raises(MError, match="bad"):
            evaluate(f'Table.Group({two}, {{"a", "e"}}, {{}}, GroupKind.Local)').rows
        assert evaluate(f'Table.ColumnNames(Table.Group({two}, {{"a", "e"}}, {{}}, GroupKind.Local))') == ["a", "e"]
        with pytest.raises(MError, match="bad"):                                       # a single key is read
            evaluate(f'Table.Group({bad}, "e", {{}}, GroupKind.Local)').rows

    def test_g6_given_type_read_lazily(self):
        # Measured: Desktop 2.157's refresh on the NUC (pivot-studio m_probes.py pq_*, 2026-11-29).
        assert evaluate(f'Table.RowCount(Table.Group({T}, "k", {{{{"n", each 1, 5}}}}))') == 3   # pq_group_args
        t = evaluate(f'Table.Group({T}, "k", {{{{"n", each 1, 5}}}})')
        assert t.columns == ["k", "n"]
        with pytest.raises(MError, match="We cannot convert the value 5 to type Type."):
            t.types
        with pytest.raises(MError, match="We cannot convert the value null to type Type."):
            evaluate(f'Table.Group({T}, "k", {{"n", each 1, null}})').types

    def test_g6_the_functions_return_type(self):
        assert evaluate(f'Table.Group({T}, "k", {{"n", (t) as number => 1}})').types[1].kind == "number"
        assert evaluate(f'Table.Group({T}, "k", {{"n", Table.RowCount, type number}})').types[1].kind == "number"
        # refused where the type is read: the rows and the earlier checks come first
        assert evaluate(f'Table.RowCount(Table.Group({T}, "k", {{"n", Table.RowCount}}))') == 3
        with pytest.raises(Refusal, match="isn't supported"):
            evaluate(f'Table.Group({T}, "k", {{"n", Table.RowCount}})').types
        assert "GroupKind.Type" in call_err(f'Table.Group({T}, "k", {{"n", Table.RowCount}}, 7)').message

    def test_g11_the_group_table_and_errors_per_cell(self):
        got = cells(f'Table.Group({T}, "k", {{{{"cols", each Table.ColumnNames(_)}}, '
                   f'{{"e", each if [v]{{0}} = 2 then error "two" else 0}}}})')
        assert got[0][:3] == ["b", ["k", "v"], 0]
        assert isinstance(got[1][2], CellError) and got[1][2].error.message == "two"
        t = 'Table.AddColumn(#table({"k"}, {{"a"}, {"b"}}), "v", each if [k] = "a" then error "bad" else 1)'
        got = cells(f'Table.Group({t}, "k", {{"s", each List.Sum([v])}})')
        assert isinstance(got[0][1], CellError) and got[1] == ["b", 1]

    def test_g12_a_custom_comparer_sorts_then_groups_runs(self):
        cmp = "(x, y) => if x < y then -1 else if x > y then 1 else 0"
        assert rows(f'Table.Group({T}, "k", {{"n", each List.Sum([v])}}, GroupKind.Global, {cmp})') == \
            [["a", 2], ["b", 4], ["c", None]]
        local = rows(f'Table.Group({T}, "k", {{"n", each List.Sum([v])}}, GroupKind.Local, {cmp})')
        assert [r[0] for r in local] == ["b", "a", "b", "c"]          # Local: no sort

    def test_g12_a_list_key_comparer_sorts_whole_rows_compares_key_records(self):
        cmp = "(x, y) => if x[v] < y[v] then -1 else if x[v] > y[v] then 1 else 0"
        t = '#table({"k", "v"}, {{"a", 2}, {"b", 1}})'
        e = err(f'Table.Group({t}, {{"k"}}, {{}}, GroupKind.Global, {cmp})')
        assert e.message == "The field 'v' of the record wasn't found."   # the sort passed (rows), equality did not

    def test_g12_comparer_answer_is_int32(self):
        e = err(f'Table.Group({T}, "k", {{}}, GroupKind.Local, (x, y) => 0.5)')
        assert e.message == "The number is out of range of a 32 bit integer value."

    def test_g13_a_global_group_drops_the_sort_below_it(self):
        t = '#table({"k", "v"}, {{2, 1}, {1, 2}, {2, 3}})'
        assert rows(f'Table.Group(Table.Sort({t}, {{"k"}}), {{"k"}}, {{"n", each List.Sum([v])}})') == [[2, 4], [1, 2]]
        assert rows(f'Table.Group(Table.Buffer(Table.Sort({t}, {{"k"}})), {{"k"}}, {{"n", each List.Sum([v])}})') == \
            [[1, 2], [2, 4]]
        assert rows(f'Table.Group(Table.Sort({t}, {{"k"}}), {{"k"}}, {{"n", each List.Sum([v])}}, GroupKind.Local)') \
            == [[1, 2], [2, 4]]

    def test_lazy(self):
        assert isinstance(evaluate(f'Table.Group({T}, "k", {{"n", each error "x"}})'), LazyTable)


# --- Table.FromColumns -------------------------------------------------------------------------------------------------

COLUMNS_ERROR = ("The columns parameter must be null, specify the number of columns, specify a list of column names, "
                 "or specify a table type.")


class TestFromColumns:
    def test_f1_arguments(self):
        assert call_err("Table.FromColumns(1)").message == cast("1", "List")
        assert call_err('Table.FromColumns({error "outer"})').message == "outer"
        assert call_err('Table.FromColumns({error "outer"}, type table [a = number])').message == "outer"

    def test_f2_columns(self):
        assert evaluate("Table.FromColumns({{1}, {2}})").columns == ["Column1", "Column2"]
        assert evaluate("Table.FromColumns({{1}, {2}}, 2)").columns == ["Column1", "Column2"]
        assert evaluate('Table.FromColumns({{1}, {2}}, {"a", "b"})').columns == ["a", "b"]
        assert call_err('Table.FromColumns({{1}, {2}}, {"a", "a"})').message == \
            "The field 'a' already exists in the record."
        for bad in ('{"a", 1}', "[a = 1]", "type number", "-1"):
            assert call_err(f"Table.FromColumns({{{{1}}}}, {bad})").message == COLUMNS_ERROR, bad
        assert call_err("Table.FromColumns({{1}}, 1.5)").message == \
            "The number is out of range of a 32 bit integer value."

    def test_f3_count_mismatch(self):
        assert call_err("Table.FromColumns({{1}}, 2)").message == \
            "The count of 'columns' (1) doesn't match that of 'columnNames' (2)."

    def test_f4_a_non_list_column(self):
        assert call_err("Table.FromColumns({1})").message == cast("1", "List")
        assert isinstance(evaluate("Table.FromColumns({1}, type table [a = number])"), LazyTable)  # with a type: when read
        assert err("Table.FromColumns({1}, type table [a = number])").message == cast("1", "List")

    def test_f4_types(self):
        assert [x.kind for x in evaluate("Table.FromColumns({{1}, {2}})").types] == ["any", "any"]
        t = evaluate('Table.FromColumns({{"x"}}, type table [a = number])')
        assert t.types[0].kind == "number" and force_table(t, errors_as_null=False) == [["x"]]   # ascribed

    def test_f5_ragged(self):
        assert rows('Table.FromColumns({{1, 2, 3}, {"a"}})') == [[1, "a"], [2, None], [3, None]]
        assert rows('Table.FromColumns({{}, {"a"}})') == [[None, "a"]]
        t = evaluate("Table.FromColumns({})")
        assert t.columns == [] and t.rows == []

    def test_f6_a_failed_item_is_a_failed_cell(self):
        got = cells('Table.FromColumns({{1, error "e"}, {"a", "b"}})')
        assert got[0] == [1, "a"] and isinstance(got[1][0], CellError) and got[1][1] == "b"

    def test_the_samples_long_query(self):
        t = evaluate("let Source = Table.FromColumns({List.Numbers(1, 250)}, type table [Counter = Int64.Type]) "
                     "in Source")
        assert t.columns == ["Counter"] and t.types[0].facet == "Int64.Type"
        assert force_table(t, errors_as_null=False) == [[i] for i in range(1, 251)]


# --- List.Sum ----------------------------------------------------------------------------------------------------------

class TestListSum:
    def test_a1_a2_arguments(self):
        assert call_err('List.Sum(1)').message == cast("1", "List")
        assert call_err('List.Sum({1}, "x")').message == cast('"x"', "Number")
        assert call_err("List.Sum({1}, 2)").message == ("The value for a 'Precision.Type' enumeration was not one of "
                                                        "the allowed values: 'Precision.Double, Precision.Decimal'.")
        assert evaluate("List.Sum({1, 2}, Precision.Double)") == 3
        assert "Precision.Type" in call_err("List.Sum({}, 2)").message           # checked before reading

    def test_a3_nulls(self):
        assert evaluate("List.Sum({})") is None
        assert evaluate("List.Sum({null, null})") is None
        assert evaluate("List.Sum({null, 1, null, 2})") == 3
        assert type(evaluate("List.Sum({1, 2})")) is int                # a whole double within 2^53, as numbers are held

    def test_a4_doubles_left_to_right(self):
        assert evaluate("List.Sum({0.1, 0.2})") == 0.1 + 0.2 != 0.3
        assert evaluate("List.Sum({1e308, 1e308})") == math.inf
        assert math.isnan(evaluate("List.Sum({1, #nan})"))
        big = 2 ** 53
        assert evaluate(f"List.Sum({{{big}, 1}})") == big            # as doubles: 2^53 + 1 is 2^53
        assert evaluate("List.Sum({1e16, 1, -1e16})") == (1e16 + 1) - 1e16
        assert evaluate("List.Sum({1, 1" + "0" * 400 + "})") == math.inf   # an item past a double's range is +inf

    def test_a5_a_non_number_after_a_number(self):
        assert call_err("List.Sum({1, #duration(1, 0, 0, 0)})").message == cast("#duration(1, 0, 0, 0)", "Number")
        assert call_err('List.Sum({1, "a"})').message == cast('"a"', "Number")

    def test_a6_the_default_accumulator(self):
        assert evaluate("List.Sum({#duration(1, 0, 0, 0), null, #duration(0, 1, 0, 0)})") == \
            ticked(dt.timedelta(days=1, hours=1))
        assert evaluate("List.Sum({#date(2020, 1, 1)})") == ticked(dt.date(2020, 1, 1))
        assert call_err("List.Sum({#date(2020, 1, 1), #date(2020, 1, 2)})").message == \
            "We cannot apply operator + to types Date and Date."
        assert call_err("List.Sum({#duration(1, 0, 0, 0), 1})").message == \
            "We cannot apply operator + to types Duration and Number."
        e = call_err('List.Sum({"a", "b"})')
        assert e.message == "We cannot apply operator - to types Text and Text."
        assert e.detail["Operator"] == "-" and e.detail["Left"] == "a"
        assert call_err("List.Sum({{1}})").message == "We cannot apply operator - to types List and List."
        assert call_err("List.Sum({true})").message == "We cannot apply operator - to types Logical and Logical."

    def test_a7_times(self):
        # Measured: Desktop 2.157's refresh on the NUC (pivot-studio m_probes.py pq_*, 2026-11-29).
        assert evaluate("List.Sum({#time(23, 0, 0)})") == ticked(dt.time(23))                       # pq_list_sum time
        assert call_err("List.Sum({#time(23, 0, 0), #time(2, 0, 0)})").message == \
            "We cannot apply operator + to types Time and Time."                            # pq_list_sum times
        assert evaluate("List.Sum({#time(23, 0, 0), #duration(0, 2, 0, 0)})") == ticked(dt.time(1))  # wraps past midnight

    def test_a8_precision_decimal(self):
        # Measured: Desktop 2.157's refresh on the NUC (pivot-studio m_probes.py pq_*, 2026-11-29).
        assert evaluate("List.Sum({0.1, 0.2}, Precision.Decimal)") == 0.3                  # pq_list_sum decimal
        assert call_err("List.Sum({#nan}, Precision.Decimal)").message == "The number is out of range of a decimal value."
        assert call_err("List.Sum({1, #duration(1, 0, 0, 0)}, Precision.Decimal)").message == \
            "We cannot apply operator + to types Number and Duration."
        assert evaluate("List.Sum({7e28, 7e28}, Precision.Decimal)") == math.inf           # overflow: the doubles' sign
        assert evaluate("List.Sum({1e16, 1, -1e16}, Precision.Decimal)") == 1              # exact, unlike doubles
        # a whole double within a long converts exactly, not to 15 digits: 2^60 - (2^60 - 256) is 256 (0 if rounded)
        assert evaluate(f"List.Sum({{{2 ** 60}, -{2 ** 60 - 256}}}, Precision.Decimal)") == 256
        # a 19-digit literal is a decimal (audit N4): the decimals add exactly, and the sum is a decimal (N10)
        assert evaluate("List.Sum({1234567890123456768, 1}, Precision.Decimal)").decimal == 1234567890123456769
        # a fractional sum past 15 digits is the decimal, exactly (audit N10; (decimal)0.1 is 0.1, measured)
        assert str(evaluate("List.Sum({0.1, 1e15}, Precision.Decimal)").decimal) == "1000000000000000.1"

    def test_a6_overflow(self):
        date = "The Date operation failed because the resulting value falls outside the range of allowed values."
        assert call_err("List.Sum({#date(9999, 12, 31), #duration(1, 0, 0, 0)})").message == ticked(date)
        assert call_err("#date(9999, 12, 31) + #duration(1, 0, 0, 0)").message == ticked(date)
        assert call_err("#duration(10675199, 0, 0, 0) + #duration(1, 0, 0, 0)").message == (
            "The Duration operation failed because the resulting duration falls outside the range of allowed values.")
        assert evaluate("#duration(1, 0, 0, 0) + #date(2020, 1, 1)") == ticked(dt.date(2020, 1, 2))
        assert evaluate("#time(23, 0, 0) + #duration(0, 2, 0, 0)") == ticked(dt.time(1))
        assert evaluate("#time(1, 0, 0) + #duration(9000000, 0, 0, 0)") == ticked(dt.time(1))     # ticks modulo a day

    def test_a8_an_error_item(self):
        assert call_err('List.Sum({1, error "e", "x"})').message == "e"


# --- List.Numbers ------------------------------------------------------------------------------------------------------

class TestListNumbers:
    def test_l1_arguments(self):
        assert call_err('List.Numbers("a", 1)').message == cast('"a"', "Number")
        assert call_err("List.Numbers(1, null)").message == cast("null", "Number")
        assert call_err('List.Numbers(1, 2, "x")').message == cast('"x"', "Number")
        assert evaluate("List.Numbers(1, 3)") == [1, 2, 3]
        assert evaluate("List.Numbers(1, 3, null)") == [1, 2, 3]

    def test_l2_count(self):
        e = call_err("List.Numbers(1, -1)")
        assert e.message == "The 'count' argument is out of range." and e.detail == -1
        assert call_err("List.Numbers(1, #nan)").message == "The 'count' argument is out of range."   # measured
        assert evaluate("List.Numbers(1, 0)") == []

    def test_l3_start_plus_increment_times_i(self):
        got = evaluate("List.Numbers(0, 9, 0.1)")
        assert got == [0.1 * i for i in range(9)]
        cumulative = 0.0
        for _ in range(8):
            cumulative += 0.1
        assert got[8] != cumulative                                   # multiplied, not accumulated
        assert evaluate("List.Numbers(0, 2.5, 0.1)") == [0, 0.1, 0.2]  # i < 2.5: three items
        assert evaluate("List.Numbers(10, 3, -2)") == [10, 8, 6]

    def test_l4_endless_refused(self):
        assert "isn't supported" in call_refusal("List.Numbers(1, #infinity)").message


# --- Text.ToBinary -----------------------------------------------------------------------------------------------------

class TestTextToBinary:
    def test_x1_arguments(self):
        assert call_err("Text.ToBinary(1)").message == cast("1", "Text")
        assert call_err('Text.ToBinary("x", "a")').message == cast('"a"', "Number")
        assert call_err('Text.ToBinary("x", null, 1)').message == cast("1", "Logical")
        assert call_err('Text.ToBinary(null, "a")').message == cast('"a"', "Number")    # converted before null returns
        assert call_err('Text.ToBinary(null, null, 1)').message == cast("1", "Logical")

    def test_x2_null_text(self):
        assert evaluate("Text.ToBinary(null, 7)") is None

    def test_x3_defaults(self):
        assert evaluate('Text.ToBinary("é")') == b"\xc3\xa9"
        assert call_err('Text.ToBinary("x", 65001.5)').message == "The number is out of range of a 32 bit integer value."

    def test_x4_code_pages(self):
        assert evaluate('Text.ToBinary("xé", 1200)') == b"x\x00\xe9\x00"
        assert evaluate('Text.ToBinary("xé", TextEncoding.BigEndianUnicode)') == b"\x00x\x00\xe9"
        assert evaluate('Text.ToBinary("xé", 1252)') == b"x\xe9"
        for bad in ("-1", "70000"):
            e = call_err(f'Text.ToBinary("x", {bad})')
            assert e.message == "The text encoding is invalid.", bad
        assert "isn't supported" in call_refusal('Text.ToBinary("x", 99)').message

    def test_x5_byte_order_marks(self):
        assert evaluate('Text.ToBinary("x", 65001, true)') == b"\xef\xbb\xbfx"
        assert evaluate('Text.ToBinary("x", 1200, true)') == b"\xff\xfex\x00"
        assert evaluate('Text.ToBinary("x", 1201, true)') == b"\xfe\xff\x00x"
        assert evaluate('Text.ToBinary("x", 20127, true)') == b"x"
        assert evaluate('Text.ToBinary("x", 1252, true)') == b"x"
        assert evaluate('Text.ToBinary("x", 65001, false)') == b"x"

    def test_x6_fallbacks(self):
        assert evaluate('Text.ToBinary("a#(D800)b")') == b"a\xef\xbf\xbdb"
        assert evaluate('Text.ToBinary("#(D800)", 1200)') == b"\xfd\xff"
        assert evaluate('Text.ToBinary("#(D83D)#(DE00)")') == b"\xf0\x9f\x98\x80"
        # Measured: Desktop 2.157's refresh on the NUC (pivot-studio m_probes.py pq_*, 2026-11-29).
        assert evaluate('Text.ToBinary("é#(0001F600)", 20127)') == b"???"     # a "?" per UTF-16 unit (pq_to_binary)
        assert evaluate('Text.ToBinary("x", 0)') == b"x"                      # the machine's ANSI page
        assert evaluate('Text.ToBinary("é", 28591)') == b"\xe9"
        assert "isn't supported" in call_refusal('Text.ToBinary("#(0101)", 28591)').message

    def test_x7_1252_outside_refused(self):
        assert "isn't supported" in call_refusal('Text.ToBinary("#(0101)", 1252)').message


# --- the sample's queries -------------------------------------------------------------------------------------------

def test_the_samples_steps_shape():
    q = ('let Source = #table({"Region", "Units"}, {{"North", 5}, {"South", 2}, {"North", 1}, {"South", 7}}), '
         'Kept = Table.SelectRows(Source, each [Units] > 3), '
         'Grouped = Table.Group(Kept, {"Region"}, {{"Total", each List.Sum([Units]), type number}}) in Grouped')
    t = evaluate(q)
    assert t.columns == ["Region", "Total"] and t.types[1].kind == "number"
    assert force_table(t, errors_as_null=False) == [["North", 5], ["South", 7]]


# --- the review's cases ------------------------------------------------------------------------------------------

SUM = '{{"n", each List.Sum([v])}}'


class TestRewrites:
    def test_a_global_group_drops_nested_sorts(self):
        t = '#table({"k", "v"}, {{"b", 2}, {"a", 1}, {"c", 3}})'
        got = rows(f'Table.Group(Table.Sort(Table.Sort({t}, "v"), "k"), "k", {{"n", each 1}})')
        assert [r[0] for r in got] == ["b", "a", "c"]

    def test_a_computed_sort_key_stops_both_rewrites(self):
        t = '#table({"k", "v"}, {{2, 1}, {1, 2}, {2, 3}})'
        got = rows(f'Table.Group(Table.Sort({t}, {{{{each -[k], Order.Descending}}}}), {{"k"}}, {SUM})')
        assert got == [[1, 2], [2, 4]]                 # the sort kept: 1 first (the unsorted order puts 2 first)
        full = [r[1] for r in rows(f'Table.Sort({T17}, each -[k])')]
        got = [r[1] for r in rows(f'Table.SelectRows(Table.Sort({T17}, each -[k]), each [v] <> 16)')]
        assert got == [v for v in full if v != 16]     # filtered after the full sort
        assert got != sorted(range(16), key=lambda i: -(i % 2))    # not the 16-row (stable) sort
        got = [r[1] for r in rows(f'Table.SelectRows(Table.Sort({T17}, each [k]), each [v] <> 16)')]
        assert got == sorted(range(16), key=lambda i: i % 2)       # a column read: filtered first
        u = '#table({"k", "v"}, {{"b", 1}, {"a", 2}, {"b", 3}})'
        assert [r[1] for r in rows(f'Table.Distinct(Table.Sort({u}, each -[v]), "k")')] == [3, 2]   # after the sort
        assert [r[1] for r in rows(f'Table.Distinct(Table.Sort({u}, {{{{"v", Order.Descending}}}}), "k")')] == [2, 1]

    def test_an_untranslatable_key_keeps_the_rewrites(self):
        # try is not a query expression: the sort order isn't translated, stays a plain sort, the group drops it
        got = rows(f'Table.Group(Table.Sort({T}, {{{{each try -[v] otherwise 0, Order.Ascending}}}}), "k", '
                   '{"n", each Table.RowCount(_)})')
        assert got == [["b", 2], ["a", 1], ["c", 1]]
        got = rows(f'Table.Group(Table.Sort({T}, {{{{each -[v], Order.Ascending}}}}), "k", '
                   '{"n", each Table.RowCount(_)})')
        assert [r[0] for r in got] == ["c", "b", "a"]  # computed: the sort kept (-v ascending, null first)
        # one untranslatable criterion untranslates the whole order
        got = rows(f'Table.Group(Table.Sort({T}, {{{{each -[v], Order.Ascending}}, {{each try 1 otherwise 0, '
                   'Order.Ascending}}), "k", {"n", each Table.RowCount(_)})')
        assert [r[0] for r in got] == ["b", "a", "c"]  # the unsorted order; the computed key alone gives c, b, a
        # a constant key is no computed column either: the group drops the sort (17 tied rows would reorder)
        assert [r[0] for r in rows(f'Table.Group(Table.Sort({T17}, each 1), "v", {{}})')] == list(range(17))
        u = '#table({"k", "v"}, {{2, 1}, {1, 2}, {2, 3}})'
        assert rows(f'Table.Group(Table.Sort({u}, {{{{each let x = -[k] in x, Order.Descending}}}}), {{"k"}}, '
                    '{"n", each List.Sum([v])})') == [[2, 4], [1, 2]]          # a let never translates (audit MN18)

    def test_a_missing_field_is_computed(self):
        e = err(f'Table.Group(Table.Sort({T}, {{{{each [zz], Order.Ascending}}}}), "k", {{"n", each 1}})')
        assert e.message == "The field 'zz' of the record wasn't found."

    def test_column_names_without_reading_rows(self):
        assert evaluate(f'Table.ColumnNames(Table.SelectRows({T}, each error "boom"))') == ["k", "v"]
        bad = 'Table.AddColumn(#table({"a"}, {{1}}), "e", each error "bad")'
        assert evaluate(f'Table.ColumnNames(Table.Group({bad}, {{"e"}}, {{}}))') == ["e"]
        assert evaluate("Table.ColumnNames(Table.FromColumns({1}, type table [a = number]))") == ["a"]
        assert evaluate(f'Table.ColumnNames(Table.Sort(Table.SelectRows({T}, each error "boom"), "k"))') == ["k", "v"]
        assert evaluate(f'Table.ColumnNames(Table.Distinct(Table.SelectRows({T}, each error "boom")))') == ["k", "v"]

    def test_a_comparer_group_over_more_than_16_tied_keys(self):
        # keys 0..19 in the order 0, 10, 1, 11, ...; the comparer has two classes (below 10 or not): Power Query sorts
        # by it (introsort, unstable past 16 rows), then groups runs; each group's key is its run's first row's
        keys = [k for i in range(10) for k in (i, i + 10)]
        t = "#table({\"k\"}, {" + ", ".join("{%d}" % k for k in keys) + "})"
        cmp = "(x, y) => (if x < 10 then 0 else 1) - (if y < 10 then 0 else 1)"
        rcmp = "(x, y) => (if x[k] < 10 then 0 else 1) - (if y[k] < 10 then 0 else 1)"
        try:
            order = [r[0] for r in rows(f"Table.Sort({t}, {rcmp})")]
        except MError as e:
            pytest.fail(f"the stand-in comparer needs the evaluator: {e.message}")
        got = rows(f'Table.Group({t}, "k", {{"c", each Table.RowCount(_)}}, GroupKind.Global, {cmp})')
        firsts = [order[0], next(k for k in order if k >= 10)]
        assert got == [[firsts[0], 10], [firsts[1], 10]]
        assert firsts != [0, 10]                       # the introsort's order, not a stable one

    def test_from_columns_names_item_by_item(self):
        assert call_err('Table.FromColumns({{1}, {2}, {3}}, {"a", "a", 1})').message == \
            "The field 'a' already exists in the record."
