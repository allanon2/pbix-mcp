"""Date.From's text steps W13 (the exact step on the culture's long and short date patterns) and W14 (.NET's lenient
parse, a missing year being the machine clock's year) against .NET Framework 4 itself, measured on Windows on
2026-12-01: 15,558 texts x {en-US, en-AU} hit ParseExact's edges (one or two digits, exact widths, white space,
names, two-digit years) and TryParse's fallback (no year, no day, times). One case per (culture, text shape with its
digit-run lengths, both outcomes), every exact success, every text whose year came from the clock, and one in twelve
of the rest (2,572) are pinned in ``fixtures/m_dateparse_netfx4.jsonl``; the whole set matched with no exception. The expected values are .NET's own output, never the fork's."""
import datetime as dt
import json
import pathlib

import pytest

from pbix_mcp.m import dtparse
from pbix_mcp.m.library import _try_parse_exact
from pbix_mcp.m.ticks import MDateTime

FIXTURE = pathlib.Path(__file__).parent / "fixtures" / "m_dateparse_netfx4.jsonl"


def _load() -> tuple[dict, list[dict]]:
    lines = FIXTURE.read_text(encoding="utf-8").splitlines()
    return json.loads(lines[0]), [json.loads(x) for x in lines[1:]]


META, ROWS = _load()


def _net(v):
    if v is None:
        return None
    whole, _, frac = v.partition(".")
    wall = MDateTime.from_py(dt.datetime.strptime(whole, "%Y-%m-%dT%H:%M:%S"))
    return MDateTime(wall.ticks + int(frac[:7].ljust(7, "0")))       # every one of .NET's 7 digits (#407, TK32)


NOW = _net(META["now"]).to_py()     # the Windows machine's clock when it parsed: a missing year or date comes from it (W14)


def test_the_cultures_data_is_windows():
    for name, long_date, short_date, am, pm, sep, max_year in META["patterns"]:
        c = dtparse.CULTURE_DATA[name]
        assert [c.long_date, c.short_date, c.am, c.pm, c.time_sep, c.two_digit_year_max] == \
            [long_date, short_date, am, pm, sep, int(max_year)]


def test_w13_the_exact_step():
    wrong = []
    for r in ROWS:
        ours = _try_parse_exact(r["text"], r["culture"])
        ours = MDateTime.of(ours) if ours else None
        if ours != _net(r["exact"]):
            wrong.append((r["culture"], r["text"], ours, r["exact"]))
    assert sum(1 for r in ROWS if r["exact"]) > 300      # the sample holds every exact success
    assert wrong == []


def test_w14_the_lenient_parse(monkeypatch):
    monkeypatch.setattr(dtparse, "_now", lambda: NOW)
    wrong = []
    for r in ROWS:
        try:
            ours = dtparse.try_parse(r["text"], r["culture"])
        except dtparse.Unsupported as e:
            ours = f"Unsupported: {e}"
        if ours != _net(r["parse"]):
            wrong.append((r["culture"], r["text"], ours, r["parse"]))
    assert sum(1 for r in ROWS if r["parse"] and r["parse"][:4] == META["now"][:4]) > 40   # the clock's year
    assert wrong == []


@pytest.mark.parametrize("culture, text, expected", [
    ("en-US", "March 15", dt.datetime(2026, 3, 15)), ("en-AU", "15 March", dt.datetime(2026, 3, 15)),
    ("en-US", "10:00", dt.datetime(2026, 12, 1, 10, 0)),
])
def test_w14_a_missing_year_or_date_is_the_clocks(monkeypatch, culture, text, expected):
    # .NET's measured answers with the Windows clock at 2026-12-01 (see the fixture's "now")
    monkeypatch.setattr(dtparse, "_now", lambda: NOW)
    assert dtparse.try_parse(text, culture) == MDateTime.from_py(expected)
