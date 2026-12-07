"""GROUPBY with a column named as one of its group columns (pivot-studio #360): Opp[Name] and [Name] side by
side; Opp[Name] reads the group column, a bare [Name] over the table is Desktop's ambiguity error; SUMMARIZE and
ADDCOLUMNS refuse such a name. Every expected value is Power BI Desktop 2.157's, measured on the NUC 2026-12-07 over
loopback ADOMD on this model (pivot-studio python/tests/fixtures/dax-desktop/groupby-360.json,
tools/oracle/dax_probes_405.py CASES_360; generated from it). An
error's "Query (l, c)" position is left out: run-time error positions aren't held. Rows compare as Desktop sent
them when the query has ORDER BY, else as a multiset."""
import json

import pytest

from pbix_mcp import server as S
from pbix_mcp.builder import PBIXBuilder

DESKTOP = json.loads(r"""{
 "gb_result": [
  "EVALUATE GROUPBY(Opp, Opp[Name], \"Name\", SUMX(CURRENTGROUP(), Opp[Rank])) ORDER BY Opp[Name]",
  {
   "columns": [
    "Opp[Name]",
    "[Name]"
   ],
   "rows": [
    [
     "a",
     4
    ],
    [
     "b",
     2
    ]
   ]
  }
 ],
 "gb_select_name": [
  "EVALUATE SELECTCOLUMNS(GROUPBY(Opp, Opp[Name], \"Name\", SUMX(CURRENTGROUP(), Opp[Rank])), \"x\", [Name]) ORDER BY [x]",
  {
   "error": "The ambiguous column reference [Name] can't be resolved."
  }
 ],
 "gb_select_col": [
  "EVALUATE SELECTCOLUMNS(GROUPBY(Opp, Opp[Name], \"Name\", SUMX(CURRENTGROUP(), Opp[Rank])), \"x\", Opp[Name]) ORDER BY [x]",
  {
   "columns": [
    "[x]"
   ],
   "rows": [
    [
     "a"
    ],
    [
     "b"
    ]
   ]
  }
 ],
 "gb_addcol_name": [
  "EVALUATE ADDCOLUMNS(GROUPBY(Opp, Opp[Name], \"Name\", SUMX(CURRENTGROUP(), Opp[Rank])), \"y\", [Name] & \"!\") ORDER BY Opp[Name]",
  {
   "error": "The ambiguous column reference [Name] can't be resolved."
  }
 ],
 "gb_filter_name": [
  "EVALUATE FILTER(GROUPBY(Opp, Opp[Name], \"Name\", SUMX(CURRENTGROUP(), Opp[Rank])), [Name] = 4)",
  {
   "error": "The ambiguous column reference [Name] can't be resolved."
  }
 ],
 "gb_filter_col": [
  "EVALUATE FILTER(GROUPBY(Opp, Opp[Name], \"Name\", SUMX(CURRENTGROUP(), Opp[Rank])), Opp[Name] = \"b\")",
  {
   "columns": [
    "Opp[Name]",
    "[Name]"
   ],
   "rows": [
    [
     "b",
     2
    ]
   ]
  }
 ],
 "gb_sumx_name": [
  "EVALUATE ROW(\"v\", SUMX(GROUPBY(Opp, Opp[Name], \"Name\", SUMX(CURRENTGROUP(), Opp[Rank])), [Name]))",
  {
   "error": "The ambiguous column reference [Name] can't be resolved."
  }
 ],
 "gb_countrows": [
  "EVALUATE ROW(\"v\", COUNTROWS(GROUPBY(Opp, Opp[Name], \"Name\", SUMX(CURRENTGROUP(), Opp[Rank]))))",
  {
   "columns": [
    "[v]"
   ],
   "rows": [
    [
     2
    ]
   ]
  }
 ],
 "gb_tocsv": [
  "EVALUATE ROW(\"v\", TOCSV(GROUPBY(Opp, Opp[Name], \"Name\", SUMX(CURRENTGROUP(), Opp[Rank]))))",
  {
   "columns": [
    "[v]"
   ],
   "rows": [
    [
     "'Opp'[Name],[Name]\na,4\nb,2"
    ]
   ]
  }
 ],
 "gb_lower": [
  "EVALUATE GROUPBY(Opp, Opp[Name], \"name\", SUMX(CURRENTGROUP(), Opp[Rank])) ORDER BY Opp[Name]",
  {
   "columns": [
    "Opp[Name]",
    "[name]"
   ],
   "rows": [
    [
     "a",
     4
    ],
    [
     "b",
     2
    ]
   ]
  }
 ],
 "gb_two_groups": [
  "EVALUATE GROUPBY(Opp, Opp[Name], Opp[Flag], \"Flag\", SUMX(CURRENTGROUP(), Opp[Rank])) ORDER BY Opp[Name]",
  {
   "columns": [
    "Opp[Name]",
    "Opp[Flag]",
    "[Flag]"
   ],
   "rows": [
    [
     "a",
     true,
     4
    ],
    [
     "b",
     false,
     2
    ]
   ]
  }
 ],
 "summarize_same": [
  "EVALUATE SUMMARIZE(Opp, Opp[Name], \"Name\", SUM(Opp[Rank])) ORDER BY Opp[Name]",
  {
   "error": "Function 'SUMMARIZE' cannot add column [Name] since it already exists."
  }
 ],
 "addcolumns_same": [
  "EVALUATE ADDCOLUMNS(VALUES(Opp[Name]), \"Name\", 1) ORDER BY Opp[Name]",
  {
   "error": "Function 'ADDCOLUMNS' cannot add column [Name] since it already exists."
  }
 ]
}""")

