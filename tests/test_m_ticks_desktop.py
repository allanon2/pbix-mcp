"""#407 (100 ns ticks): every cell of pivot-studio's tk_* probes, each M expression beside Desktop 2.157's
measured answer (Windows, 2026-12-10; audit-m-ticks P1-P7). Generated from those fixtures; no value comes from
the code under test."""
import pytest

from pbix_mcp.m import evaluate

PRELUDE = 'let T = (x) => Time.ToText(x, "HH:mm:ss.fffffff"), D = (x) => DateTime.ToText(x, "yyyy-MM-dd HH:mm:ss.fffffff"), U = (x) => Duration.ToText(x), N = (x) => Number.ToText(x, "R") in '   # T, D, U, N: the text of a time, a datetime, a duration, a number

CASES = [
    ('tk_p1_midnight', 'T(#time(24, 0, 0))', '00:00:00.0000000'),
    ('tk_p1_midnight', '#time(24, 0, 0) = #time(0, 0, 0)', False),
    ('tk_p1_midnight', 'N(Number.From(#time(24, 0, 0)))', '1'),
    ('tk_p1_midnight', 'Time.Hour(#time(24, 0, 0))', 0),
    ('tk_p1_midnight', 'D(#date(2020, 1, 1) & #time(24, 0, 0))', '2020-01-02 00:00:00.0000000'),
    ('tk_p1_midnight', 'List.Count(List.Distinct({#time(24, 0, 0), #time(0, 0, 0)}))', 2),
    ('tk_p1_midnight', 'let r = try (#time(24, 0, 0) as number) in if r[HasError] then r[Error][Message] else "ok"', 'We cannot convert the value #time(0, 0, 0) to type Number.'),
    ('tk_p1_midnight', '(try (#time(24, 0, 0) as number))[Error][Message]', 'We cannot convert the value #time(0, 0, 0) to type Number.'),
    ('tk_p1_midnight', 'D(DateTime.From(#time(24, 0, 0)))', '1899-12-31 00:00:00.0000000'),
    ('tk_p1_midnight', 'U(#time(24, 0, 0) - #time(0, 0, 0))', '00:00:00'),
    ('tk_p1_midnight', '#time(24, 0, 0) > #time(23, 59, 59)', True),
    ('tk_p2_round', 'T(#time(0, 0, 0.00000015))', '00:00:00.0000002'),
    ('tk_p2_round', 'T(#time(0, 0, 0.00000005))', '00:00:00.0000000'),
    ('tk_p2_round', 'T(#time(0, 0, 59.00000015))', '00:00:59.0000002'),
    ('tk_p2_round', 'D(#datetime(2020, 1, 1, 0, 0, 59.00000015))', '2020-01-01 00:00:59.0000001'),
    ('tk_p2_round', 'let r = try (#time(0, 0, 59.99999995)) in if r[HasError] then r[Error][Message] else "ok"', 'The Time operation failed because the resulting value falls outside the range of allowed values.'),
    ('tk_p2_round', 'let r = try (#datetime(2020, 1, 1, 0, 0, 59.99999995)) in if r[HasError] then r[Error][Message] else "ok"', 'The DateTime operation failed because the resulting value falls outside the range of allowed values.'),
    ('tk_p2_round', 'let r = try (#time(1.5, 0, 0)) in if r[HasError] then r[Error][Message] else "ok"', 'The number is out of range of a 32 bit integer value.'),
    ('tk_p2_round', 'let r = try (#datetime(2020, 1, 1, 0, 0, -1)) in if r[HasError] then r[Error][Message] else "ok"', 'The DateTime operation failed because the resulting value falls outside the range of allowed values.'),
    ('tk_p2_round', 'T(#time(0, 0, 0.00000025))', '00:00:00.0000002'),
    ('tk_p2_round', 'D(#datetime(2020, 1, 1, 0, 0, 0.00000025))', '2020-01-01 00:00:00.0000002'),
    ('tk_p3_duration', 'let r = try (#duration(1.5, 0, 0, 0)) in if r[HasError] then r[Error][Message] else "ok"', 'The number is out of range of a 32 bit integer value.'),
    ('tk_p3_duration', 'let r = try (#duration(10675200, 0, 0, 0)) in if r[HasError] then r[Error][Message] else "ok"', 'The Duration operation failed because the resulting duration falls outside the range of allowed values.'),
    ('tk_p3_duration', 'let r = try (#duration(0, 0, 0, #nan)) in if r[HasError] then r[Error][Message] else "ok"', 'The Duration operation failed because the resulting duration falls outside the range of allowed values.'),
    ('tk_p3_duration', 'U(#duration(0, 0, 0, 0.00000015))', '00:00:00.0000002'),
    ('tk_p3_duration', 'U(#duration(-10675199, -2, -48, -5.4775808))', '-10675199.02:48:05.4775808'),
    ('tk_p3_duration', 'U(#duration(0, -1, 0, 0))', '-01:00:00'),
    ('tk_p4_ops', 'U(#time(1, 2, 3) - #time(1, 2, 4))', '-00:00:01'),
    ('tk_p4_ops', 'U(#duration(0, 0, 0, 1) * (1 / 3))', '00:00:00.3333333'),
    ('tk_p4_ops', 'U(#duration(0, 0, 0, 1) / 3)', '00:00:00.3333333'),
    ('tk_p4_ops', 'U(2 * #duration(0, 0, 0, 1))', '00:00:02'),
    ('tk_p4_ops', 'N(#duration(1, 0, 0, 0) / #duration(0, 12, 0, 0))', '2'),
    ('tk_p4_ops', 'N(#duration(0, 0, 0, 1) / #duration(0, 0, 0, 0))', '∞'),
    ('tk_p4_ops', 'let r = try (#duration(0, 0, 0, 1) * #nan) in if r[HasError] then r[Error][Message] else "ok"', 'The Duration operation failed because the resulting duration falls outside the range of allowed values.'),
    ('tk_p4_ops', 'let r = try (#duration(0, 0, 0, 1) / 0) in if r[HasError] then r[Error][Message] else "ok"', 'The Duration operation failed because the resulting duration falls outside the range of allowed values.'),
    ('tk_p4_ops', 'U(-#duration(0, 1, 0, 0))', '-01:00:00'),
    ('tk_p4_ops', 'D(#time(1, 0, 0) & #date(2020, 1, 1))', '2020-01-01 01:00:00.0000000'),
    ('tk_p4_ops', 'Date.ToText(#date(2024, 1, 1) + #duration(0, 0, 0, -0.0000001), "yyyy-MM-dd")', '2023-12-31'),
    ('tk_p4_ops', 'U(#duration(0, 0, 0, -1) * (1 / 3))', '-00:00:00.3333333'),
    ('tk_p4_ops', 'let r = try (-#duration(-10675199, -2, -48, -5.4775808)) in if r[HasError] then r[Error][Message] else "ok"', 'The Duration operation failed because the resulting duration falls outside the range of allowed values.'),
    ('tk_p5_zone_range', 'let r = try (#datetimezone(9999, 12, 31, 0, 0, 0, -14, 0) + #duration(0, 12, 0, 0)) in if r[HasError] then r[Error][Message] else "ok"', 'The DateTimeZone operation failed because the resulting value falls outside the range of allowed values.'),
    ('tk_p6_compare', '#time(1, 2, 3.1234567) = #time(1, 2, 3.1234568)', False),
    ('tk_p6_compare', '#datetime(2020, 1, 1, 0, 0, 0.1234567) < #datetime(2020, 1, 1, 0, 0, 0.1234568)', True),
    ('tk_p6_compare', '#duration(0, 0, 0, 0.1234567) = #duration(0, 0, 0, 0.1234568)', False),
    ('tk_p6_compare', 'List.Count(List.Distinct({#time(1, 2, 3.1234567), #time(1, 2, 3.1234568)}))', 2),
    ('tk_p7_totals', 'N(Duration.TotalDays(#duration(0, 3, 0, 0.000043)))', '0.12500000049768517'),
    ('tk_p7_totals', 'N(Duration.TotalSeconds(#duration(0, 0, 0, 3.1234567)))', '3.1234566999999998'),
    ('tk_p7_totals', 'N(Duration.TotalHours(#duration(0, 0, 0, 3.1234567)))', '0.000867626861111111'),
    ('tk_p7_totals', 'N(Duration.TotalMinutes(#duration(0, 0, 0, 3.1234567)))', '0.05205761166666667'),
    ('tk_p7_totals', 'N(Number.From(#duration(0, 3, 0, 0.000043)))', '0.12500000049768517'),
]


