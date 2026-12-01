"""Outside review of pivot-studio #105's covid batch at pin .10 (2026-12-01): the decimal add's scale (R10-S1/N1),
a MissingField.UseNull column over Table.FromList's extra-values row (R10-N2), and a lazy step's row error in
preview_step (R10-O1). Expected values are .NET Framework 4.8's (measured 2026-12-01) or Desktop's code, cited per test."""
import json
import os
import tempfile
import uuid

import pytest

from pbix_mcp.m import MError, evaluate

M = "7922816251426433759354395033"


# --- R10-S1 / R10-N1: .NET's decimal add rounds, then picks the largest scale whose rounded coefficient fits (N10) ---
@pytest.mark.parametrize("a, b, dotnet", [
    (M + ".5", "0.04", M + ".5"),
    (M + ".4", "0.14", M + ".5"),
    (M + ".5", "0.0000001", M + ".5"),
    (M + ".5", "0.0499999999999", M + ".5"),
    (M + ".5", "0.05", "7922816251426433759354395034"),
    (M + ".5", "0.06", "7922816251426433759354395034"),
    (M + ".5", "-0.04", M + ".5"),
    (M + ".4", "0.05", M + ".4"),
    ("10000000000000000000000000000", "0.5", "10000000000000000000000000000"),
    ("1000000000000000000000000000", "0.25", "1000000000000000000000000000.2"),
])
def test_a_decimal_sum_rounds_before_it_picks_the_scale(a, b, dotnet):
    # measured: .NET Framework 4.8, Text.From(List.Sum({a, b}, Precision.Decimal)) (pivot-studio r10_nuc.txt)
    assert evaluate(f"Text.From(List.Sum({{{a}, {b}}}, Precision.Decimal))") == dotnet


def test_a_decimal_sum_past_the_range_still_overflows():
    assert evaluate("List.Sum({79228162514264337593543950335, 0.5}, Precision.Decimal)") == float("inf")


# --- R10-N2: a MissingField.UseNull column is an added null column, not one of Table.FromList's (TV 660-663) --------
SRC = 'Table.FromList({1}, each {1, 2, 3}, {"a", "b"})'
USENULL = f'Table.SelectColumns({SRC}, {{"a", "b", "missing"}}, MissingField.UseNull)'
EXTRA = "There were more columns in the result than expected."


@pytest.mark.parametrize("text", [
    f'Table.RemoveColumns({USENULL}, {{"missing"}}){{0}}',
    f'Table.SelectColumns({USENULL}, {{"a", "b"}}){{0}}',
    f'Table.SelectColumns({USENULL}, {{"b", "a"}}){{0}}',
    f'Table.SelectColumns({USENULL}, {{"b", "missing", "a"}}){{0}}',
])
def test_dropping_the_null_column_keeps_every_source_column_so_the_check_is_met(text):
    with pytest.raises(MError) as e:
        evaluate(text)
    assert (e.value.reason, e.value.message) == ("DataFormat.Error", EXTRA)


def test_dropping_a_source_column_reads_through_a_narrower_selection():
    r = evaluate(f'Table.RemoveColumns({USENULL}, {{"b"}}){{0}}')
    assert [(f, r[f]) for f in r.fields] == [("a", 1), ("missing", None)]
    r = evaluate(f'Table.RemoveColumns(Table.SelectColumns({USENULL}, {{"missing", "a", "b"}}), {{"a"}}){{0}}')
    assert [(f, r[f]) for f in r.fields] == [("missing", None), ("b", 2)]


# --- R10-O1: previewing a step enumerates its rows, so a lazy step's row error is the preview's (SelectRowsQuery 39-50)
@pytest.fixture
def model():
    from pbix_mcp import server
    from pbix_mcp.builder import PBIXBuilder
    b = PBIXBuilder("PreviewR10")
    b.add_table("Sales", [{"name": "a", "data_type": "Int64"}], rows=[{"a": 7}])
    path = os.path.join(tempfile.mkdtemp(), "preview_r10.pbix")
    with open(path, "wb") as f:
        f.write(b.build())
    alias = f"preview-r10-{uuid.uuid4().hex[:12]}"
    assert json.loads(server.pbix_open(path, alias))["success"]
    yield alias
    server.pbix_close(alias, force=True)


ROW_ERR = 'Table.SelectRows(#table({"a"},{{1}}), each error "e")'


@pytest.mark.parametrize("text", [
    f'let s = Table.RenameColumns({ROW_ERR}, {{"a", "b"}}) in s',
    f'let s = Table.SelectColumns({ROW_ERR}, {{"a"}}) in s',
    f'let s = Table.RemoveColumns(Table.AddColumn({ROW_ERR}, "c", each 1), {{"c"}}) in s',
    f'let s = Table.AddColumn({ROW_ERR}, "c", each 1) in s',
    f'let s = {ROW_ERR} in s',
])
def test_a_lazy_steps_row_error_is_the_previews(model, text):
    from pbix_mcp.refresh import preview_step
    p = preview_step(model, text, "s")
    assert (p.kind, p.reason, p.message) == ("error", "Expression.Error", "e")


def test_a_lazy_steps_unmapped_file_is_the_previews(model):
    from pbix_mcp.m.sources import UnmappedSource
    from pbix_mcp.refresh import preview_step

    def files(p):
        raise UnmappedSource(p)
    p = preview_step(model, 'let s = Table.AddColumn(#table({"p"},{{"x"}}), "b", each File.Contents([p])) in s', "s",
                     files=files)
    assert (p.kind, p.path) == ("unmapped", "x")
