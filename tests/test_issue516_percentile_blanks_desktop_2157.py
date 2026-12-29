"""A BLANK row in MEDIANX / PERCENTILEX and a k outside the range, as Power BI
Desktop 2.157 answers them (EVALUATE over its loopback connection, 2026-12-29;
pivot-studio #516, #477). MEDIAN and PERCENTILE of a column skip a BLANK."""
from __future__ import annotations

import json

import pytest

from pbix_mcp import server as S
from pbix_mcp.builder import PBIXBuilder
from pbix_mcp.dax.engine import _interpolated

INC = "The percentile value should be in the range 0..1, inclusive."
EXC = "The percentile value should be in the range 1/(N+1)..N/(N+1) inclusive, where N is the number of data values."


def over(values: str, fn: str, *k: str) -> str:
    return f'{fn}(SELECTCOLUMNS({{ {values} }}, "v", [Value]), [v]{"".join(", " + x for x in k)})'


def near(n: int, blank: int) -> str:
    return f'SELECTCOLUMNS(GENERATESERIES(0, {n}), "v", IF([Value] = {blank}, BLANK(), [Value] - {blank}))'


SEVENTEEN = 'SELECTCOLUMNS(GENERATESERIES(1, 17), "v", [Value] * 1.1 + 0.3)'
INTS, NEG, DBL = "4, BLANK(), 10, 20, 31", "-5, BLANK(), 10, 20", "-5.5, BLANK(), 10.25, 20.5, 31.75, BLANK()"
MONEY = "CURRENCY(-5), BLANK(), CURRENCY(10), CURRENCY(20)"
NOTHING = "IF(TRUE(), BLANK(), 1), IF(TRUE(), BLANK(), 1)"
FOUR = "4, 10, 20, 31"
M, PI, PE = "MEDIANX", "PERCENTILEX.INC", "PERCENTILEX.EXC"
NONE = 'FILTER(SELECTCOLUMNS({ 4, 10 }, "v", [Value]), [v] > 99)'

