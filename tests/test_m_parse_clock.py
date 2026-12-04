"""#387: the typed-load date parse (library.to_date -> _parse_datetime -> dtparse.try_parse) reads "now" from the
engine's clock and zone, not the host's: a date text without a year takes GetDefaultYear's year, which is the
year of DateTime.Now on the engine's machine. The clock is injected (``now_utc``, ``time_zone``) as the other
clock tests do, at an instant whose year differs between UTC and +10:00."""
import datetime as dt

from pbix_mcp.m import evaluate

# 2001-12-31 20:00 UTC is 2002-01-01 06:00 at +10:00: both years differ from the host's.
NOW = dt.datetime(2001, 12, 31, 20, 0, tzinfo=dt.timezone.utc)
PLUS10 = dt.timezone(dt.timedelta(hours=10))


def test_date_from_default_year_is_the_engines():
    assert evaluate('Date.From("March 5", "en-US")', now_utc=NOW, time_zone=dt.timezone.utc) == dt.date(2001, 3, 5)


def test_date_from_default_year_follows_the_engines_zone():
    assert evaluate('Date.From("March 5", "en-US")', now_utc=NOW, time_zone=PLUS10) == dt.date(2002, 3, 5)


def test_date_from_text_default_year_is_the_engines():
    assert evaluate('Date.FromText("March 5", "en-US")', now_utc=NOW, time_zone=PLUS10) == dt.date(2002, 3, 5)


def test_transform_column_types_default_year_is_the_engines():
    m = ('let t = Table.TransformColumnTypes(#table({"a"}, {{"March 5"}}), {{"a", type date}}, "en-US") '
         'in t{0}[a]')
    assert evaluate(m, now_utc=NOW, time_zone=PLUS10) == dt.date(2002, 3, 5)
