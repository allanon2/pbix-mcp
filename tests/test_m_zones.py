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


def test_a_zone_windows_cant_name_is_kept():
    import zoneinfo
    with open(zoneinfo.TZPATH[0] + "/Australia/Sydney", "rb") as f:
        unnamed = ZoneInfo.from_file(f)
    assert Z.windows_zone(unnamed) is unnamed
    assert Z.windows_zone(ZoneInfo("Australia/Sydney")) == Z.WindowsZone("AUS Eastern Standard Time")


def test_astimezone_round_trips():
    z = Z.WindowsZone("Pacific Standard Time")
    for h in range(0, 48):
        utc = dt.datetime(2024, 11, 3, 0, 0, tzinfo=dt.timezone.utc) + dt.timedelta(minutes=30 * h)
        local = utc.astimezone(z)
        assert local.utcoffset().total_seconds() * 10_000_000 == z.offset_of_utc(z.ticks_of(utc.replace(tzinfo=None)))
        assert (local.replace(tzinfo=None) - local.utcoffset()) == utc.replace(tzinfo=None)
