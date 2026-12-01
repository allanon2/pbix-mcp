"""Outside review of the covid batch, 2026-12-01, area x1: joins, row errors, lazy steps (pivot-studio #105).

Expected values are Desktop 2.157's, from its M engine's code (cited per test) or the audit's measured rules, never
from our output."""
import pytest

from pbix_mcp.m import MError, evaluate
from pbix_mcp.m.load import load_rows

EXTRA = "There were more columns in the result than expected."
BAD = "Table.FromList({1, 2}, each if _ = 1 then {_} else {_, _}, 1)"     # row 1 has an extra value
KEY_ERR = ('Table.NestedJoin(#table({"k","v"},{{"A",1},{error "x",2},{"B",3}}),{"k"},'
           '#table({"r"},{{"A"}}),{"r"},"n")')                            # J7: row 1's read fails
LAZY_ERR = 'Table.SelectRows(#table({"a"}, {{1}}), each error "e")'      # reading a row fails "e"


def message(expr: str) -> str:
    with pytest.raises(MError) as e:
        evaluate(expr)
    return e.value.message


# --- A-S1 (A-O1, A-N1): a NaN key on an index join's indexed side matches nothing ------------------------------------

@pytest.mark.parametrize("expr, want", [
    ('Table.RowCount(Table.Join(#table({"k"},{{0/0}}),"k",#table({"r"},{{1}}),"r",JoinKind.Inner,'
     'JoinAlgorithm.LeftIndex))', 0),
    ('Table.Join(#table({"k"},{{0/0}}),"k",#table({"r"},{{1}}),"r",JoinKind.LeftOuter,JoinAlgorithm.LeftIndex){0}[r]',
     None),
    ('Table.RowCount(Table.Join(#table({"k"},{{1}}),"k",#table({"r"},{{0/0}}),"r",JoinKind.Inner,'
     'JoinAlgorithm.RightIndex))', 0),
    ('Table.RowCount(Table.Join(#table({"k"},{{0/0},{0/0},{1}}),"k",#table({"r"},{{1}}),"r",JoinKind.LeftOuter,'
     'JoinAlgorithm.LeftIndex))', 3),
])
def test_nan_key_in_an_index_join(expr, want):
    assert evaluate(expr) == want


# --- A-N8: a join with no key columns still reads each row -----------------------------------------------------------

def test_join_without_keys_reads_the_row():
    assert message('Table.RowCount(Table.Join(Table.FromList({1, 2}, each if _ = 1 then {_} else error "boom", 1), '
                   '{}, #table({"r"}, {{10}}), {}))') == "boom"


# --- A-N4: an expansion reads the types only when they are asked ------------------------------------------------------

def test_expand_does_not_read_the_types_at_the_call():
    assert evaluate('Table.ColumnNames(Table.ExpandTableColumn(Table.NestedJoin(#table({"k", "o"}, {}), {"k"}, '
                    '() => error "boom", {"r"}, "n"), "o", {"x"}))') == ["k", "x", "n"]


# --- A-S3 (A-N6): MissingField.UseNull adds the null column first; the selection narrows the source -----------------

def test_use_null_selection_dropping_a_column_skips_the_extra_values():
    t = 'Table.SelectColumns(Table.FromList({1}, each {1,2,3}, {"a","b"}), {"a","missing"}, MissingField.UseNull){0}'
    assert evaluate(f"{t}[a]") == 1 and evaluate(f"{t}[missing]") is None
    assert evaluate(f'Table.SelectColumns({BAD}, {{"Missing"}}, MissingField.UseNull){{1}}[Missing]') is None


def test_use_null_selection_keeping_every_column_meets_the_check():
    assert message('Table.SelectColumns(Table.FromList({1}, each {1,2,3}, {"a","b"}), {"b","a","missing"}, '
                   'MissingField.UseNull){0}') == EXTRA


# --- A-S4 (A-N7): PromoteHeaders keeps the source's row errors --------------------------------------------------------

def test_promote_headers_keeps_a_row_error():
    assert message('Table.PromoteHeaders(Table.FromList({"h","y"}, (s) => if s = "h" then {"a"} else error "x", '
                   '{"c"})){0}') == "x"
    assert evaluate('Table.RowCount(Table.RemoveRowsWithErrors(Table.PromoteHeaders(Table.FromList({1, 2}, '
                    'each if _ = 1 then {"h"} else error "boom", 1)), {}))') == 0
    assert message('Table.PromoteHeaders(Table.FromList({"h", 2}, each if _ = "h" then {_} else {_, _}, 1)){0}') \
        == EXTRA


# --- A-O2 (B-S3, A-N5, B-N6): row-wise column steps are lazy; a row whose read fails fails only there ----------------

def test_key_error_row_fails_only_where_it_is_read():
    assert evaluate(f'Table.ColumnNames(Table.RenameColumns({KEY_ERR},{{"v","w"}}))') == ["k", "w", "n"]
    assert evaluate(f'Table.AddColumn({KEY_ERR},"c",each Table.RowCount([n])){{0}}[c]') == 1
    assert message(f'Table.RenameColumns({KEY_ERR},{{"v","w"}}){{1}}') == "x"
    assert evaluate(f'Table.SelectColumns({KEY_ERR},{{"v"}}){{2}}[v]') == 3
    assert evaluate(f'Table.RemoveColumns({KEY_ERR},{{"n"}}){{0}}[v]') == 1
    assert message(f'Table.RowCount(Table.Buffer(Table.RenameColumns({KEY_ERR},{{"v","w"}})))') == "x"


