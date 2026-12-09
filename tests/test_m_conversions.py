"""The From family and Table.TransformColumnTypes' conversions (pivot-studio #105, #383), pinned to the rules of
``audit-m-conversions.md`` (CV1-CV64, Desktop 2.157's engine). Each test names its rule; the values are the code's
(cited in the audit) or measured where the audit says so. Each fails on the base pin (0.9.154+pivotstudio.13)."""
from __future__ import annotations

import datetime as dt
import math
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest

from pbix_mcp.m import CellError, Function, MError, MType, Refusal, evaluate
from pbix_mcp.m.values import DoubleDecimal
from tests.tick_values import ticked  # #407: expected values as M's tick types

SYDNEY = ZoneInfo("Australia/Sydney")
C5 = ("DataFormat.Error", "The specified culture is not supported.")


def ev(m: str):
    return evaluate(m, time_zone=SYDNEY)


def err(m: str) -> MError:
    with pytest.raises(MError) as e:
        ev(m)
    return e.value


def refusal(m: str) -> Refusal:
    with pytest.raises(Refusal) as e:
        ev(m)
    return e.value


def text(m: str) -> str:
    return ev(f"Text.From({m})")


def tct(rows: str, cols: str, pairs: str, extra: str = "") -> list:
    t = ev(f"Table.TransformColumnTypes(#table({cols}, {{{rows}}}), {pairs}{extra})")
    return [[(c.error.reason, c.error.message) if isinstance(c, CellError) else c for c in r] for r in t.rows]


# --- the frame ------------------------------------------------------------------------------------------------------

def test_cv1_culture_and_rounding_mode_are_converted_at_the_call():
    assert err('Number.From(1, 5)').message == "We cannot convert the value 5 to type Text."
    assert err('Int64.From(1, null, "x")').message == 'We cannot convert the value "x" to type Number.'
    assert err('Int64.From(null, null, "x")').message == 'We cannot convert the value "x" to type Number.'


def test_cv1_logical_and_duration_take_one_argument():
    assert err('Logical.From("true", "en-US")').message == "2 arguments were passed to a function which expects 1."
    assert err('Duration.From(1, "en-US")').message == "2 arguments were passed to a function which expects 1."
    assert err('Number.From(1, "en-US", 0)').message == \
        "3 arguments were passed to a function which expects between 1 and 2."


def test_cv2_the_number_family_reads_the_culture_for_text_only():
    assert ev('Number.From(1, "xx-bogus")') == 1
    assert ev('Int64.From(2.5, "xx-bogus")') == 2
    assert ev('Currency.From(true, "xx-bogus")') == 1
    assert ev('Number.From("  ", "xx-bogus")') is None
    e = err('Number.From("12", "xx-bogus")')
    assert (e.reason, e.message) == C5
    e = err('Number.From("null", "xx-bogus")')
    assert (e.reason, e.message) == C5


def test_cv2_datetime_and_time_read_it_first_for_every_kind():
    for m in ('DateTime.From(null, "xx-bogus")', 'Time.From(null, "xx-bogus")',
              'DateTime.From(#datetime(2024,1,1,0,0,0), "xx-bogus")'):
        e = err(m)
        assert (e.reason, e.message) == C5, m


def test_cv2_logical_duration_and_binary_never_read_one():
    assert tct("{true, 1.5, null}", '{"a", "b", "c"}',
               '{{"a", type logical}, {"b", type duration}, {"c", type binary}}', ', "xx-bogus"') == \
        ticked([[True, dt.timedelta(days=1, hours=12), None]])


def test_cv3_the_blank_tests():
    for m in ('Number.From("  ")', 'Number.From(" null ")', 'Number.From(" NULL ")', 'Logical.From("  ")',
              'Logical.From("null")', 'Duration.From("null")', 'Duration.From("  ")', 'DateTime.From("  ")',
              'DateTime.From("null")', 'Time.From(" null ")'):
        assert ev(m) is None, m
    assert ev('Binary.From("")') == b""
    assert ev('Binary.From("  ")') == b""


