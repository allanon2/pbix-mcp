"""Date.FromText, DateTime.FromText and Time.FromText (pivot-studio #381): the parts no Desktop probe can reach.

Desktop's answers for the rest are pivot-studio's m-desktop fixtures (v_fromtext_*, v_time_from_text); the parse
itself is checked against .NET Framework's DateTime.TryParseExact on the NUC (41,682 comparisons, 2026-12-04)."""
import datetime as dt
from zoneinfo import ZoneInfo

from pbix_mcp.m.evaluate import evaluate
from tests.tick_values import ticked  # #407: expected values as M's tick types

NEW_YORK = ZoneInfo("America/New_York")


def test_a_utc_time_past_the_range_takes_the_wall_times_offset():
    # AdjustTimeZoneToLocal: when the UTC time (wall less offset) passes DateTime.MaxValue, the zone's offset of the
    # wall time is added to it instead of converting; the NUC's zone (+10/+11) can never bring such a time back into
    # range, so this branch is pinned from .NET Framework's rule: 10000-01-01T01:00Z less 5 hours
    v = evaluate('DateTime.FromText("9999-12-31 22:00 -03:00", [Format = "yyyy-MM-dd HH:mm K"])', time_zone=NEW_YORK)
    assert v == ticked(dt.datetime(9999, 12, 31, 20, 0))


def test_timespan_min_value_text():
    # TryTimeToTicks sums in Int64, which wraps; a negative parse negates the wrapped sum, so TimeSpan.MinValue's text
    # parses and one tick more does not (Desktop 2.157, pivot-studio v_duration_min; the fork keeps microseconds)
    import pytest

    from pbix_mcp.m.conversions import duration_try_parse
    from pbix_mcp.m.values import MError
    assert duration_try_parse("-10675199.02:48:05.4775808") == -(2 ** 63)
    assert duration_try_parse("10675199.02:48:05.4775807") == 2 ** 63 - 1
    assert duration_try_parse("-10675199.02:48:05.4775809") is None
    assert duration_try_parse("10675199.02:48:05.4775808") is None
    with pytest.raises(MError):
        evaluate('Duration.From("-10675199.02:48:05.4775809")')


def test_an_iso_text_keeps_net_frameworks_trailing_character_quirk():
    # ParseTimeZone leaves the index on the character after the offset and ParseISO8601's GetNext steps past it, so
    # one trailing character after a numeric offset is accepted (measured: DateTimeOffset.TryParse on .NET Framework
    # 4.8, 2026-12-04; the outside review took it for a port defect)
    from pbix_mcp.m import dtparse
    plus2 = 2 * 60 * 600_000_000
    for text, ok in (("2024-01-01T10:00:00+02:00x", True), ("2024-01-01T10:00:00+02:00xy", False),
                     ("2024-01-01T10:00:00+02x", True), ("2024-01-01T10:00:00+0200x", True),
                     ("2024-01-01T10:00:00Zx", False), ("2024-01-01T10:00:00+02:00 x", False),
                     ("2024-01-01T10:00:00+02:00#", True), ("2024-01-01T10:00:00+02:00", True)):
        got = dtparse.try_parse_offset(text, "en-US")
        assert (got == (ticked(dt.datetime(2024, 1, 1, 10)), plus2)) if ok else got is None, text


def test_a_local_time_before_the_range_fails_in_a_negative_zone():
    # AdjustTimeZoneToLocal adds the zone's offset in ticks: 0001-01-01T10:00Z at -12:00 is before DateTime.MinValue,
    # Format_DateOutOfRange, so the parse fails (the outside review's overflow)
    import pytest

    from pbix_mcp.m.values import MError
    with pytest.raises(MError) as e:
        evaluate('DateTime.FromText("0001-01-02 00:00 +14:00", [Format = "yyyy-MM-dd HH:mm K"])',
                 time_zone=dt.timezone(dt.timedelta(hours=-12)))
    assert e.value.reason == "DataFormat.Error"


def test_a_lenient_parse_with_no_date_takes_the_engine_clock_and_zone():
    # GetDateTimeNow is the machine's: the evaluation's instant in the engine zone, not the host's (outside review)
    now = dt.datetime(2026, 6, 30, 20, 0, tzinfo=dt.timezone.utc)          # 1 July in Sydney, 30 June in New York
    assert evaluate('DateTime.From("10:00")', time_zone=NEW_YORK, now_utc=now) == ticked(dt.datetime(2026, 6, 30, 10))
    assert evaluate('DateTime.From("10:00")', time_zone=ZoneInfo("Australia/Sydney"), now_utc=now) == \
        ticked(dt.datetime(2026, 7, 1, 10))
    v = evaluate('DateTimeZone.FromText("10:00 +00:00")', time_zone=NEW_YORK,
                 now_utc=dt.datetime(2026, 6, 30, 23, 30, tzinfo=dt.timezone.utc))
    assert v.clock == ticked(dt.datetime(2026, 6, 30, 10))            # UTC now plus the offset: 30 June


def test_tk32_a_parsed_fraction_keeps_every_tick():
    # ParseFraction's Math.Round(fraction * TicksPerSecond) is added as ticks: all 7 digits stay (#407, TK32, from code)
    from pbix_mcp.m import dtparse
    from pbix_mcp.m.ticks import MDateTime
    got = dtparse.try_parse("1/2/2024 10:00:00.1234567", "en-US")
    assert got == MDateTime(MDateTime.from_py(dt.datetime(2024, 1, 2, 10)).ticks + 1_234_567)
    wall, off = dtparse.try_parse_offset("1/2/2024 10:00:00.0000001 +02:00", "en-US")
    assert (wall.ticks % 10_000_000, off) == (1, 2 * 60 * 600_000_000)