CASES = {
    # a BLANK row is a 0
    "ints_median": (over(INTS, M), 10), "ints_inc25": (over(INTS, PI, "0.25"), 4), "ints_inc90": (over(INTS, PI, "0.9"), 26.6),
    "ints_exc30": (over(INTS, PE, "0.3"), 3.2), "ints_exc70": (over(INTS, PE, "0.7"), 22.2),
    "neg_median": (over(NEG, M), 5), "neg_inc25": (over(NEG, PI, "0.25"), -1.25), "neg_exc30": (over(NEG, PE, "0.3"), -2.5),
    "dbl_median": (over(DBL, M), 5.125), "dbl_inc90": (over(DBL, PI, "0.9"), 26.125), "dbl_exc70": (over(DBL, PE, "0.7"), 19.475),
    "money_median": (over(MONEY, M), 5), "money_inc25": (over(MONEY, PI, "0.25"), -1.25), "money_exc30": (over(MONEY, PE, "0.3"), -2.5),
    "one_median": (over("7, BLANK()", M), 3.5),
    # the other iterators still skip it
    "ints_average": (over(INTS, "AVERAGEX"), 16.25), "ints_min": (over(INTS, "MINX"), 4), "ints_stdev": (over(INTS, "STDEVX.P"), 10.256095748383007),
    # on a BLANK, or between two: BLANK
    "between_two_inc": (over(DBL, PI, "0.25"), None), "between_two_exc": (over(DBL, PE, "0.3"), None),
    "on_one": (over("-5, BLANK(), 10", M), None), "on_one_inc": (over("-5, BLANK(), 10", PI, "0.5"), None),
    "on_one_exc": (over("-5, BLANK(), 10", PE, "0.5"), None),
    "on_one_double": (over("-5.5, BLANK(), 10.25", M), None),
    "on_one_money": (over("CURRENCY(-5), BLANK(), CURRENCY(10)", M), None),
    "lowest": (over("BLANK(), 4, 10", PI, "0"), None), "highest": (over("7, BLANK()", PI, "1"), 7),
    "all": (over(NOTHING, M), None), "all_inc": (over(NOTHING, PI, "0.5"), None), "all_exc": (over(NOTHING, PE, "0.5"), None),
    # beside a real 0: the table's order
    "tie_blank_first": (over("-5, BLANK(), 0, 10, -7", M), None), "tie_zero_first": (over("-5, 0, BLANK(), 10, -7", M), 0),
    "tie_low_blank_first": (over("-5, BLANK(), 0, 10, 20", M), 0), "tie_low_zero_first": (over("-5, 0, BLANK(), 10, 20", M), None),
    "tie_even": (over("-5, BLANK(), 0, 10, 20, -7", M), 0),
    # a column's functions skip it
    "col_median": ("MEDIAN(T[v])", 15), "col_inc25": ("PERCENTILE.INC(T[v], 0.25)", 8.5), "col_exc30": ("PERCENTILE.EXC(T[v], 0.3)", 7),
    "col_medianx": ("MEDIANX(T, T[v])", 10), "col_incx25": ("PERCENTILEX.INC(T, T[v], 0.25)", 4),
    # a rank a rounding, or less than 1e-6, from the BLANK's is on it
    **{f"near_{n}_{k}": (f'PERCENTILEX.INC({near(n, b)}, [v], {k})', None) for n, b, k in ((25, 7, "0.28"), (100, 29, "0.29"), (100, 57, "0.57"), (20, 5, "0.25"))},
    "near_exc_99": (f'PERCENTILEX.EXC({near(98, 57)}, [v], 0.58)', None), "near_exc_24": (f'PERCENTILEX.EXC({near(23, 6)}, [v], 0.28)', None),
    "snap_inc_10": (f'ISBLANK(PERCENTILEX.INC({near(10, 5)}, [v], 0.5 + 1E-7))', True), "no_snap_inc_10": (f'ISBLANK(PERCENTILEX.INC({near(10, 5)}, [v], 0.5 - 1E-7))', False),
    "snap_inc_100": (f'ISBLANK(PERCENTILEX.INC({near(100, 50)}, [v], 0.5 - 1E-8))', True), "no_snap_inc_100": (f'ISBLANK(PERCENTILEX.INC({near(100, 50)}, [v], 0.5 + 1E-8))', False),
    "snap_exc_10": (f'ISBLANK(PERCENTILEX.EXC({near(10, 5)}, [v], 0.5 + 1E-8))', True), "no_snap_exc_10": (f'ISBLANK(PERCENTILEX.EXC({near(10, 5)}, [v], 0.5 + 1E-7))', False),
    # fresh points
    "digits_inc_0.07": (f'PERCENTILEX.INC({SEVENTEEN}, [v], 0.07)', 2.632),
    "digits_inc_0.29": (f'PERCENTILEX.INC({SEVENTEEN}, [v], 0.29)', 6.504),
    "digits_inc_0.58": (f'PERCENTILEX.INC({SEVENTEEN}, [v], 0.58)', 11.608),
    "digits_inc_0.94": (f'PERCENTILEX.INC({SEVENTEEN}, [v], 0.94)', 17.944000000000003),
    "digits_exc_0.07": (f'PERCENTILEX.EXC({SEVENTEEN}, [v], 0.07)', 1.6860000000000004),
    "digits_exc_0.29": (f'PERCENTILEX.EXC({SEVENTEEN}, [v], 0.29)', 6.042),
    "digits_exc_0.58": (f'PERCENTILEX.EXC({SEVENTEEN}, [v], 0.58)', 11.784),
    "digits_exc_0.94": (f'PERCENTILEX.EXC({SEVENTEEN}, [v], 0.94)', 18.912000000000003),
    # k
    "inc_below": (over(FOUR, PI, "-0.1"), INC), "inc_above": (over(FOUR, PI, "1.5"), INC), "inc_0": (over(FOUR, PI, "0"), 4), "inc_1": (over(FOUR, PI, "1"), 31),
    "exc_0": (over(FOUR, PE, "0"), EXC), "exc_below": (over(FOUR, PE, "0.1"), EXC), "exc_first": (over(FOUR, PE, "0.2"), 4),
    "exc_last": (over(FOUR, PE, "0.8"), 31), "exc_above": (over(FOUR, PE, "0.9"), EXC),
    "exc_n_counts_blanks": (over("7, BLANK(), BLANK()", PE, "0.7"), 5.6), "exc_all_blank": (over(NOTHING, PE, "0.3"), EXC),
    "col_inc_above": ("PERCENTILE.INC(T[v], 1.5)", INC), "col_exc_below": ("PERCENTILE.EXC(T[v], 0.1)", EXC),
    "k_table": ("PERCENTILE.INC(T[v], VALUES(T[v]))", "A table of multiple values was supplied where a single value was expected."),   # no BLANK K
    "k_blank": (over(FOUR, PI, "BLANK()"), 4),
    "empty_inc": (f"PERCENTILEX.INC({NONE}, [v], 1.5)", None), "empty_exc": (f"PERCENTILEX.EXC({NONE}, [v], 1.5)", None),
    "col_iferror_inc": ("IFERROR(PERCENTILE.INC(T[v], 1.5), -1)", INC), "col_iferror_exc": ("IFERROR(PERCENTILE.EXC(T[v], 0.1), -1)", EXC),
    "iferror": (f'IFERROR({over(FOUR, PE, "0.1")}, -1)', EXC),
}


def test_a_position_on_a_row_gives_that_row_as_it_is():
    """Not measured, reasoned: no arithmetic where the position is a row's own."""
    big = 2 ** 53 + 1
    for values, pos, want in (([None, big, big + 2], 1.0, big), ([None, 1, float("inf")], 1.0, 1), ([None, big], 1.0, big)):
        got = _interpolated(values, pos)
        assert got == want and type(got) is int


@pytest.fixture(scope="module")
def alias(tmp_path_factory):
    b = PBIXBuilder("b516")
    b.add_table("T", [{"name": "v", "data_type": "Int64"}], rows=[{"v": v} for v in (4, None, 10, 20, 31)])
    for k, (dax, _want) in CASES.items():
        b.add_measure("T", k, dax)
    b.add_page("Page 1")
    path = tmp_path_factory.mktemp("b516") / "b516.pbix"
    b.save(str(path))
    assert json.loads(S.pbix_open(str(path), "t516"))["success"]
    yield "t516"
    S.pbix_close("t516")


@pytest.mark.parametrize("name", list(CASES))
def test_answers_as_desktop_2157(alias, name):
    want = CASES[name][1]
    r = json.loads(S.pbix_evaluate_dax(alias, name, apply_default_filters=False))["results"][0]
    if isinstance(want, str):
        assert r.get("status") == "error" and want in r["error_message"], r
        return
    assert r.get("status") != "error", r
    got = r.get("value")
    assert got is None if want is None else got is not None and float(got) == pytest.approx(float(want), abs=1e-9), r