def test_cv4_declared_returns():
    from pbix_mcp.m.covid_lists import DECLARED_RETURNS
    n = lambda f=None: MType("number", True, facet=f)  # noqa: E731
    assert DECLARED_RETURNS["Number.From"] == n()
    assert DECLARED_RETURNS["Int8.From"] == n("Int8.Type")
    assert DECLARED_RETURNS["Byte.From"] == n("Byte.Type")
    assert DECLARED_RETURNS["Single.From"] == n("Single.Type")
    assert DECLARED_RETURNS["Currency.From"] == n("Currency.Type")
    assert DECLARED_RETURNS["Percentage.From"] == n("Percentage.Type")
    assert DECLARED_RETURNS["Time.From"] == MType("time", True)
    assert DECLARED_RETURNS["Duration.FromText"] == MType("duration", True)
    assert DECLARED_RETURNS["Logical.FromText"] == MType("logical", True)
    assert DECLARED_RETURNS["Binary.From"] == MType("binary", True)


def test_cv1_rounding_modes_and_the_number_types_are_registered():
    assert [ev(f"RoundingMode.{m}") for m in ("Up", "Down", "AwayFromZero", "TowardZero", "ToEven")] == [0, 1, 2, 3, 4]
    assert ev("Byte.Type") == MType("number", facet="Byte.Type")
    assert [ev(f"{t}.Type") for t in ("Int16", "Single", "Double", "Decimal")] == \
        [MType("number", facet=f"{t}.Type") for t in ("Int16", "Single", "Double", "Decimal")]


# --- Number.From --------------------------------------------------------------------------------------------------

def test_cv7_cv8_numbers_and_logicals():
    v = ev('Number.From(9007199254740993)')
    assert isinstance(v, DoubleDecimal) and v.decimal == Decimal("9007199254740993")
    assert [ev("Number.From(true)"), ev("Number.From(false)")] == [1, 0]


def test_cv9_dates_and_the_year_check():
    assert ev("Number.From(#date(2024,1,1))") == 45292
    assert ev("Number.From(#datetime(2024,1,1,12,0,0))") == 45292.5
    e = err("Number.From(#date(99,12,31))")
    assert (e.reason, e.message, e.detail) == (
        "Expression.Error", "The Date operation failed because the resulting value falls outside the range of allowed "
                            "values.", dt.date(99, 12, 31))


def test_cv10_whole_milliseconds_and_negative_days():
    assert ev("Number.From(#datetime(2024,1,1,12,0,0.0009))") == 45292.5
    assert ev("Number.From(#datetime(1899,12,29,6,0,0))") == -1.25
    assert ev("Number.From(#datetime(1899,12,30,0,0,0.0015))") == 1 / 86_400_000


def test_cv11_a_datetimezone_is_the_engine_zones_wall_time():
    assert ev("Number.From(#datetimezone(2024,1,1,0,0,0,0,0))") == 45292.458333333336


def test_cv12_cv13_times_and_durations_are_days():
    assert ev("Number.From(#time(6,0,0))") == 0.25
    assert ev("Number.From(#duration(1,12,0,0))") == 1.5
    assert ev("Number.From(#duration(-1,0,0,0))") == -1


def test_cv15_other_kinds():
    e = err("Number.From({1})")
    assert (e.reason, e.message) == ("DataFormat.Error", "We couldn't convert to Number.")


def test_cv17_the_25_character_trim():
    assert ev('Number.From(Character.FromNumber(160) & "12" & Character.FromNumber(12288))') == 12
    e = err('Number.From(Character.FromNumber(28) & "5")')       # U+001C isn't .NET white space
    assert e.reason == "DataFormat.Error"


def test_cv19_the_small_decimal():
    assert ev('Number.From("5.")') == 5
    assert ev('Number.From("0.1")') == 0.1
    assert ev('Number.From("-.5")') == -0.5


