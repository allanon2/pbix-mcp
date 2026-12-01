"""A row that is itself an error (pivot-studio #370): Table.FromList makes a row whose splitter gives more values than
the table has columns one row error (ExtraValues.Error, "There were more columns in the result than expected.").
Reading the row -- row access, a row-wise function, the load -- fails with it; reading one of its cells fails as
before (the NUC probe ``from_list_extra_error``). Expected values are written from that rule, not from the code."""
import pytest

from pbix_mcp.m import MError, evaluate
from pbix_mcp.m.evaluate import force_table
from pbix_mcp.m.load import load_rows

EXTRA = "There were more columns in the result than expected."
BAD = "Table.FromList({1, 2}, each if _ = 1 then {_} else {_, _}, 1)"     # row 0 fine, row 1 a row error


def test_row_access_fails_on_the_row():
    assert evaluate('try Table.FromList({1, 2}, each {_, _}, 1){0} otherwise "row error"') == "row error"
    assert evaluate(f'(try ({BAD}){{1}})[Error][Message]') == EXTRA
    assert evaluate(f'(try ({BAD}){{1}})[Error][Reason]') == "DataFormat.Error"
    assert evaluate(f"({BAD}){{0}}[Column1]") == 1


def test_one_cell_fails_as_before():
    assert evaluate(f'(try ({BAD}){{1}}[Column1])[Error][Message]') == EXTRA
    assert evaluate(f"Table.RowCount({BAD})") == 2           # still a row


def test_key_lookup_reads_the_row():
    assert evaluate(f'try ({BAD}){{[Column1 = 1]}} otherwise "e"') == "e"


@pytest.mark.parametrize("step", [
    'Table.AddColumn(t, "x", each 5)',
    'Table.RenameColumns(t, {"Column1", "c"})',
    'Table.Buffer(t)',
    'Table.AddIndexColumn(t, "i")',
    'Table.TransformColumnTypes(t, {"Column1", type number})',
])
def test_steps_over_it_keep_the_row_an_error(step):
    assert evaluate(f'let t = {BAD} in try ({step}){{1}} otherwise "e"') == "e"
    assert evaluate(f'let t = {BAD} in try ({step}){{0}} otherwise "e"') != "e"


@pytest.mark.parametrize("step", ['Table.RemoveColumns(t, {"Column1"})', 'Table.SelectColumns(t, {})'])
def test_a_projection_dropping_a_column_never_meets_the_extra_values(step):
    # #105d: a narrower selection reads no field past its last column, where the extra-values check sits
    assert evaluate(f'let t = {BAD} in try ({step}){{1}} otherwise "e"') != "e"


def test_add_column_cell_fails_with_the_row_error():
    assert evaluate(f'let t = {BAD} in (try Table.AddColumn(t, "x", each 5){{1}}[x])[Error][Message]') == EXTRA


def test_row_wise_function_fails():
    assert evaluate(f'let t = {BAD} in try Table.SelectRows(t, each true) otherwise "e"') != "e"   # lazy: the call
    assert evaluate(f'let t = {BAD} in try Table.RowCount(Table.Buffer(Table.SelectRows(t, each true))) '
                    'otherwise "e"') == "e"


def test_load_reads_the_row():
    t = evaluate(BAD)
    # The load reads a row only through its cells: TableValueDataReader's indexer reads Current.Value.AsRecord in
    # each cell's GetValue (Read() is MoveNext alone), and DataReaderPageReader keeps each failure as that cell's
    # error. With no column there is no GetValue, so the row is never read and loads as an empty row.
    assert load_rows(t, [], errors_as_null=False) == [[], []]
    assert load_rows(t, [], errors_as_null=True) == [[], []]
    # measured 2026-12-01 (#105d, row_load_all): the reader reads cell by cell, so the too-long row loads its values
    assert load_rows(t, [("Column1", "double")], errors_as_null=True) == [[1.0], [2.0]]
    assert load_rows(t, [("Column1", "double")], errors_as_null=False) == [[1.0], [2.0]]
    assert force_table(evaluate("Table.SelectColumns(" + BAD + ", {})"), errors_as_null=False) == [[], []]
    assert force_table(evaluate("Table.SelectColumns(" + BAD + ", {})"), errors_as_null=True) == [[], []]
