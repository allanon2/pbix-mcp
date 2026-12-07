"""The 0.9.154 merge's cases (test_merge_0_9_154_keeps_ours.py) against Power BI
Desktop 2.157's own answers to them, measured 2026-12-06 over its loopback
ADOMD connection (fixtures/desktop_merge_0_9_154.json), asked here by the
query route on the same model. Behaviour, not code: what Desktop returned.

Desktop's rules these pin, where the merge's answers differed:
- a VAR's name has its value's declared type: VAR v = "a" RETURN v = 1 is the
  comparison's type error, as "a" = 1 is, also where the VAR is BLANK at run
  time (VAR v = SELECTEDVALUE(Opp[Name]) RETURN IF(v = 1, 1, 0));
- ROW checks its names before it evaluates a value: ROW("a", ERROR(..), "A", 2)
  is the duplicate name's error;
- MEDIANX checks its arguments' kinds before it reads a row: a text expression
  over no rows is its type error, and a scalar first argument is "expects a
  table expression";
- NONVISUAL on a filter of a column not grouped by is refused.
The cases still unsupported here are expected failures (strict: a fix that
makes one pass fails the run, so its mark is taken off with it).
"""
from __future__ import annotations

import datetime as dt
import json
import re
from pathlib import Path

import pytest

from pbix_mcp.dax.query import execute_query
from pbix_mcp.errors import DAXEvaluationError

pytestmark = pytest.mark.unit

CASES = json.loads((Path(__file__).parent / "fixtures" / "desktop_merge_0_9_154.json")
                   .read_text("utf-8"))["cases"]
UNSUPPORTED = {
    "fmt_ja_long": "FORMAT's Long Date in ja-JP",
    "fmt_it_names": "FORMAT's day and month names in it-IT",
    "fmt_invariant_long": "FORMAT's Long Date in the invariant culture",
    "fmt_unknown_long": "FORMAT's Long Date in an unknown culture",
    "groupby_same_as_group": "GROUPBY naming a column as its group column",
}
# Desktop's column types as the query route names them
TYPES = {"String": "Text", "Int64": "Integer", "Double": "Double", "Boolean": "Boolean",
         "DateTime": "DateTime", "Decimal": "Decimal"}
TABLES = {
    "Opp": {"columns": ["Rank", "Name", "Flag", "When", "Probability"],
            "rows": [[1, "a", True, dt.datetime(2026, 1, 5), 0.1],
                     [2, "b", False, dt.datetime(2026, 1, 6), 0.2],
                     [3, "a", True, dt.datetime(2026, 1, 7), 0.3]]},
    "_M": {"columns": ["Column1"], "rows": [["x"]]},
    "dbo.T": {"columns": ["K"], "rows": [["a"], ["b"]]},
}
COLUMN_TYPES = {("Opp", "Rank"): "Int64", ("Opp", "Name"): "String", ("Opp", "Flag"): "Boolean",
                ("Opp", "When"): "DateTime", ("Opp", "Probability"): "Double", ("_M", "Column1"): "String",
                ("dbo.T", "K"): "String"}
MEASURES = {"Total": "SUM(Opp[Rank])", "clash_m": "IF(MAX(Opp[Name]) = 1, 1, 0)"}


def _run(text: str) -> list:
    return execute_query(text, TABLES, dict(MEASURES), measure_tables={m: "_M" for m in MEASURES},
                         column_types=COLUMN_TYPES)


def _params():
    for name in CASES:
        reason = UNSUPPORTED.get(name)
        marks = [pytest.mark.xfail(strict=True, reason=reason)] if reason else []
        yield pytest.param(name, marks=marks, id=name)


def test_the_fixture_is_whole():
    assert len(CASES) == 22 and set(UNSUPPORTED) <= set(CASES)


@pytest.mark.parametrize("name", _params())
def test_a_query_answers_as_desktop(name):
    case = CASES[name]
    want_error = case.get("error")
    if want_error is not None:
        with pytest.raises(DAXEvaluationError) as e:
            _run(case["dax"])
        strip = lambda m: re.sub(r"^Query \(\d+, \d+\) ", "", m)   # noqa: E731
        assert strip(e.value.message) == strip(want_error)
        return
    (table,) = _run(case["dax"])
    assert [c["name"] for c in table["columns"]] == case["columns"]
    assert [c["type"] for c in table["columns"]] == [TYPES[t] for t in case["types"]]
    assert [list(r) for r in table["rows"]] == case["rows"]