def test_cv20_percent_both_ends_as_a_decimal():
    for m, want in (('"%5"', "0.05"), ('"- 5%"', "-0.05"), ('"5 %"', "0.05"), ('"10%"', "0.1")):
        v = ev(f"Number.From({m})")
        assert isinstance(v, DoubleDecimal) and v.decimal == Decimal(want), m
    for m in ('"5%%"', '"(5%)"', '"- 5"'):
        assert err(f"Number.From({m})").reason == "DataFormat.Error", m
    assert text('Number.From("33.3333333333333333%")') == "0.333333333333333333"
    for m in ('"1e300%"', '"1e400%"'):
        e = err(f"Number.From({m})")
        assert (e.reason, e.message) == ("Expression.Error", "The number is out of range of a decimal value."), m


def test_cv21_cv22_the_hard_parse():
    assert ev('Number.From("1e400")') == math.inf and ev('Number.From("-1e400")') == -math.inf
    assert math.isnan(ev('Number.From("NaN")'))
    assert ev('Number.From("∞")') == math.inf and ev('Number.From("-∞")') == -math.inf
    assert err('Number.From("Infinity")').reason == "DataFormat.Error"
    assert ev('Number.From("1,23")') == 123
    assert ev('Number.From("$5")') == 5 and ev('Number.From("(5)")') == -5 and ev('Number.From("5-")') == -5
    assert ev('Number.From("-$ 5")') == -5
    assert text('Number.From("12345678901234567")') == "12345678901234567"


def test_cv23_the_error_and_its_detail():
    e = err('Number.From("abc")')
    assert (e.reason, e.message, e.detail) == ("DataFormat.Error", "We couldn't convert to Number.", "abc")


# --- the integers -------------------------------------------------------------------------------------------------

def test_cv25_number_from_first():
    assert ev("Int64.From(true)") == 1
    assert ev("Int64.From(#date(2024,1,1))") == 45292
    assert ev('Int64.From("10%")') == 0
    assert ev("Int64.From(null, null, 99)") is None


def test_cv26_the_rounding_mode_by_number_value():
    assert ev("Int64.From(2.5, null, 4.0)") == 2
    e = err("Int64.From(1, null, 99)")
    assert e.message == ("The value for a 'RoundingMode.Type' enumeration was not one of the allowed values: "
                         "'RoundingMode.Up, RoundingMode.Down, RoundingMode.AwayFromZero, RoundingMode.TowardZero, "
                         "RoundingMode.ToEven'.")
    assert e.detail == 99


def test_cv27_the_mode_only_breaks_ties():
    cases = {"2.5": 2, "3.5": 4, "-2.5": -2, "2.5, null, RoundingMode.AwayFromZero": 3,
             "2.5, null, RoundingMode.TowardZero": 2, "-2.5, null, RoundingMode.Up": -2,
             "-2.5, null, RoundingMode.Down": -3, "2.4, null, RoundingMode.Up": 2, "2.6, null, RoundingMode.Down": 3,
             "-2.5, null, RoundingMode.AwayFromZero": -3, "-2.5, null, RoundingMode.TowardZero": -2}
    assert {k: ev(f"Int64.From({k})") for k in cases} == cases


def test_cv27_fifteen_digits_make_a_tie():
    assert ev("Int64.From(3.5 - 4e-16)") == 4
    assert ev("Int64.From(4503599627370495 + 0.5)") == 4503599627370500
    assert ev("Int64.From(3.4999999999999996)") == 3            # a DoubleDecimal literal (N4): its exact decimal