@pytest.mark.parametrize("step, names", [
    ('Table.TransformColumnNames(t, each "b")', ["b"]),
    ('Table.RenameColumns(t, {"a", "b"})', ["b"]),
    ('Table.SelectColumns(t, {"a"})', ["a"]),
    ('Table.RemoveColumns(t, {"a"})', []),
    ('Table.AddColumn(t, "c", each 1)', ["a", "c"]),
])
def test_column_steps_read_no_row(step, names):
    assert evaluate(f"let t = {LAZY_ERR} in Table.ColumnNames({step})") == names
    assert message(f"let t = {LAZY_ERR} in Table.RowCount({step})") == "e"


@pytest.mark.parametrize("step", [
    'Table.TransformColumnNames(t, each _ & "x")',
    'Table.RenameColumns(t, {"a", "ax"})',
    'Table.SelectColumns(t, {"a"}, MissingField.UseNull)',
    'Table.AddColumn(t, "c", each 1)',
])
def test_rows_never_read_the_types(step):
    t = 'Table.TransformColumns(#table({"a"}, {{1}}), {"a", each _, 5})'    # its type fails only when read
    assert evaluate(f"let t = {t} in Table.RowCount({step})") == 1


def test_rename_keeps_an_extra_values_row():
    r = f'Table.RenameColumns({BAD}, {{"Column1", "c"}})'
    assert evaluate(f"Table.SelectColumns({r}, {{}}){{1}} = []")
    assert load_rows(evaluate(r), [("c", "double")], errors_as_null=False) == [[1.0], [2.0]]
    assert message(f'Table.TransformColumnNames({BAD}, each "c"){{1}}') == EXTRA
    assert evaluate(f'Table.SelectColumns(Table.TransformColumnNames({BAD}, each "c"), {{}}){{1}} = []')


# --- D-N3: a key lookup reads its first match's row before looking for a second -------------------------------------

def test_key_lookup_reads_the_first_match():
    assert message("Table.FromList({1,2}, each {_,_}, 1){[]}") == EXTRA
    assert message(f"({BAD}){{[]}}") == "The key matched more than one row in the table."


# --- TransformColumns is ReplaceColumns, a row-wise step (``TV`` 1094-1123): a row error stays one -------------------

@pytest.mark.parametrize("step", [
    'Table.TransformColumns(t, {"Column1", each 1})',
    'Table.TransformColumns(t, {"Column1", each _})',
    'Table.TransformColumns(t, {"zz", each 1}, null, MissingField.UseNull)',
])
def test_transform_columns_keeps_a_row_error(step):
    assert message(f"let t = {BAD} in ({step}){{1}}") == EXTRA
    assert evaluate(f"let t = {BAD} in ({step}){{0}}[Column1]") == 1
    boom = 'Table.FromList({1, 2}, each if _ = 1 then {_} else error "boom", 1)'
    assert evaluate(f"let t = {boom} in Table.RowCount(Table.RemoveRowsWithErrors({step}))") == 1


def test_transform_columns_keeps_a_read_error_row():
    assert evaluate(f'Table.TransformColumns({KEY_ERR}, {{"v", each _ * 10}}){{2}}[v]') == 30
    assert message(f'Table.TransformColumns({KEY_ERR}, {{"v", each _ * 10}}){{1}}') == "x"
    # J7: a read error is not a row's error, so Table.RemoveRowsWithErrors doesn't catch it
    assert message(f'Table.RowCount(Table.RemoveRowsWithErrors(Table.TransformColumns({KEY_ERR}, '
                   f'{{"v", each _ * 10}})))') == "x"


# --- A selection over Table.TransformColumns reaches its input (ReplaceColumns = AddColumns + a projection) ----------

TC_ADDED = f'Table.TransformColumns(Table.AddColumn({BAD}, "c", each 1), {{"c", each _ * 10}})'


def test_selection_over_transform_columns_narrows_the_input():
    # Desktop 2.157, measured 2026-12-01 (#105e): pivot-studio python/tests/fixtures/m-desktop/
    # e_x1_tc_extra_selected.json gives c = 10 on both rows
    assert evaluate(f'Table.SelectColumns({TC_ADDED}, {{"c"}}){{1}}[c]') == 10
    assert evaluate(f'Table.SelectColumns({TC_ADDED}, {{"c"}}){{0}}[c]') == 10
    assert evaluate(f'Table.RemoveColumns({TC_ADDED}, {{"Column1"}}){{1}}[c]') == 10      # by the same code
    assert evaluate(f'Table.SelectColumns(Table.TransformColumns({BAD}, {{"zz", each 1}}, null, '
                    f'MissingField.UseNull), {{"zz"}}){{1}}[zz]') is None


def test_selection_keeping_every_input_column_meets_the_check():
    assert message(f'Table.SelectColumns({TC_ADDED}, {{"c", "Column1"}}){{1}}') == EXTRA      # by code
