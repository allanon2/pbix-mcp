"""Table.Distinct with the library comparers (audit-m-tables U2-U7, V5-V7): the comparer's equality side decides
which rows are duplicates, hashed consistently with it (V6); the first row wins, input order kept. The comparer is
passed down into lists, records and tables (V7, read in Power Query's code). Expected values worked out by hand from
the rules; the casing ones from Windows' table (K31, measured)."""
import pytest

from pbix_mcp.m import MError, evaluate

T = '#table({"a", "b"}, {{"x", 1}, {"X", 2}, {"y", 3}, {"x", 4}})'
T2 = '#table({"a", "b"}, {{"x", "p"}, {"X", "P"}, {"x", "q"}})'
INVALID = "The specified distinct criteria is invalid."


def col(expr: str, c: str = "b"):
    t = evaluate(expr)
    i = t.columns.index(c)
    return [r[i] for r in t.rows]


def msg(expr: str) -> str:
    with pytest.raises(MError) as e:
        evaluate(f"Table.RowCount({expr})")
    return e.value.message


def test_column_with_a_comparer():
    assert col(f'Table.Distinct({T}, {{"a", Comparer.OrdinalIgnoreCase}})') == [1, 3]
    assert col(f'Table.Distinct({T}, {{"a", Comparer.Ordinal}})') == [1, 2, 3]


def test_whole_row_comparer():
    assert col(f"Table.Distinct({T}, Comparer.OrdinalIgnoreCase)") == [1, 2, 3, 4]
    assert col(f"Table.Distinct({T2}, Comparer.OrdinalIgnoreCase)") == ["p", "q"]
    assert col(f"Table.Distinct({T2}, Comparer.Ordinal)") == ["p", "P", "q"]


def test_list_of_pairs():
    assert col(f'Table.Distinct({T2}, {{{{"a", Comparer.OrdinalIgnoreCase}}, {{"b", Comparer.Ordinal}}}})') == \
        ["p", "P", "q"]
    assert col(f'Table.Distinct({T2}, {{{{"a", Comparer.OrdinalIgnoreCase}}, {{"b", Comparer.OrdinalIgnoreCase}}}})') \
        == ["p", "q"]


def test_key_selector_function():
    assert col(f"Table.Distinct({T}, {{each [b] > 1, Comparer.Ordinal}})") == [1, 2]
    assert col(f"Table.Distinct({T}, {{each [a], Comparer.OrdinalIgnoreCase}})") == [1, 3]


def test_windows_casing_decides_duplicates():
    t = '#table({"a"}, {{"#(0131)"}, {"I"}, {"#(01C5)"}, {"#(01C4)"}, {"#(01C6)"}, {"i"}})'
    assert col(f'Table.Distinct({t}, {{"a", Comparer.OrdinalIgnoreCase}})', "a") == \
        ["ı", "I", "ǅ", "Ǆ"]


def test_numbers_under_a_comparer():
    assert col('Table.Distinct(#table({"n"}, {{1}, {1.0}, {2}}), {"n", Comparer.FromCulture("en-US")})', "n") == [1, 2]
    assert len(col('Table.Distinct(#table({"n"}, {{#nan}, {#nan}}), {"n", Comparer.Ordinal})', "n")) == 2
    assert col('Table.Distinct(#table({"n"}, {{1}, {"1"}, {null}, {null}}), {"n", Comparer.OrdinalIgnoreCase})',
               "n") == [1, "1", None]


def test_structured_keys_compare_under_the_comparer():
    t = '#table({"k", "v"}, {{{"a", [x = "b"]}, 1}, {{"A", [x = "B"]}, 2}, {{"A", [x = "C"]}, 3}})'
    assert col(f'Table.Distinct({t}, {{"k", Comparer.OrdinalIgnoreCase}})', "v") == [1, 3]
    assert col(f'Table.Distinct({t}, {{"k", Comparer.Ordinal}})', "v") == [1, 2, 3]


@pytest.mark.parametrize("criteria", [
    "each [a]", '{"a", (x, y) => 0}', '{"a", null}', '{{"a"}}', '{{"a", Comparer.Ordinal}, "b"}',
    '{{"a", Comparer.Ordinal, 1}}', '{1, Comparer.Ordinal}', '{"zz", Comparer.Ordinal}', "Comparer.Equals",
])
def test_invalid_criteria(criteria):
    assert msg(f"Table.Distinct({T}, {criteria})") == INVALID


def test_comparer_equals_passes_down():
    eq = "Comparer.Equals(Comparer.OrdinalIgnoreCase, "
    assert evaluate(eq + '{"a", {"B"}}, {"A", {"b"}})') is True
    assert evaluate(eq + '[a = "x", b = "y"], [b = "Y", a = "X"])') is True
    assert evaluate(eq + '#table({"a"}, {{"x"}}), #table({"a"}, {{"X"}}))') is True
    assert evaluate(eq + '#table({"a"}, {{"x"}}), #table({"a"}, {{"y"}}))') is False
    assert evaluate(eq + '#table({"a"}, {{"x"}}), #table({"b"}, {{"x"}}))') is False      # rows are records
    assert evaluate(eq + '#table({"a"}, {}), #table({"b"}, {}))') is True                 # no rows to differ
    assert evaluate(eq + '#table({"a"}, {{"x"}}), #table({"a"}, {{"x"}, {"x"}}))') is False


def test_a_list_of_pairs_needs_lists():
    # U4 wraps it; the inner error is the item's conversion to a list
    with pytest.raises(MError) as e:
        evaluate(f'Table.RowCount(Table.Distinct({T}, {{{{"a", Comparer.Ordinal}}, "b"}}))')
    assert e.value.message == INVALID
    assert e.value.__cause__.message == 'We cannot convert the value "b" to type List.'