def test_cv28_cv29_ranges_and_messages():
    def e(m):
        x = err(m)
        return x.reason, x.message
    b64 = ("Expression.Error", "The number is out of range of a 64 bit integer value.")
    assert e("Int64.From(#nan)") == b64 and e("Int64.From(#infinity)") == b64 and e("Int64.From(1e19)") == b64
    assert e("Byte.From(1e20)") == b64
    assert e("Int32.From(2147483647.5)") == ("Expression.Error", "The number is out of range of a 32 bit integer value.")
    assert e("Int16.From(32767.5)") == ("Expression.Error", "The number is out of range of a 16 bit integer value.")
    assert e("Byte.From(-0.6)") == ("Expression.Error", "The number is out of range of a byte value.")
    x = err("Int8.From(127.6)")
    assert x.message == "The number is out of range of an 8 bit integer value." and x.detail == 128
    assert ev("Byte.From(-0.5)") == 0 and ev("Int16.From(32767.4)") == 32767
    assert ev("Int32.From(-2147483648.5)") == -2147483648


def test_cv30_a_long_keeps_its_digits():
    assert text("Int64.From(9223372036854775807)") == "9223372036854775807"
    assert text('Int64.From("9007199254740993")') == "9007199254740993"


# --- Single, Double, Decimal, Currency, Percentage ----------------------------------------------------------------

def test_cv32_single_double_decimal():
    assert text("Single.From(0.1)") == "0.10000000149011612"
    assert ev("Single.From(1e300)") == math.inf
    assert text("Decimal.From(1/3)") == "0.333333333333333"
    assert text("Double.From(Decimal.From(0.1))") == "0.1"
    for m in ("Decimal.From(#nan)", "Decimal.From(1e30)"):
        assert err(m).message == "The number is out of range of a decimal value.", m


def test_cv33_currency_keeps_the_scale():
    assert text("Currency.From(1.23455)") == "1.23460"
    assert text("Currency.From(1.23465)") == "1.23460"
    assert text("Currency.From(-0.00005)") == "0.00000"
    assert text("Currency.From(1.23455, null, RoundingMode.AwayFromZero)") == "1.23460"   # a tie keeps scale 5
    assert text("Currency.From(1.23454)") == "1.2345"                     # not a tie: truncated, then / 10^4
    assert text("Currency.From(2)") == "2" and ev("Currency.From(true)") == 1


def test_cv33_currency_errors():
    e = err("Currency.From(922337203685478)")
    assert e.message == ("The number is out of range of a currency value. Valid values are from "
                         "-922337203685477.5808 to 922337203685477.5807. ")
    assert isinstance(e.detail, Function) and e.detail.name == "Currency.From"
    for m in ("Currency.From(1e30)", "Currency.From(#nan)"):
        assert err(m).message == "The number is out of range of a decimal value.", m


def test_cv34_percentage():
    assert text("Percentage.From(1/3)") == "0.333333333333333"
    assert text('Percentage.From(Number.From("0.1"))') == "0.1"
    assert ev("Percentage.From(true)") == 1
    assert err("Percentage.From(#infinity)").message == "The number is out of range of a decimal value."
    assert err('Percentage.From("abc")').reason == "DataFormat.Error"


# --- Logical, Binary, Duration ------------------------------------------------------------------------------------

def test_cv35_logical_from_numbers_and_kinds():
    assert ev("Logical.From(#nan)") is True and ev("Logical.From(-0.0)") is False and ev("Logical.From(2)") is True
    e = err("Logical.From(#date(2024,1,1))")
    assert (e.reason, e.message) == ("DataFormat.Error", "We couldn't convert to Logical.")


def test_cv36_logical_from_text():
    assert ev('Logical.From(" true ")') is True
    assert ev('Logical.From(Character.FromNumber(0) & "FALSE")') is False
    e = err('Logical.From("yes")')
    assert (e.reason, e.message, e.detail) == ("Expression.Error", "We couldn't convert to Logical.", "yes")


def test_cv37_binary_kinds():
    assert ev("Binary.From(null, 2)") is None
    e = err("Binary.From(1)")
    assert (e.reason, e.message) == ("DataFormat.Error", "We couldn't convert to Binary.")
    assert err('Binary.From("AQ==", "x")').message == 'We cannot convert the value "x" to type Number.'


