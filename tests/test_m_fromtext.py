"""Date.FromText, DateTime.FromText and Time.FromText (pivot-studio #381): the parts no Desktop probe can reach.

Desktop's answers for the rest are pivot-studio's m-desktop fixtures (v_fromtext_*, v_time_from_text); the parse
itself is checked against .NET Framework's DateTime.TryParseExact on the NUC (41,682 comparisons, 2026-12-04)."""
import datetime as dt
from zoneinfo import ZoneInfo

from pbix_mcp.m.evaluate import evaluate

NEW_YORK = ZoneInfo("America/New_York")


def test_a_utc_time_past_the_range_takes_the_wall_times_offset():
    # AdjustTimeZoneToLocal: when the UTC time (wall less offset) passes DateTime.MaxValue, the zone's offset of the
    # wall time is added to it instead of converting; the NUC's zone (+10/+11) can never bring such a time back into
    # range, so this branch is pinned from .NET Framework's rule: 10000-01-01T01:00Z less 5 hours
    v = evaluate('DateTime.FromText("9999-12-31 22:00 -03:00", [Format = "yyyy-MM-dd HH:mm K"])', time_zone=NEW_YORK)
    assert v == dt.datetime(9999, 12, 31, 20, 0)
