"""An empty NONVISUAL or plain filter, and roll-ups as a query's result (pivot-studio #405). Every expected value
is Power BI Desktop 2.157's, measured on the NUC 2026-12-07 over loopback ADOMD on this model (pivot-studio
python/tests/fixtures/dax-desktop/leftovers-405.json and
leftovers-405-review.json, tools/oracle/dax_probes_405.py; generated from it). An
error's "Query (l, c)" position is left out: run-time error positions aren't held. Rows compare as Desktop sent
them when the query has ORDER BY, else as a multiset."""
import json

import pytest

from pbix_mcp import server as S
from pbix_mcp.builder import PBIXBuilder

DESKTOP = json.loads(r"""{
 "nv_empty_ungrouped": [
  "EVALUATE SUMMARIZECOLUMNS(Opp[Name], NONVISUAL(FILTER(VALUES(Opp[Rank]), Opp[Rank] > 5)), \"t\", SUM(Opp[Rank]))",
  {
   "error": "NONVISUAL function cannot be applied on non group-by columns."
  }
 ],
 "nv_false_ungrouped": [
  "EVALUATE SUMMARIZECOLUMNS(Opp[Name], NONVISUAL(FILTER(ALL(Opp[Rank]), FALSE())), \"t\", SUM(Opp[Rank]))",
  {
   "error": "NONVISUAL function cannot be applied on non group-by columns."
  }
 ],
 "nv_empty_grouped": [
  "EVALUATE SUMMARIZECOLUMNS(Opp[Name], NONVISUAL(FILTER(VALUES(Opp[Name]), Opp[Name] = \"z\")), \"t\", SUM(Opp[Rank]))",
  {
   "columns": [
    "Opp[Name]",
    "[t]"
   ],
   "rows": []
  }
 ],
 "nv_nonempty_grouped": [
  "EVALUATE SUMMARIZECOLUMNS(Opp[Name], NONVISUAL(FILTER(VALUES(Opp[Name]), Opp[Name] = \"a\")), \"t\", SUM(Opp[Rank]))",
  {
   "columns": [
    "Opp[Name]",
    "[t]"
   ],
   "rows": [
    [
     "a",
     4
    ]
   ]
  }
 ],
 "filter_empty_ungrouped": [
  "EVALUATE SUMMARIZECOLUMNS(Opp[Name], FILTER(VALUES(Opp[Rank]), Opp[Rank] > 5), \"t\", SUM(Opp[Rank]))",
  {
   "columns": [
    "Opp[Name]",
    "[t]"
   ],
   "rows": []
  }
 ],
 "ru_addsub": [
  "EVALUATE SUMMARIZECOLUMNS(ROLLUPADDISSUBTOTAL(Opp[Rank], \"s\"), \"t\", SUM(Opp[Rank]))",
  {
   "columns": [
    "Opp[Rank]",
    "[s]",
    "[t]"
   ],
   "rows": [
    [
     1,
     false,
     1
    ],
    [
     2,
     false,
     2
    ],
    [
     3,
     false,
     3
    ],
    [
     null,
     true,
     6
    ]
   ]
  }
 ],
 "ru_addsub_ordered": [
  "EVALUATE SUMMARIZECOLUMNS(ROLLUPADDISSUBTOTAL(Opp[Rank], \"s\"), \"t\", SUM(Opp[Rank])) ORDER BY [s], Opp[Rank]",
  {
   "columns": [
    "Opp[Rank]",
    "[s]",
    "[t]"
   ],
   "rows": [
    [
     1,
     false,
     1
    ],
    [
     2,
     false,
     2
    ],
    [
     3,
     false,
     3
    ],
    [
     null,
     true,
     6
    ]
   ]
  }
 ],
 "ru_addsub_two": [
  "EVALUATE SUMMARIZECOLUMNS(ROLLUPADDISSUBTOTAL(Opp[Name], \"s1\", Opp[Flag], \"s2\"), \"t\", SUM(Opp[Rank])) ORDER BY [s1], Opp[Name], [s2], Opp[Flag]",
  {
   "columns": [
    "Opp[Name]",
    "Opp[Flag]",
    "[s1]",
    "[s2]",
    "[t]"
   ],
   "rows": [
    [
     "a",
     true,
     false,
     false,
     4
    ],
    [
     "a",
     null,
     false,
     true,
     4
    ],
    [
     "b",
     false,
     false,
     false,
     2
    ],
    [
     "b",
     null,
     false,
     true,
     2
    ],
    [
     null,
     null,
     true,
     true,
     6
    ]
   ]
  }
 ],
 "ru_addsub_group": [
  "EVALUATE SUMMARIZECOLUMNS(ROLLUPADDISSUBTOTAL(ROLLUPGROUP(Opp[Name], Opp[Flag]), \"s\"), \"t\", SUM(Opp[Rank])) ORDER BY [s], Opp[Name], Opp[Flag]",
  {
   "columns": [
    "Opp[Name]",
    "Opp[Flag]",
    "[s]",
    "[t]"
   ],
   "rows": [
    [
     "a",
     true,
     false,
     4
    ],
    [
     "b",
     false,
     false,
     2
    ],
    [
     null,
     null,
     true,
     6
    ]
   ]
  }
 ],
 "ru_group_alone": [
  "EVALUATE SUMMARIZECOLUMNS(ROLLUPGROUP(Opp[Name], Opp[Flag]), \"t\", SUM(Opp[Rank])) ORDER BY Opp[Name], Opp[Flag]",
  {
   "error": "ROLLUPGROUP function can only be used in the ROLLUP function."
  }
 ],
 "ru_addsub_count": [
  "EVALUATE ROW(\"n\", COUNTROWS(SUMMARIZECOLUMNS(ROLLUPADDISSUBTOTAL(Opp[Rank], \"s\"), \"t\", SUM(Opp[Rank]))))",
  {
   "columns": [
    "[n]"
   ],
   "rows": [
    [
     4
    ]
   ]
  }
 ],
 "ru_summarize": [
  "EVALUATE SUMMARIZE(Opp, ROLLUP(Opp[Name]), \"t\", SUM(Opp[Rank]), \"st\", ISSUBTOTAL(Opp[Name])) ORDER BY Opp[Name]",
  {
   "columns": [
    "Opp[Name]",
    "[t]",
    "[st]"
   ],
   "rows": [
    [
     null,
     6,
     true
    ],
    [
     "a",
     4,
     false
    ],
    [
     "b",
     2,
     false
    ]
   ]
  }
 ],
 "ru_summarize_two": [
  "EVALUATE SUMMARIZE(Opp, Opp[Name], ROLLUP(Opp[Flag]), \"t\", SUM(Opp[Rank]), \"sf\", ISSUBTOTAL(Opp[Flag])) ORDER BY Opp[Name], Opp[Flag]",
  {
   "columns": [
    "Opp[Name]",
    "Opp[Flag]",
    "[t]",
    "[sf]"
   ],
   "rows": [
    [
     "a",
     null,
     4,
     true
    ],
    [
     "a",
     true,
     4,
     false
    ],
    [
     "b",
     null,
     2,
     true
    ],
    [
     "b",
     false,
     2,
     false
    ]
   ]
  }
 ],
 "ru_summarize_group": [
  "EVALUATE SUMMARIZE(Opp, ROLLUP(ROLLUPGROUP(Opp[Name], Opp[Flag])), \"t\", SUM(Opp[Rank]), \"sn\", ISSUBTOTAL(Opp[Name])) ORDER BY Opp[Name], Opp[Flag]",
  {
   "columns": [
    "Opp[Name]",
    "Opp[Flag]",
    "[t]",
    "[sn]"
   ],
   "rows": [
    [
     null,
     null,
     6,
     true
    ],
    [
     "a",
     true,
     4,
     false
    ],
    [
     "b",
     false,
     2,
     false
    ]
   ]
  }
 ],
 "rv_two_addsub": [
  "EVALUATE SUMMARIZECOLUMNS(ROLLUPADDISSUBTOTAL(Opp[Name], \"sn\"), ROLLUPADDISSUBTOTAL(Opp[Flag], \"sf\"), \"t\", SUM(Opp[Rank])) ORDER BY [sn], Opp[Name], [sf], Opp[Flag]",
  {
   "columns": [
    "Opp[Name]",
    "Opp[Flag]",
    "[sn]",
    "[sf]",
    "[t]"
   ],
   "rows": [
    [
     "a",
     true,
     false,
     false,
     4
    ],
    [
     "a",
     null,
     false,
     true,
     4
    ],
    [
     "b",
     false,
     false,
     false,
     2
    ],
    [
     "b",
     null,
     false,
     true,
     2
    ],
    [
     null,
     false,
     true,
     false,
     2
    ],
    [
     null,
     true,
     true,
     false,
     4
    ],
    [
     null,
     null,
     true,
     true,
     6
    ]
   ]
  }
 ],
 "rv_nv_total": [
  "EVALUATE SUMMARIZECOLUMNS(ROLLUPADDISSUBTOTAL(Opp[Rank], \"s\"), NONVISUAL(TREATAS({1}, Opp[Rank])), \"t\", SUM(Opp[Rank])) ORDER BY [s], Opp[Rank]",
  {
   "error": "NONVISUAL function cannot be applied on non group-by columns."
  }
 ],
 "rv_filter_total": [
  "EVALUATE SUMMARIZECOLUMNS(ROLLUPADDISSUBTOTAL(Opp[Rank], \"s\"), TREATAS({1, 2}, Opp[Rank]), \"t\", SUM(Opp[Rank])) ORDER BY [s], Opp[Rank]",
  {
   "columns": [
    "Opp[Rank]",
    "[s]",
    "[t]"
   ],
   "rows": [
    [
     1,
     false,
     1
    ],
    [
     2,
     false,
     2
    ],
    [
     null,
     true,
     3
    ]
   ]
  }
 ],
 "rv_calctable_const": [
  "EVALUATE CALCULATETABLE(ROW(\"n\", 1), FILTER(VALUES(Opp[Rank]), FALSE()))",
  {
   "columns": [
    "[n]"
   ],
   "rows": [
    [
     1
    ]
   ]
  }
 ],
 "rv_calc_const": [
  "EVALUATE ROW(\"v\", CALCULATE(1, FILTER(VALUES(Opp[Rank]), FALSE())), \"c\", CALCULATE(COUNTROWS(Opp), FILTER(VALUES(Opp[Rank]), FALSE())))",
  {
   "columns": [
    "[v]",
    "[c]"
   ],
   "rows": [
    [
     1,
     null
    ]
   ]
  }
 ],
 "rv_col_after_addsub": [
  "EVALUATE SUMMARIZECOLUMNS(ROLLUPADDISSUBTOTAL(Opp[Name], \"s\"), Opp[Flag], \"t\", SUM(Opp[Rank])) ORDER BY [s], Opp[Name], Opp[Flag]",
  {
   "columns": [
    "Opp[Name]",
    "Opp[Flag]",
    "[s]",
    "[t]"
   ],
   "rows": [
    [
     "a",
     true,
     false,
     4
    ],
    [
     "b",
     false,
     false,
     2
    ],
    [
     null,
     false,
     true,
     2
    ],
    [
     null,
     true,
     true,
     4
    ]
   ]
  }
 ],
 "rv_col_after_rollup": [
  "EVALUATE SUMMARIZE(Opp, Opp[Name], ROLLUP(Opp[Flag]), Opp[Rank], \"t\", SUM(Opp[Rank])) ORDER BY Opp[Name], Opp[Flag], Opp[Rank]",
  {
   "columns": [
    "Opp[Name]",
    "Opp[Flag]",
    "Opp[Rank]",
    "[t]"
   ],
   "rows": [
    [
     "a",
     null,
     1,
     1
    ],
    [
     "a",
     null,
     3,
     3
    ],
    [
     "a",
     true,
     1,
     1
    ],
    [
     "a",
     true,
     3,
     3
    ],
    [
     "b",
     null,
     2,
     2
    ],
    [
     "b",
     false,
     2,
     2
    ]
   ]
  }
 ],
 "rv_rollup_over_filter": [
  "EVALUATE SUMMARIZE(FILTER(Opp, Opp[Rank] > 1), ROLLUP(Opp[Name]), \"t\", SUM(Opp[Rank])) ORDER BY Opp[Name]",
  {
   "columns": [
    "Opp[Name]",
    "[t]"
   ],
   "rows": [
    [
     null,
     5
    ],
    [
     "a",
     3
    ],
    [
     "b",
     2
    ]
   ]
  }
 ],
 "rv_issubtotal_row": [
  "EVALUATE ROW(\"x\", ISSUBTOTAL(Opp[Name]))",
  {
   "error": "A single value for column 'Name' in table 'Opp' cannot be determined. This can happen when a measure or function formula refers to a column that contains many values without specifying an aggregation such as min, max, count, or sum to get a single result."
  }
 ],
 "rv_issubtotal_sumcols": [
  "EVALUATE SUMMARIZECOLUMNS(ROLLUPADDISSUBTOTAL(Opp[Name], \"s\"), \"q\", ISSUBTOTAL(Opp[Name])) ORDER BY [s], Opp[Name]",
  {
   "error": "A single value for column 'Name' in table 'Opp' cannot be determined. This can happen when a measure or function formula refers to a column that contains many values without specifying an aggregation such as min, max, count, or sum to get a single result."
  }
 ],
 "rv_issubtotal_plain": [
  "EVALUATE SUMMARIZE(Opp, Opp[Name], \"q\", ISSUBTOTAL(Opp[Name])) ORDER BY Opp[Name]",
  {
   "columns": [
    "Opp[Name]",
    "[q]"
   ],
   "rows": [
    [
     "a",
     false
    ],
    [
     "b",
     false
    ]
   ]
  }
 ],
 "rv_noexpr_empty": [
  "EVALUATE SUMMARIZECOLUMNS(ROLLUPADDISSUBTOTAL(Opp[Name], \"s\"), FILTER(VALUES(Opp[Rank]), Opp[Rank] > 5))",
  {
   "columns": [
    "Opp[Name]",
    "[s]"
   ],
   "rows": [
    [
     null,
     true
    ]
   ]
  }
 ],
 "rv_noexpr_filter": [
  "EVALUATE SUMMARIZECOLUMNS(ROLLUPADDISSUBTOTAL(Opp[Name], \"s\"), TREATAS({1}, Opp[Rank])) ORDER BY [s], Opp[Name]",
  {
   "columns": [
    "Opp[Name]",
    "[s]"
   ],
   "rows": [
    [
     "a",
     false
    ],
    [
     null,
     true
    ]
   ]
  }
 ]
}""")