def test_cv38_binary_text():
    assert ev('Binary.From(" AQ ID ")') == b"\x01\x02\x03"
    e = err('Binary.From("AQI")')
    assert (e.reason, e.message, e.detail) == ("Expression.Error", "Invalid binary encoding.", "AQI")
    assert ev('Binary.From("0102", BinaryEncoding.Hex)') == b"\x01\x02" and ev('Binary.From("01", 1.0)') == b"\x01"
    e = err('Binary.From("012", BinaryEncoding.Hex)')
    assert (e.reason, e.message) == ("DataFormat.Error", "Hex string must contain an even number of characters.")
    e = err('Binary.From("0g", 1)')
    assert (e.reason, e.message, e.detail) == ("DataFormat.Error", "Invalid hex digit.", "g")
    e = err('Binary.From("AQ==", 2)')
    assert (e.reason, e.message, e.detail) == ("Expression.Error", "Invalid binary encoding.", 2)


def test_cv39_duration_from_numbers_and_kinds():
    assert ev("Duration.From(1.5)") == ticked(dt.timedelta(days=1, hours=12))
    assert ev("Duration.From(-0.25)") == ticked(-dt.timedelta(hours=6))
    for m in ("Duration.From(#nan)", "Duration.From(1e300)", "Duration.From(#time(1,0,0))"):
        e = err(m)
        assert (e.reason, e.message) == ("DataFormat.Error", "We couldn't convert to Duration."), m


def test_cv40_cv41_duration_text():
    td = dt.timedelta
    cases = {'"1.02:03:04.5"': td(days=1, hours=2, minutes=3, seconds=4.5), '"2:3"': td(hours=2, minutes=3),
             '"5"': td(days=5), '"-1.02:03"': -td(days=1, hours=2, minutes=3), '" 1:00 "': td(hours=1),
             '"PT1H30M"': td(hours=1, minutes=30), '"-P1D"': -td(days=1)}
    assert {k: ev(f"Duration.From({k})") for k in cases} == ticked(cases)
    for m in ('"24:00"', '"1:60"', '"10675200"', '"abc"'):
        e = err(f"Duration.From({m})")
        assert (e.reason, e.message) == ("Expression.Error", "We couldn't parse the Duration literal."), m
    assert err('Duration.From("abc")').detail == "abc"
    assert ev('Duration.From("P1Y")') == ticked(dt.timedelta(days=365))   # CV40, measured 2026-12-03


# --- DateTime, Time -----------------------------------------------------------------------------------------------

def test_cv42_datetime_from_kinds():
    assert ev("DateTime.From(#time(6,30,0))") == ticked(dt.datetime(1899, 12, 30, 6, 30))
    assert ev("DateTime.From(#datetimezone(2024,7,1,0,0,0,-5,0))") == ticked(dt.datetime(2024, 7, 1, 15, 0))
    assert ev("DateTime.From(0.99999999999)") == ticked(dt.datetime(1899, 12, 31))
    for m in ("DateTime.From(2958466)", "DateTime.From(true)", "DateTime.From(#duration(1,0,0,0))"):
        e = err(m)
        assert (e.reason, e.message) == ("DataFormat.Error", "We couldn't convert to DateTime."), m


def test_cv43_the_fast_iso_date_time():
    assert ev('DateTime.From("2024-01-01T10")') == ticked(dt.datetime(2024, 1, 1, 10))
    assert ev('DateTime.From("20240101T1030")') == ticked(dt.datetime(2024, 1, 1, 10, 30))
    assert ev('DateTime.From("2024-01-01T10:30:00,5")') == ticked(dt.datetime(2024, 1, 1, 10, 30, 0, 500000))
    e = err('DateTime.From("2024-01-01T24:00:00")')
    assert (e.reason, e.message, e.detail) == (
        "DataFormat.Error", "We couldn't parse the input provided as a DateTime value.", "2024-01-01T24:00:00")
    # CV43 (#385): offset zero is the engine zone's wall time; any other offset fails (Desktop, v_datetime_from_text)
    assert ev('DateTime.From("2024-01-01T10:00:00Z")') == ticked(dt.datetime(2024, 1, 1, 21))
    assert ev('DateTime.From("2024-01-01T10:00:00+00:00")') == ticked(dt.datetime(2024, 1, 1, 21))
    e = err('DateTime.From("2024-01-01T10:00:00+02:00")')
    assert (e.reason, e.detail) == ("DataFormat.Error", "2024-01-01T10:00:00+02:00")