@pytest.mark.parametrize("case,expr,want", CASES, ids=[f"{c}-{i}" for i, (c, _, _) in enumerate(CASES)])
def test_desktops_answer(case, expr, want):
    got = evaluate(PRELUDE + expr)
    assert got == want and type(got) is type(want), (case, expr)


def test_count():
    assert len(CASES) == 50


def test_total_hours_is_the_ticks_times_the_reciprocal():
    # TimeSpan.TotalHours is ticks * (1.0 / TicksPerHour), not the seconds over 3600: 37 ticks tell them apart
    assert evaluate("Duration.TotalHours(#duration(0, 0, 0, 0.0000037))") == 37 * (1.0 / 36e9) != 37 * 1e-7 / 3600


@pytest.mark.parametrize("expr,want", [
    # Duration.Seconds is CalculateSeconds: the seconds with their fraction, the duration's sign (TK29, from code)
    ("Duration.Seconds(#duration(0, 0, 0, 3.1234567))", 3.1234567), ("Duration.Seconds(#duration(0, 0, 0, -3.5))", -3.5),
    # #duration's sum is C#'s checked one, left to right: a partial sum past a long fails (from code, unmeasured)
    ('(try #duration(10675199, 3, -20, 0))[Error][Message]',
     "The Duration operation failed because the resulting duration falls outside the range of allowed values."),
    # #datetimezone converts all its arguments before building the value (from code, unmeasured)
    ("(try #datetimezone(2020, 1, 1, 25, 0, 0, 0, 1.5))[Error][Message]", "The number is out of range of a 32 bit integer value."),
    ("(try #datetimezone(2020, 1, 1, 0, 0, -1, 0, 1.5))[Error][Message]", "The number is out of range of a 32 bit integer value."),
])
def test_review_2026_12_10(expr, want):
    assert evaluate(expr) == want


