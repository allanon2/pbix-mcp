"""pivot-studio #105d: what Desktop 2.157's own refresh answered on the NUC (2026-12-01) where the fork differed.

Every expected value is Desktop's measured answer, from pivot-studio's
python/tests/fixtures/m-desktop/<case>.json (cited per test as case, row): an error's Detail as the probe's
``_detail`` wrapper showed it, a cell's value, or the model's stored rows.
"""
from __future__ import annotations

import datetime as dt

import pytest

from pbix_mcp.m import MError, Refusal, evaluate
from pbix_mcp.m.load import load_rows
from pbix_mcp.m.values import CellError, MType, Record


def _error(m: str) -> MError:
    with pytest.raises(MError) as e:
        v = evaluate(m)
        if hasattr(v, "rows"):
            v.rows  # noqa: B018  (a lazy table fails when read)
    return e.value


def _refusal(m: str) -> Refusal:
    with pytest.raises(Refusal) as e:
        v = evaluate(m)
        if hasattr(v, "rows"):
            v.rows  # noqa: B018  (a lazy table fails when read)
    return e.value


def _cast_detail(m: str):
    e = _error(m)
    assert e.message.startswith("We cannot convert"), e.message
    assert isinstance(e.detail, Record), e.detail
    assert list(e.detail.fields) == ["Value", "Type"]
    assert isinstance(e.detail["Type"], MType)
    return e.detail["Value"]


# --- a cast error's Detail is [Value, Type] (CastTypeMismatch) ----------------------------------------------------

def test_cast_detail_text_combine():          # k_text row 4: record: Value=1; Type=<not text>
    assert _cast_detail('Text.Combine({1, "a"})') == 1


def test_cast_detail_comparer_result():       # m_lists row 5: record: Value=-1; Type=<not text>
    assert _cast_detail("List.Contains({1, 2}, 2, (x, y) => x - y)") == -1


def test_cast_detail_item_of_text():          # m_lists row 48: record: Value=abc; Type=<not text>
    assert _cast_detail('"abc"{0}?') == "abc"


def test_cast_detail_duration_days_date():    # w_days row 8: record: Value=1/1/2024; Type=<not text>
    assert _cast_detail("Duration.Days(#date(2024, 1, 1))") == dt.date(2024, 1, 1)


def test_cast_detail_name_generator():        # m_lists row 39: record: Value=1; Type=<not text>
    assert _cast_detail('Table.ColumnNames(Table.TransformColumnNames(#table({"a"}, {{1}}), each 1))') == 1


def test_cast_detail_null_value():            # k_text row 25: record: Type=<not text> (Value null drops out)
    assert _cast_detail('Text.Contains("abc", null)') is None


# --- NumberOutOfRange's Detail is the number ------------------------------------------------------------------------

def test_int32_detail_text_start():           # k_text rows 11-12: the message, then "other" (a number)
    e = _error('Text.Start("abc", 1.5)')
    assert e.message == "The number is out of range of a 32 bit integer value."
    assert e.detail == 1.5


def test_int32_detail_item_access():          # m_lists rows 43-44
    e = _error("{1}{1.5}?")
    assert e.message == "The number is out of range of a 32 bit integer value."
    assert e.detail == 1.5


def test_int32_detail_past_range():          # the same NumberOutOfRange (one raise site, its detail the number)
    e = _error("{1}{2147483648}?")
    assert e.message == "The number is out of range of a 32 bit integer value."
    assert e.detail == 2147483648


# --- a missing column's Detail is its name ----------------------------------------------------------------------------

def test_missing_column_detail():             # j_args rows 17-18: text: zz
    e = _error('Table.ExpandTableColumn(#table({"n"}, {{#table({"x"}, {{1}})}}), "zz", {"x"}, {"a", "b"})')
    assert e.message == "The column 'zz' of the table wasn't found."
    assert e.detail == "zz"


@pytest.mark.parametrize("m", ['Table.RemoveColumns(#table({"a"}, {{1}}), {"zz"})',
                               'Table.RenameColumns(#table({"a"}, {{1}}), {"zz", "b"})'])
def test_missing_column_detail_other_steps(m):   # TableColumnNotFound's detail is the name wherever it is raised
    e = _error(m)
    assert e.message == "The column 'zz' of the table wasn't found."
    assert e.detail == "zz"


# --- Table.TransformColumns over an error cell with a function that ignores its argument -------------------------------

def test_transform_unread_error_cell():       # m_tc_cell_error row 0: a = 1
    t = evaluate('Table.TransformColumns(#table({"a"}, {{error "e"}}), {"a", each 1})')
    assert t.rows[0] == [1]


def test_transform_read_error_cell():         # M35 where the function reads its argument: the cell's own error
    t = evaluate('Table.TransformColumns(#table({"a"}, {{error "e"}}), {"a", each _ + 1})')
    assert isinstance(t.rows[0][0], CellError) and t.rows[0][0].error.message == "e"


# --- Date.From under a neutral culture ------------------------------------------------------------------------------

def test_date_from_other_neutral_refused():  # a neutral culture whose patterns aren't held: an explicit refusal
    e = _refusal('Date.From("15/03/2024", "fr")')
    assert "neutral culture" not in e.message and "isn't supported yet" in e.message


# --- Table.FromList's too-long row (#370), as the load reads it ---------------------------------------------------------

_FL2 = "Table.FromList({1, 2}, each if _ = 1 then {_} else {_, _}, 1)"


def test_load_reads_extra_row_values():       # row_load_all: the model stores [[1], [2]]
    assert sorted(load_rows(evaluate(_FL2), [("Column1", "int64")], errors_as_null=True)) == [[1], [2]]