def test_cv45_cv46_time_from_kinds_and_numbers():
    assert ev("Time.From(#datetimezone(2024,1,1,0,0,0,0,0))") == ticked(dt.time(11))
    assert ev("Time.From(0.75)") == ticked(dt.time(18))
    for m in ("Time.From(#date(2024,1,1))", "Time.From(1)", "Time.From(-0.1)", "Time.From(true)"):
        e = err(m)
        assert (e.reason, e.message) == ("DataFormat.Error", "We couldn't convert to Time."), m
    # TimeValue.New(long) checks nothing: a number rounding up to 1 is 24:00 (#407, TK3, CV46: code, unmeasured)
    assert ev("Time.From(1 - 1e-16)").ticks == 864_000_000_000
    assert "isn't supported yet" in refusal("Time.From(#nan)").message


def test_cv47_time_text():
    assert ev('Time.From("13")') == ticked(dt.time(13))
    assert ev('Time.From("1345")') == ticked(dt.time(13, 45))
    assert ev('Time.From("13:45:30,5")') == ticked(dt.time(13, 45, 30, 500000))
    for m in ('"24:00"', '"-13:45"', '"1/1/2024 13:45"', '"abc"'):
        e = err(f"Time.From({m})")
        assert (e.reason, e.message) == ("Expression.Error", "We couldn't parse the input provided as a Time value."), m
    # CV47 (#385): the culture's long and short time patterns, then the lenient parse (Desktop, v_time_from_text)
    assert ev('Time.From("1:45 PM")') == ticked(dt.time(13, 45))
    assert ev('Time.From("1:45:30 PM", "en-AU")') == ticked(dt.time(13, 45, 30))
    assert ev('Time.From("13:45", "en-AU")') == ticked(dt.time(13, 45))


# --- Table.TransformColumnTypes -----------------------------------------------------------------------------------

def test_cv58_the_options_record():
    e = err('Table.TransformColumnTypes(#table({"a"}, {{1}}), {{"a", type text}}, [Foo = 1])')
    assert e.message == "This function doesn't support the query option 'Foo' with value '1'."
    e = err('Table.TransformColumnTypes(#table({"a"}, {{1}}), {{"a", type text}}, [MissingField = "x"])')
    assert e.message == "This function doesn't support the query option 'MissingField' with value '\"x\"'."
    assert err('Table.TransformColumnTypes(#table({"a"}, {{1}}), {{"a", type text}}, 5)').message == \
        "The value for option 'Culture' is invalid."
    t = ev('Table.TransformColumnTypes(#table({"a"}, {{1}}), {{"z", type text}}, [MissingField = MissingField.UseNull])')
    assert t.columns == ["a", "z"] and t.rows == [[1, None]]
    t = ev('Table.TransformColumnTypes(#table({"a"}, {{1}}), {{"z", type text}}, [MissingField = MissingField.Ignore])')
    assert t.columns == ["a"]


def test_cv59_pairs():
    assert tct("{1}", '{"a"}', '{"a", type text, 9}') == [["1"]]
    e = err('Table.TransformColumnTypes(#table({"a"}, {{1}}), {{"a", type text}, {"a", type number}})')
    assert e.message == "The field 'a' already exists in the record."


def test_cv60_the_function_per_type():
    assert tct('{"2.5", "2.5", "1e3", 2.6}', '{"a", "b", "c", "d"}',
               '{{"a", Int32.Type}, {"b", Day.Type}, {"c", Int16.Type}, {"d", Byte.Type}}') == [[2, 2.5, 1000, 3]]
    for typ, kind in (("type list", "List"), ("type null", "Null"), ("type table", "Table"), ("type type", "Type")):
        e = err(f'Table.TransformColumnTypes(#table({{"a"}}, {{{{1}}}}), {{{{"a", {typ}}}}})')
        assert (e.message, e.detail) == ("The type specified wasn't recognized.", kind), typ