# the fresh review's open points, put to Desktop 2.157 (2026-12-07, pivot-studio review-360.json, CASES_360R): a name
# in another case is the same name, a bare [Name] over the GROUPBY is ambiguous in a GROUPBY over it and in ORDER BY;
# FORMAT's culture as a number is its text, BLANK no culture, "x" alone the name error; Thai's numbers; Scientific
DESKTOP.update(json.loads(r"""{
 "rv_gb_upper": [
  "EVALUATE GROUPBY(Opp, Opp[Name], \"NAME\", SUMX(CURRENTGROUP(), Opp[Rank]))",
  {
   "columns": [
    "Opp[Name]",
    "[NAME]"
   ],
   "rows": [
    [
     "a",
     4
    ],
    [
     "b",
     2
    ]
   ]
  }
 ],
 "rv_gb_upper_ref": [
  "EVALUATE SELECTCOLUMNS(GROUPBY(Opp, Opp[Name], \"NAME\", SUMX(CURRENTGROUP(), Opp[Rank])), \"x\", [NAME])",
  {
   "error": "The ambiguous column reference [NAME] can't be resolved."
  }
 ],
 "rv_gb_nested": [
  "EVALUATE GROUPBY(GROUPBY(Opp, Opp[Name], \"Name\", SUMX(CURRENTGROUP(), Opp[Rank])), [Name])",
  {
   "error": "The ambiguous column reference [Name] can't be resolved."
  }
 ],
 "rv_gb_order": [
  "EVALUATE GROUPBY(Opp, Opp[Name], \"Name\", SUMX(CURRENTGROUP(), Opp[Rank])) ORDER BY [Name]",
  {
   "error": "The ambiguous column reference [Name] can't be resolved."
  }
 ],
 "rv_fmt_lcid_num": [
  "EVALUATE ROW(\"v\", FORMAT(DATE(2026,1,6), \"Long Date\", 1031))",
  {
   "error": "The locale name specified in FORMAT is not supported because 'The parameter is incorrect.'."
  }
 ],
 "rv_fmt_blank": [
  "EVALUATE ROW(\"v\", FORMAT(DATE(2026,1,6), \"Long Date\", BLANK()))",
  {
   "columns": [
    "[v]"
   ],
   "rows": [
    [
     "Tuesday, January 6, 2026"
    ]
   ]
  }
 ],
 "rv_fmt_x": [
  "EVALUATE ROW(\"v\", FORMAT(DATE(2026,1,6), \"Long Date\", \"x\"))",
  {
   "error": "The locale name specified in FORMAT is not supported because 'The parameter is incorrect.'."
  }
 ],
 "rv_fmt_th_num": [
  "EVALUATE ROW(\"v\", FORMAT(-1234.5, \"Currency\", \"th-TH\"))",
  {
   "columns": [
    "[v]"
   ],
   "rows": [
    [
     "-฿1,234.50"
    ]
   ]
  }
 ],
 "rv_fmt_sci_e": [
  "EVALUATE ROW(\"v\", FORMAT(1234.5, \"0.00e-00\", \"en-US\"))",
  {
   "columns": [
    "[v]"
   ],
   "rows": [
    [
     "1.23e03"
    ]
   ]
  }
 ],
 "rv_fmt_sci_two": [
  "EVALUATE ROW(\"v\", FORMAT(-1234.5, \"0.00E+00;(0.00E+00)\", \"en-US\"))",
  {
   "columns": [
    "[v]"
   ],
   "rows": [
    [
     "(1.23E+03)"
    ]
   ]
  }
 ],
 "rv_fmt_sci_dot": [
  "EVALUATE ROW(\"v\", FORMAT(1000, \"0.##E+00\", \"en-US\"))",
  {
   "columns": [
    "[v]"
   ],
   "rows": [
    [
     "1.E+03"
    ]
   ]
  }
 ]
}"""))


@pytest.fixture(scope="module")
def alias(tmp_path_factory):
    b = PBIXBuilder("g360")
    cols = [("Rank", "Int64"), ("Name", "String"), ("Flag", "Boolean"), ("When", "DateTime"), ("Probability", "Double")]
    rows = [(1, "a", True, "2026-01-05T00:00:00", 0.1), (2, "b", False, "2026-01-06T00:00:00", 0.2),
            (3, "a", True, "2026-01-07T00:00:00", 0.3)]
    b.add_table("Opp", [{"name": c, "data_type": t} for c, t in cols],
                rows=[{c: v for (c, _), v in zip(cols, r)} for r in rows])
    b.add_page("Page 1")
    path = tmp_path_factory.mktemp("g360") / "g360.pbix"
    path.write_bytes(b.build())
    S.pbix_open(str(path), alias="g360")
    return "g360"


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