@pytest.fixture(scope="module")
def alias(tmp_path_factory):
    b = PBIXBuilder("p405")
    cols = [("Rank", "Int64"), ("Name", "String"), ("Flag", "Boolean"), ("When", "DateTime"), ("Probability", "Double")]
    rows = [(1, "a", True, "2026-01-05T00:00:00", 0.1), (2, "b", False, "2026-01-06T00:00:00", 0.2),
            (3, "a", True, "2026-01-07T00:00:00", 0.3)]
    b.add_table("Opp", [{"name": c, "data_type": t} for c, t in cols],
                rows=[{c: v for (c, _), v in zip(cols, r)} for r in rows])
    b.add_page("Page 1")
    path = tmp_path_factory.mktemp("p405") / "p405.pbix"
    path.write_bytes(b.build())
    S.pbix_open(str(path), alias="p405")
    return "p405"


def _norm(v):
    return int(v) if isinstance(v, float) and v.is_integer() else v


@pytest.mark.parametrize("name", sorted(DESKTOP))
def test_as_desktop_answers(alias, name):
    dax, want = DESKTOP[name]
    r = S.pbix_execute_query(alias, dax)
    got = json.loads(r) if isinstance(r, str) else r
    if "error" in want:
        assert not got.get("success") and got["message"].endswith(want["error"]), got.get("message")
        return
    assert got.get("success"), got.get("message")
    t = got["data"]["tables"][0]
    assert [c["name"] for c in t["columns"]] == want["columns"]
    rows = [[_norm(x) for x in row] for row in t["rows"]]
    if "ORDER BY" in dax:
        assert rows == want["rows"]
    else:
        assert sorted(rows, key=str) == sorted(want["rows"], key=str)