def test_cv62_the_column_type_is_the_functions_declared_return():
    t = ev('Table.TransformColumnTypes(#table({"a", "b", "c", "d"}, {}), {{"a", Character.Type}, {"b", Day.Type}, '
           '{"c", type anynonnull}, {"d", Int8.Type}})')
    assert t.types == [MType("text", True), MType("number", True), MType("any", True),
                       MType("number", True, facet="Int8.Type")]


def test_cv63_the_five_targets():
    rows = tct('{"2024-01-01T10:00:00+02:00", "1.02:03", "AQID", "13:45", "2.5"}, '
               '{"2024-07-01 10:00", 1.5, "", 0.75, 3.5}, {null, null, null, null, 2147483648}, '
               '{#datetime(2024,1,1,0,0,0), #time(1,0,0), 1, #date(2024,1,1), "1e3"}',
               '{"z", "d", "b", "t", "i"}',
               '{{"z", type datetimezone}, {"d", type duration}, {"b", type binary}, {"t", type time}, '
               '{"i", Int32.Type}}')
    tz = lambda h: dt.timezone(dt.timedelta(hours=h))  # noqa: E731
    assert rows == ticked([
        [dt.datetime(2024, 1, 1, 10, tzinfo=tz(2)), dt.timedelta(days=1, hours=2, minutes=3), b"\x01\x02\x03",
         dt.time(13, 45), 2],
        [dt.datetime(2024, 7, 1, 10, tzinfo=tz(10)), dt.timedelta(days=1, hours=12), b"", dt.time(18), 4],
        [None, None, None, None, ("Expression.Error", "The number is out of range of a 32 bit integer value.")],
        [dt.datetime(2024, 1, 1, tzinfo=tz(11)), ("DataFormat.Error", "We couldn't convert to Duration."),
         ("DataFormat.Error", "We couldn't convert to Binary."), ("DataFormat.Error", "We couldn't convert to Time."),
         1000]])


def test_cv2_in_the_step_an_unknown_culture_fails_only_the_cells_that_read_it():
    assert tct("{null, null}", '{"a", "b"}', '{{"a", type time}, {"b", Int64.Type}}', ', "xx-bogus"') == [[C5, None]]


def test_cv60_a_conversion_is_the_named_function():
    # one code path: the step's cell and the function agree, error detail included
    t = ev('Table.TransformColumnTypes(#table({"a"}, {{"abc"}}), {{"a", Int64.Type}})')
    e = t.rows[0][0].error
    f = err('Int64.From("abc")')
    assert (e.reason, e.message, e.detail) == (f.reason, f.message, f.detail) == \
        ("DataFormat.Error", "We couldn't convert to Number.", "abc")


def test_review_2026_12_03_findings():
    from decimal import Decimal
    # .NET's decimal keeps an exact 29-digit quotient and a 29-digit negative (Sol)
    assert ev('Number.From("12345678901234567890123456789%")').decimal == Decimal("123456789012345678901234567.89")
    assert ev('Number.FromText("-12345678901234567890123456789")').decimal == Decimal("-12345678901234567890123456789")
    # TimeSpan and XmlConvert read the ASCII digits only (Sol)
    for t in ("١", "P١D"):
        with pytest.raises(MError, match="Duration literal"):
            ev(f'Duration.From("{t}")')


def test_cv40_xsd_years_and_months():
    # v_duration_from rows 13-14 (Desktop 2.157, 2026-12-03): a year is 365 days, a month 30
    assert ev('Duration.From("P1Y")') == ticked(dt.timedelta(days=365))
    assert ev('Duration.From("P1M")') == ticked(dt.timedelta(days=30))
    assert ev('Duration.From("-P1Y2M3DT4H")') == ticked(-dt.timedelta(days=428, hours=4))
