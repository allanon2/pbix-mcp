"""Windows' zone rules (pivot-studio #380): the engine zone's offset as .NET Framework's TimeZoneInfo gives it.

zone_offsets.tsv holds .NET Framework 4.8's own answers from the NUC (GetUtcOffset of an unspecified wall time, and of a
UTC time), picked from a 162,666-case differential (all equal) as the cases its planted bugs flip, plus a sample."""
import datetime as dt
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from pbix_mcp.m import evaluate
from pbix_mcp.m import zones as Z
from pbix_mcp.m._zone_rules_data import IANA_TO_WINDOWS, WINDOWS_ZONES

FIXTURE = Path(__file__).parent / "fixtures" / "zone_offsets.tsv"


def _cases():
    for line in FIXTURE.read_text().splitlines():
        if line and not line.startswith("#"):
            zid, kind, t, want = line.split("\t")
            yield zid, kind, int(t), int(want)


def test_the_offsets_are_dotnet_frameworks():
    cases = list(_cases())
    assert len(cases) > 1000
    bad = [(zid, kind, t, want, got) for zid, kind, t, want in cases
           if (got := (Z.WindowsZone(zid).offset_of_wall(t) if kind == "W" else Z.WindowsZone(zid).offset_of_utc(t)))
           != want]
    assert not bad, bad[:5]


def test_the_data_holds_together():
    assert len(WINDOWS_ZONES) == 144 and sum(len(r) for _, r in WINDOWS_ZONES.values()) == 640
    assert set(IANA_TO_WINDOWS.values()) <= set(WINDOWS_ZONES)
    assert IANA_TO_WINDOWS["Australia/Sydney"] == "AUS Eastern Standard Time"


def test_the_engine_zone_is_windows_own():
    sydney = ZoneInfo("Australia/Sydney")
    # Windows' earliest rule applies to every earlier date (HL53, measured 2026-12-02): daylight time in January
    assert evaluate("DateTimeZone.ToText(DateTimeZone.From(#datetime(1899,12,30,0,0,0)))", time_zone=sydney) == \
        "12/30/1899 12:00:00 AM +11:00"
    assert evaluate("DateTimeZone.ToText(DateTimeZone.From(#datetime(1950,7,1,0,0,0)))", time_zone=sydney) == \
        "7/1/1950 12:00:00 AM +10:00"
    assert evaluate("DateTimeZone.ToText(DateTimeZone.ToLocal(#datetimezone(1950,1,1,0,0,0,0,0)))", time_zone=sydney) \
        == "1/1/1950 11:00:00 AM +11:00"


def test_date_from_reads_a_datetimezone_in_windows_zone():
    # the review of pin .21: Date.From took the tz database's +10:00 for 1950; Windows' rules give +11:00, as ToLocal
    sydney = ZoneInfo("Australia/Sydney")
    assert evaluate("Date.From(#datetimezone(1950,1,1,13,30,0,0,0))", time_zone=sydney) == dt.date(1950, 1, 2)


def test_the_repeated_hour_keeps_the_true_offset():
    # HL81: ToLocal keeps the instant's own offset in the repeated hour; From of the wall time takes the standard one
    sydney = ZoneInfo("Australia/Sydney")
    assert evaluate("DateTimeZone.ToText(DateTimeZone.ToLocal(#datetimezone(2024,4,6,15,30,0,0,0)))",
                    time_zone=sydney) == "4/7/2024 2:30:00 AM +11:00"
    assert evaluate("DateTimeZone.ToText(DateTimeZone.ToLocal(#datetimezone(2024,4,6,16,30,0,0,0)))",
                    time_zone=sydney) == "4/7/2024 2:30:00 AM +10:00"
    assert evaluate("DateTimeZone.ToText(DateTimeZone.From(#datetime(2024,4,7,2,30,0)))", time_zone=sydney) == \
        "4/7/2024 2:30:00 AM +10:00"
    assert evaluate("DateTimeZone.ToText(DateTimeZone.From(#datetime(2024,10,6,2,30,0)))", time_zone=sydney) == \
        "10/6/2024 2:30:00 AM +10:00"                    # the skipped hour: standard (NoThrowOnInvalidTime)


@pytest.mark.parametrize("zone", [dt.timezone(dt.timedelta(hours=5)), dt.timezone.utc])
def test_a_fixed_zone_is_kept(zone):
    assert Z.windows_zone(zone) is zone


def unnamed_zone(key: str) -> ZoneInfo:
    """A tz database zone read from its file, so it has no key: from the system's tz path, else the tzdata package."""
    import importlib.resources
    import zoneinfo
    for d in zoneinfo.TZPATH:
        p = Path(d) / key
        if p.is_file():
            with open(p, "rb") as f:
                return ZoneInfo.from_file(f)
    try:
        with importlib.resources.files("tzdata.zoneinfo").joinpath(key).open("rb") as f:
            return ZoneInfo.from_file(f)
    except (ModuleNotFoundError, FileNotFoundError):
        pytest.skip(f"no tz file for {key}")


def test_a_zone_windows_cant_name_is_kept():
    unnamed = unnamed_zone("Australia/Sydney")
    assert Z.windows_zone(unnamed) is unnamed
    assert Z.windows_zone(ZoneInfo("Australia/Sydney")) == Z.WindowsZone("AUS Eastern Standard Time")


def test_astimezone_round_trips():
    z = Z.WindowsZone("Pacific Standard Time")
    for h in range(0, 48):
        utc = dt.datetime(2024, 11, 3, 0, 0, tzinfo=dt.timezone.utc) + dt.timedelta(minutes=30 * h)
        local = utc.astimezone(z)
        assert local.utcoffset().total_seconds() * 10_000_000 == z.offset_of_utc(z.ticks_of(utc.replace(tzinfo=None)))
        assert (local.replace(tzinfo=None) - local.utcoffset()) == utc.replace(tzinfo=None)


def test_every_rule_edge_round_trips():
    # the review of pin .21: a UTC instant whose wall time is under a rule with another base offset (no daylight
    # delta) kept the wall time's offset; ToLocal keeps the instant's own (HL81), so it must round-trip
    hour = dt.timedelta(hours=1)
    bad = []
    for zid in WINDOWS_ZONES:
        z = Z.WindowsZone(zid)
        for r in z._rules:
            for edge in (r.start, r.end + Z.TICKS_PER_DAY):
                if not Z.TICKS_PER_DAY * 400 < edge < Z._MAX_TICKS - Z.TICKS_PER_DAY * 400:
                    continue
                base = dt.datetime(1, 1, 1) + dt.timedelta(microseconds=edge // 10)
                for k in range(-30, 31):
                    utc = (base + k * hour).replace(tzinfo=dt.timezone.utc)
                    local = utc.astimezone(z)
                    if local.replace(tzinfo=None) - local.utcoffset() != utc.replace(tzinfo=None):
                        bad.append((zid, utc))
    assert not bad, bad[:5]