def _ask(alias, dax):
    r = S.pbix_execute_query(alias, dax)
    return json.loads(r) if isinstance(r, str) else r


def test_review_cases_answer(alias):
    # an inner SUMMARIZE without ROLLUP rolls nothing up: its ISSUBTOTAL is FALSE on the outer total row too
    got = _ask(alias, 'EVALUATE SUMMARIZE(Opp, ROLLUP(Opp[Name]), "x", COUNTROWS(FILTER(SUMMARIZE(Opp, Opp[Flag], '
                      '"q", ISSUBTOTAL(Opp[Name])), [q])))')
    assert sorted(got["data"]["tables"][0]["rows"], key=str) == [["a", None], ["b", None], [None, None]]
    # nor does an inner SUMMARIZECOLUMNS: its ISSUBTOTAL reads the column, Desktop's single-value error (review)
    got = _ask(alias, 'EVALUATE SUMMARIZE(Opp, ROLLUP(Opp[Name]), "x", COUNTROWS(FILTER(SUMMARIZECOLUMNS(Opp[Flag], '
                      '"q", ISSUBTOTAL(Opp[Name])), [q])))')
    assert not got.get("success") and "single value for column 'Name'" in got["message"]
    # an empty table in ROW is BLANK (the engine's measured rule, _scalarize), CALCULATETABLE's included
    got = _ask(alias, 'EVALUATE ROW("s", CALCULATETABLE(VALUES(Opp[Name]), FILTER(VALUES(Opp[Rank]), '
                      'Opp[Rank] > 9)))')
    assert got["data"]["tables"][0]["rows"] == [[None]]
    # no expression: the grand total is still a row (Desktop's 4 over 3 groups, tests/test_dax_conformance.py)
    got = _ask(alias, 'EVALUATE SUMMARIZECOLUMNS(ROLLUPADDISSUBTOTAL(Opp[Name], "T"))')
    assert sorted(got["data"]["tables"][0]["rows"], key=str) == [["a", False], ["b", False], [None, True]]