def test_outside_review_2026_12_10():
    import datetime as dt

    from pbix_mcp.m import dtparse
    from pbix_mcp.m import ticks as T
    from pbix_mcp.m.shorthand import display_text
    # a host's Python datetime is read as M's ticks at the resolver
    assert evaluate("Number.From(External)", resolve=lambda n: dt.datetime(2024, 1, 1)) == 45292
    # the preview's rounding keeps the second of a datetimezone whose UTC instant would pass 9999
    assert display_text(T.make_datetimezone(9999, 12, 31, 22, 59, 59.5, -1, 0), "en-US") == "12/31/9999 10:59:59 PM -01:00"
    # the day of the week is checked after the fraction carries into the next day (.NET's TryParse order)
    assert dtparse.try_parse("Monday, 01 Jan 2024 23:59:59.99999999", "en-US") is None
    assert dtparse.try_parse("Tuesday, 01 Jan 2024 23:59:59.99999999", "en-US") == T.MDateTime.from_py(dt.datetime(2024, 1, 2))
    # a fraction that rounds past DateTime's range fails the parse (unmeasured)
    e = pytest.raises(Exception, evaluate, 'DateTime.FromText("12/31/9999 23:59:59.99999995", "en-US")').value
    assert (e.reason, e.message) == ("DataFormat.Error", "We couldn't parse the input provided as a DateTime value.")
    # Duration.ToText converts its format parameter before a null duration returns
    assert pytest.raises(Exception, evaluate, "Duration.ToText(null, 42)").value.message == \
        "We cannot convert the value 42 to type Text."
    # IsoFormats' aliases for DateTime.ToText and Time.ToText
    assert evaluate('DateTime.ToText(#datetime(2020, 1, 2, 15, 4, 5.1234567), "YYYY-MM-DDThh:mm:ss.nnnnnnn")') == \
        "2020-01-02T15:04:05.1234567"
    assert evaluate('Time.ToText(#time(15, 4, 5), "hh:mm")') == "15:04"