# The same rules where Desktop's cases don't reach: these follow from the rules
# above and are NOT measured (no case asked Desktop them).

def _value(text: str):
    (table,) = _run(text)
    return [list(r) for r in table["rows"]]


def test_a_var_typed_from_a_var_and_a_var_that_matches():
    msg = "DAX comparison operations do not support comparing values of type Text with values of type Integer."
    with pytest.raises(DAXEvaluationError) as e:
        _run('EVALUATE ROW("v", VAR v = "a" VAR w = v RETURN w = 1)')
    assert msg in e.value.message
    assert _value('EVALUATE ROW("v", VAR v = 1 RETURN v = 1)') == [[True]]
    assert _value('EVALUATE ROW("v", VAR v = "a" RETURN v = "a")') == [[True]]


def test_medianx_over_a_table_and_a_number_still_answers():
    assert _value('EVALUATE ROW("v", MEDIANX(Opp, Opp[Rank]))') == [[2]]
    assert _value('EVALUATE ROW("v", MEDIANX(FILTER(Opp, Opp[Rank] > 1), Opp[Rank]))') == [[2.5]]


def test_nonvisual_on_a_rolled_up_column_is_desktops_error():
    # a column grouped only inside ROLLUPADDISSUBTOTAL isn't a group-by column for NONVISUAL: Power BI Desktop 2.157
    # (2026-12-07, pivot-studio #405, leftovers-405-review.json rv_nv_total)
    with pytest.raises(DAXEvaluationError) as e:
        _run('EVALUATE SUMMARIZECOLUMNS(ROLLUPADDISSUBTOTAL(Opp[Rank], "s"), NONVISUAL(TREATAS({1}, Opp[Rank])), '
             '"t", SUM(Opp[Rank]))')
    assert "NONVISUAL function cannot be applied on non group-by columns." in str(e.value)


def test_nonvisual_on_a_grouped_column_still_filters_and_a_filter_table_is_checked_too():
    assert _value('EVALUATE SUMMARIZECOLUMNS(Opp[Rank], NONVISUAL(TREATAS({1}, Opp[Rank])), '
                  '"t", SUM(Opp[Rank]))') == [[1, 1]]
    with pytest.raises(DAXEvaluationError) as e:
        _run('EVALUATE SUMMARIZECOLUMNS(Opp[Name], NONVISUAL(FILTER(VALUES(Opp[Rank]), Opp[Rank] = 1)), '
             '"t", SUM(Opp[Rank]))')
    assert e.value.message.endswith("NONVISUAL function cannot be applied on non group-by columns.")


# The outside review's cases (2026-12-07): valid DAX the rules must not refuse, and refusals they must reach.
# Not measured on Desktop.

@pytest.mark.parametrize("text, want", [
    # a bare [Name] of the iterated table, not Opp[Name] (Text): in a VAR and as MEDIANX's expression
    ('EVALUATE ROW("v", SUMX(ADDCOLUMNS(VALUES(Opp[Rank]), "Name", 5), VAR v = [Name] RETURN IF(v = 5, 1, 0)))',
     [[3]]),
    ('EVALUATE ROW("v", MEDIANX(SELECTCOLUMNS(Opp, "Name", Opp[Rank]), [Name]))', [[2]]),
    # a table name with a dot in it is not refused, and its filter applies (pivot-studio #405; Desktop's answer on its
    # own model is in tests/test_dax_dotted_names.py)
    ("EVALUATE SUMMARIZECOLUMNS('dbo.T'[K], NONVISUAL(FILTER(VALUES('dbo.T'[K]), 'dbo.T'[K] = \"a\")), "
     "\"n\", COUNTROWS('dbo.T'))", [["a", 1]]),
])
def test_review_cases_valid_dax_still_answers(text, want):
    assert _value(text) == want


@pytest.mark.parametrize("text, message", [
    ('EVALUATE ROW("v", VAR v = "a" RETURN IF(FALSE(), 1 IN {v}, FALSE()))',
     "Function 'CONTAINSROW' does not support comparing values of type Text with values of type Integer."),
    ('EVALUATE ROW("v", MEDIANX([Total], Opp[Name]))',
     "The MEDIANX function expects a table expression for argument '1', but a string or numeric expression was used."),
    ('EVALUATE ROW("v", MEDIANX(BLANK(), Opp[Rank]))',
     "The MEDIANX function expects a table expression for argument '1', but a string or numeric expression was used."),
])
def test_review_cases_refused(text, message):
    with pytest.raises(DAXEvaluationError) as e:
        _run(text)
    assert message in e.value.message
