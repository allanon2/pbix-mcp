"""Filters on a table or column whose name holds a dot (pivot-studio #405): the engine keys a filter as
"table.column", and 'dbo.T'[K] is "dbo.T.K". Every value here is Power BI Desktop 2.157's, measured on the NUC
2026-12-07 over loopback ADOMD on this model (pivot-studio python/tests/fixtures/dax-desktop/leftovers-405.json); the
tables have no relationship, so 'dbo' (the clash) is left out of the model the plain cases run on."""
import json

import pytest

from pbix_mcp import server as S
from pbix_mcp.builder import PBIXBuilder


def _build(path, clash: bool):
    b = PBIXBuilder("dots")
    b.add_table("dbo.T", [{"name": "K", "data_type": "String"}, {"name": "K.x", "data_type": "String"},
                          {"name": "V", "data_type": "Int64"}],
                rows=[{"K": "a", "K.x": "p", "V": 1}, {"K": "b", "K.x": "q", "V": 2}, {"K": "a", "K.x": "p", "V": 3}])
    if clash:
        b.add_table("dbo", [{"name": "T.K", "data_type": "String"}, {"name": "V", "data_type": "Int64"}],
                    rows=[{"T.K": "a", "V": 10}, {"T.K": "b", "V": 20}, {"T.K": "c", "V": 30}, {"T.K": "a", "V": 40}])
    b.add_page("Page 1")
    path.write_bytes(b.build())
    return str(path)


@pytest.fixture(scope="module")
def aliases(tmp_path_factory):
    d = tmp_path_factory.mktemp("dots")
    S.pbix_open(_build(d / "plain.pbix", False), alias="dots_plain")
    S.pbix_open(_build(d / "clash.pbix", True), alias="dots_clash")
    return "dots_plain", "dots_clash"


def _q(alias, dax):
    r = S.pbix_execute_query(alias, dax)
    d = json.loads(r) if isinstance(r, str) else r
    if not d.get("success"):
        return d.get("message", "")
    t = d["data"]["tables"][0]
    rows = [[int(x) if isinstance(x, float) and x.is_integer() else x for x in row] for row in t["rows"]]
    return [c["name"] for c in t["columns"]], sorted(rows, key=str)


DESKTOP = {
    "filter": ("EVALUATE SUMMARIZECOLUMNS('dbo.T'[K], FILTER(VALUES('dbo.T'[K]), 'dbo.T'[K] = \"a\"), "
               "\"n\", COUNTROWS('dbo.T'))", (["dbo.T[K]", "[n]"], [["a", 2]])),
    "filter_nv": ("EVALUATE SUMMARIZECOLUMNS('dbo.T'[K], NONVISUAL(FILTER(VALUES('dbo.T'[K]), 'dbo.T'[K] = \"a\")), "
                  "\"n\", COUNTROWS('dbo.T'))", (["dbo.T[K]", "[n]"], [["a", 2]])),
    "treatas": ("EVALUATE SUMMARIZECOLUMNS('dbo.T'[K], TREATAS({\"a\"}, 'dbo.T'[K]), \"n\", COUNTROWS('dbo.T'))",
                (["dbo.T[K]", "[n]"], [["a", 2]])),
    "calculate": ("EVALUATE ROW(\"n\", CALCULATE(COUNTROWS('dbo.T'), 'dbo.T'[K] = \"a\"), "
                  "\"v\", CALCULATE(SUM('dbo.T'[V]), 'dbo.T'[K] = \"a\"))", (["[n]", "[v]"], [[2, 4]])),
    "column": ("EVALUATE SUMMARIZECOLUMNS('dbo.T'[K.x], FILTER(VALUES('dbo.T'[K.x]), 'dbo.T'[K.x] = \"p\"), "
               "\"n\", COUNTROWS('dbo.T'))", (["dbo.T[K.x]", "[n]"], [["p", 2]])),
    "column_calc": ("EVALUATE ROW(\"n\", CALCULATE(COUNTROWS('dbo.T'), 'dbo.T'[K.x] = \"p\"))", (["[n]"], [[2]])),
    "summarize": ("EVALUATE CALCULATETABLE(SUMMARIZE('dbo.T', 'dbo.T'[K], \"n\", COUNTROWS('dbo.T')), "
                  "'dbo.T'[V] > 1)", (["dbo.T[K]", "[n]"], [["a", 1], ["b", 1]])),
}


@pytest.mark.parametrize("name", sorted(DESKTOP))
def test_a_dotted_name_filters_as_desktop(aliases, name):
    dax, want = DESKTOP[name]
    assert _q(aliases[0], dax) == want


def test_a_key_two_columns_share_is_refused_not_guessed(aliases):
    # Desktop answers [['a', 2, 3]] here; the "table.column" key can't tell 'dbo.T'[K] from 'dbo'[T.K], so ours
    # says so rather than filter one of them
    got = _q(aliases[1], "EVALUATE SUMMARIZECOLUMNS('dbo'[T.K], FILTER(VALUES('dbo'[T.K]), 'dbo'[T.K] = \"a\"), "
                         "\"n\", COUNTROWS('dbo'), \"m\", COUNTROWS('dbo.T'))")
    assert isinstance(got, str) and "can't be told apart" in got


def test_key_partition_resolves_against_the_model():
    from pbix_mcp.dax.engine import key_partition, key_split, key_table
    tables = {"dbo.T": {"columns": ["K", "K.x"]}, "Opp": {"columns": ["Name"]}}
    assert key_partition("dbo.T.K", tables) == ("dbo.T", ".", "K")
    assert key_partition("dbo.T.K.x", tables) == ("dbo.T", ".", "K.x")
    assert key_partition("DBO.t.k", tables) == ("DBO.t", ".", "k")          # names are case-insensitive
    assert key_partition("Opp.Name", tables) == ("Opp", ".", "Name")
    assert key_partition("x.y.z", tables) == ("x", ".", "y.z")               # no model table: the first dot
    assert key_split("Opp", tables) == ["Opp"] and key_table("dbo.T.K.x", tables) == "dbo.T"