def test_load_after_add_column_row_error():   # row_load_unread: [[None], [1]] (AddColumn reads the row)
    v = evaluate(f'Table.AddColumn({_FL2}, "c", each 1)')
    assert sorted(load_rows(v, [("c", "int64")], errors_as_null=True), key=repr) == [[1], [None]]


def test_row_access_still_fails():            # row_access row 4: the enumerated row is the error
    e = _error(f"{_FL2}{{1}}")
    assert e.message == "There were more columns in the result than expected."


def test_buffer_then_load_row_error():        # Table.Buffer enumerates the rows: the row is an error there
    v = evaluate(f"Table.Buffer({_FL2})")
    assert sorted(load_rows(v, [("Column1", "int64")], errors_as_null=True), key=repr) == [[1], [None]]


def test_projection_dropping_columns_reads_no_extra():  # code: a narrower selection never checks the extra values
    t = evaluate('Table.SelectColumns(Table.FromList({1, 2}, each {_, _, _}, {"a", "b"}), {"a"})')
    assert [list(r) for r in t.rows] == [[1], [2]]


# --- the Currency load of a value past its range --------------------------------------------------------------------

def test_currency_load_out_of_range_fails():  # n_load_currency: Desktop's refresh fails (OLE DB 0x80040E57)
    v = evaluate("#table(type table [v = Currency.Type], {{9007199254740993}})")
    with pytest.raises(MError):
        load_rows(v, [("v", "decimal")], errors_as_null=True)


# --- round 2 ---------------------------------------------------------------------------------------------------------

_SEL = f'Table.SelectColumns(Table.AddColumn({_FL2}, "c", each 1), {{"c"}})'


def test_selection_below_added_column():     # row_load_selected: c = 1 on both rows; the model stores [[1], [1]]
    t = evaluate(_SEL)
    assert t.columns == ["c"] and [list(r) for r in t.rows] == [[1], [1]]
    assert load_rows(t, [("c", "int64")], errors_as_null=True) == [[1], [1]]


def test_selection_below_added_column_that_reads_the_row():   # code: [Column1] keeps the whole input: the row error
    t = evaluate(f'Table.SelectColumns(Table.AddColumn({_FL2}, "c", each [Column1]), {{"c"}})')
    assert t.rows[0] == [1] and isinstance(t.rows[1][0], CellError)


def test_selection_below_added_column_keeps_values():   # the narrowed input still computes from the columns read
    t = evaluate('Table.SelectColumns(Table.AddColumn(#table({"a", "b", "x"}, {{1, 2, 3}}), "c", each [a] + 10), '
                 '{"c", "b"})')
    assert t.columns == ["c", "b"] and [list(r) for r in t.rows] == [[11, 2]]


@pytest.mark.parametrize("ty, message", [("type number", "We couldn't convert to Number."),
                                         ("Int64.Type", "We couldn't convert to Number."),
                                         ("Currency.Type", "We couldn't convert to Number."),
                                         ("type datetime", "We couldn't convert to DateTime."),
                                         ("type logical", "We couldn't convert to Logical.")])
def test_from_functions_default_case(ty, message):   # code: each X.From's default case, Detail = the value
    t = evaluate(f'Table.TransformColumnTypes(#table({{"a"}}, {{{{{{1}}}}}}), {{{{"a", {ty}}}}})')
    e = t.rows[0][0].error
    assert (e.reason, e.message, e.detail) == ("DataFormat.Error", message, [1])


def test_select_columns_missing_column():    # code: GetColumnBindings → TableColumnNotFound
    e = _error('Table.SelectColumns(#table({"a"}, {{1}}), {"zz"})')
    assert (e.message, e.detail) == ("The column 'zz' of the table wasn't found.", "zz")


def test_date_from_neutral_en_parses():      # w_date_from row 23: 2024-03-15 (en's patterns measured on the NUC)
    assert evaluate('Date.From("3/15/2024", "en")') == dt.date(2024, 3, 15)


def test_selection_below_added_column_reading_the_whole_row():   # code: `each _` reads every input column
    t = evaluate(f'Table.SelectColumns(Table.AddColumn({_FL2}, "c", each _), {{"c"}})')
    assert isinstance(t.rows[1][0], CellError)


def test_selection_dropping_the_added_column():   # the selection goes below; the added column is gone
    t = evaluate(f'Table.SelectColumns(Table.AddColumn({_FL2}, "c", each [Column1]), {{"Column1"}})')
    assert t.columns == ["Column1"] and t.rows[0] == [1]


def test_remove_columns_below_added_column():   # code: RemoveColumns builds SelectColumns of the kept columns, so the
    # row_load_selected shape written with RemoveColumns pushes down the same way
    t = evaluate(f'Table.RemoveColumns(Table.AddColumn({_FL2}, "c", each 1), {{"Column1"}})')
    assert t.columns == ["c"] and [list(r) for r in t.rows] == [[1], [1]]
    assert load_rows(t, [("c", "int64")], errors_as_null=True) == [[1], [1]]
    t = evaluate(f'Table.RemoveColumns(Table.AddColumn({_FL2}, "c", each [Column1]), {{"Column1"}})')
    assert isinstance(t.rows[1][0], CellError)


def test_remove_columns_listed_twice():   # code: TableValue.RemoveColumns → DuplicateField, after the missing check
    e = _error('Table.RemoveColumns(#table({"a", "b"}, {{1, 2}}), {"a", "a"})')
    assert (e.reason, e.message) == ("Expression.Error", "The field 'a' already exists in the record.")
    assert list(e.detail.fields) == ["Name", "Value"] and e.detail["Name"] == "a" and e.detail["Value"] is None
    assert _error('Table.RemoveColumns(#table({"a"}, {{1}}), {"a", "a", "zz"})').message == \
        "The column 'zz' of the table wasn't found."
