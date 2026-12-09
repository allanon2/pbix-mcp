"""Date.From, DateTime.LocalNow, DateTime.FixedLocalNow, Duration.Days and date - date, as Power Query evaluates them
(pivot-studio #105, the covid batch, audit section W; rule ids in each test). Every expected value is worked out by
hand from the rule (OLE dates: day 0 is 1899-12-30, .NET rounds the day count to the nearest millisecond), never
from running the code under test. The clock is injected (``now_utc``, ``time_zone``) so the tests are deterministic."""
import datetime as dt
import importlib

import pytest

from pbix_mcp.m import CellError, MError, Refusal, evaluate
from pbix_mcp.m.ticks import MDateTime
from tests.tick_values import ticked  # #407: expected values as M's tick types

EV = importlib.import_module("pbix_mcp.m.evaluate")
D = dt.date
UTC = dt.timezone.utc
PLUS10 = dt.timezone(dt.timedelta(hours=10))
MINUS8 = dt.timezone(dt.timedelta(hours=-8))
NOT_DATE = "We couldn't convert to Date."
NOT_PARSED = "We couldn't parse the input provided as a Date value."


def err(expr: str, **kw) -> MError:
    with pytest.raises(MError) as e:
        evaluate(expr, **kw)
    return e.value


def refusal(expr: str, **kw) -> Refusal:
    with pytest.raises(Refusal) as e:
        evaluate(expr, **kw)
    return e.value


# --- W.1 Date.From --------------------------------------------------------------------------------------------------

class TestDateFromKinds:
    def test_w1_arity_and_culture_cast(self):
        err("Date.From()")
        err('Date.From(#date(2024, 1, 1), "en-US", 1)')
        e = err("Date.From(#date(2024, 1, 1), 5)")
        assert (e.reason, e.message) == ("Expression.Error", "We cannot convert the value 5 to type Text.")

    def test_w2_the_culture_is_resolved_before_the_value(self):
        # an unknown culture fails even for a date and for null (the fork refuses a culture it doesn't hold)
        err('Date.From(#date(2024, 1, 1), "xx-INVALID")')
        err('Date.From(null, "xx-INVALID")')

    def test_w2_the_culture_argument_wins_over_the_evaluators(self):
        assert evaluate('Date.From("15/03/2024", "en-AU")', culture="en-US") == D(2024, 3, 15)
        assert evaluate('Date.From("3/15/2024", "en-US")', culture="en-AU") == D(2024, 3, 15)
        assert evaluate('Date.From("3/4/2024", null)', culture="en-AU") == D(2024, 4, 3)

    def test_w3_a_date_is_returned_as_it_is(self):
        assert evaluate("Date.From(#date(2024, 3, 15))") == D(2024, 3, 15)

    def test_w4_null(self):
        assert evaluate("Date.From(null)") is None

    def test_w5_a_datetime_is_truncated_to_its_day(self):
        assert evaluate("Date.From(#datetime(2024, 3, 15, 23, 59, 59.999999))") == D(2024, 3, 15)
        assert evaluate("Date.From(#datetime(2024, 3, 15, 0, 0, 0))") == D(2024, 3, 15)

    def test_w6_a_datetimezone_in_the_engines_zone(self):
        # 2024-01-01 23:00 -05:00 = 2024-01-02 04:00 UTC = 14:00 +10:00 (2 January) = 20:00 -08:00 (1 January)
        assert evaluate("Date.From(#datetimezone(2024, 1, 1, 23, 0, 0, -5, 0))", time_zone=PLUS10) == D(2024, 1, 2)
        assert evaluate("Date.From(#datetimezone(2024, 1, 1, 23, 0, 0, -5, 0))", time_zone=MINUS8) == D(2024, 1, 1)
        # 2024-01-01 01:00 +14:00 = 2023-12-31 11:00 UTC
        assert evaluate("Date.From(#datetimezone(2024, 1, 1, 1, 0, 0, 14, 0))", time_zone=UTC) == D(2023, 12, 31)

    def test_w6_the_default_zone_is_the_machines(self):
        v = dt.datetime(2024, 1, 1, 23, 0, tzinfo=dt.timezone(dt.timedelta(hours=-5)))
        assert evaluate("Date.From(#datetimezone(2024, 1, 1, 23, 0, 0, -5, 0))") == v.astimezone().date()

    @pytest.mark.parametrize("expr, expected", [
        ("0", D(1899, 12, 30)), ("1", D(1899, 12, 31)), ("-1", D(1899, 12, 29)),
        ("-1.5", D(1899, 12, 29)),        # day -1, 12:00 (the fraction is the time even below zero)
        ("45000.75", D(2023, 3, 15)), ("0.9999", D(1899, 12, 30)), ("2958465.5", D(9999, 12, 31)),
        ("-657434.9", D(100, 1, 1)),      # day -657434 (0100-01-01, the first OLE day), 21:36
    ])
    def test_w7_a_number_is_an_ole_date(self, expr, expected):
        assert evaluate(f"Date.From({expr})") == expected

    def test_w8_the_day_count_is_rounded_to_the_millisecond(self):
        # 0.99999999999 days is 86399999.999136 ms: rounded to 86400000 ms, i.e. midnight of the next day
        assert evaluate("Date.From(0.99999999999)") == D(1899, 12, 31)
        # -0.99999999999: -86400000 ms after rounding away from zero, a whole day back
        assert evaluate("Date.From(-0.99999999999)") == D(1899, 12, 29)

    @pytest.mark.parametrize("expr", ["2958466", "2958466.5", "-657435", "-657436", "#nan", "#infinity",
                                      "-#infinity"])
    def test_w9_out_of_range(self, expr):
        e = err(f"Date.From({expr})")
        assert (e.reason, e.message) == ("DataFormat.Error", NOT_DATE)

    def test_w9_detail_is_the_number(self):
        assert err("Date.From(2958466)").detail == 2958466

    @pytest.mark.parametrize("expr", ["true", "false", "#time(1, 0, 0)", "#duration(1, 0, 0, 0)", "{1}", "[a = 1]",
                                      '#table({"a"}, {})', "type date", 'Text.ToBinary("a")', "(x) => x"])
    def test_w10_other_kinds(self, expr):
        e = err(f"Date.From({expr})")
        assert (e.reason, e.message) == ("DataFormat.Error", NOT_DATE)

    def test_w10_detail_is_the_value(self):
        assert err("Date.From(true)").detail is True
        assert err("Date.From(#time(1, 0, 0))").detail == ticked(dt.time(1, 0))


class TestDateFromText:
    @pytest.mark.parametrize("text", ['""', '"   "', '"null"', '" NULL "', '"nUlL"', '"  Null"'])
    def test_w11_null_or_white_space(self, text):
        assert evaluate(f"Date.From({text})") is None

    @pytest.mark.parametrize("text", ['"#(tab)"', '"#(00A0)"', '"#(lf)"', '"null."', '"nul"', '"#(tab)null"'])
    def test_w11_only_u0020_pads(self, text):
        e = err(f"Date.From({text})")
        assert (e.reason, e.message) == ("DataFormat.Error", NOT_PARSED)

    @pytest.mark.parametrize("text, expected", [
        ("2024", D(2024, 1, 1)), ("2024-03", D(2024, 3, 1)), ("20240315", D(2024, 3, 15)),
        ("2024-03-15", D(2024, 3, 15)), ("0001-01-01", D(1, 1, 1)), ("99991231", D(9999, 12, 31)),
    ])
    @pytest.mark.parametrize("culture", ["en-US", "en-AU"])
    def test_w12_fast_iso_forms_in_any_culture(self, text, expected, culture):
        assert evaluate(f'Date.From("{text}")', culture=culture) == expected

    @pytest.mark.parametrize("text, expected", [
        ("2024-03", D(2024, 3, 1)), ("2024", D(2024, 1, 1)), ("20240315", D(2024, 3, 15)), ("2024-03-15", D(2024, 3, 15)),
        ("2024-3-1", None), ("2024/03", None), ("2024-03-1", None), ("202403", None), ("2024-13", None),
        ("0000", None), (" 2024", None), ("2024-02-30", None),
    ])
    def test_w12_the_fast_step_itself(self, text, expected):
        from pbix_mcp.m.library import _fast_iso_date
        assert _fast_iso_date(text) == expected

    @pytest.mark.parametrize("text", ["2024-02-30", "2024-13-01"])
    def test_w12_an_impossible_iso_date_falls_through_and_fails(self, text):
        e = err(f'Date.From("{text}")')
        assert (e.reason, e.message, e.detail) == ("DataFormat.Error", NOT_PARSED, text)

    def test_w12_ascii_digits_only(self):
        # full-width digits are digits to Python's int() but not to the fast ISO step nor to .NET's parse
        e = err('Date.From("\uff12\uff10\uff12\uff14")')
        assert (e.reason, e.message) == ("DataFormat.Error", NOT_PARSED)

    def test_w13_w14_the_cultures_forms(self):
        assert evaluate('Date.From("March 15, 2024", "en-US")') == D(2024, 3, 15)
        assert evaluate('Date.From(" 3/15/2024 ", "en-US")') == D(2024, 3, 15)
        assert evaluate('Date.From("15/03/2024", "en-AU")') == D(2024, 3, 15)

    @pytest.mark.parametrize("text, culture, expected", [
        ("Friday, March 15, 2024", "en-US", D(2024, 3, 15)), ("friday, march 15, 2024", "en-US", D(2024, 3, 15)),
        ("3/15/2024", "en-US", D(2024, 3, 15)), ("03/5/2024", "en-US", D(2024, 3, 5)),
        ("Friday, 15 March 2024", "en-AU", D(2024, 3, 15)), ("15/03/2024", "en-AU", D(2024, 3, 15)),
        (" 3/15/2024", "en-US", None), ("3/15/2024 ", "en-US", None), ("15/3/2024", "en-AU", None),
        ("3/15/24", "en-US", None), ("Monday, March 15, 2024", "en-US", None), ("2/30/2024", "en-US", None),
        ("March 15, 2024", "en-US", None), ("3/15/2024x", "en-US", None),
    ])
    def test_w13_the_exact_pattern_step(self, text, culture, expected):
        # TryParseExact on the culture's long and short date patterns alone; None goes on to the lenient parse
        from pbix_mcp.m.library import _try_parse_exact
        assert _try_parse_exact(text, culture) == expected

    @pytest.mark.parametrize("text", ["2024-03-15", "2024", "20240315"])
    def test_w17_a_neutral_culture_still_reads_the_fast_iso_forms(self, text):
        assert evaluate(f'Date.From("{text}", "en")') == {"2024-03-15": D(2024, 3, 15), "2024": D(2024, 1, 1),
                                                          "20240315": D(2024, 3, 15)}[text]

    def test_w17_a_neutral_culture_cannot_parse(self):
        for culture in ("en",):   # #105d: en parses (en-US's patterns, measured); another neutral is refused
            assert evaluate(f'Date.From("3/15/2024", "{culture}")') == D(2024, 3, 15)
            e = refusal('Date.From("15/03/2024", "fr")')
            # W17 overturned (#105d, w_date_from: Desktop parses it): no neutral-culture error; the patterns of a
            # neutral culture aren't held, so an explicit refusal
            assert "neutral culture" not in e.message and "isn't supported yet" in e.message
        assert evaluate('Date.From("  ", "en")') is None                   # W11 comes first
        assert evaluate('Date.From(#date(2024, 1, 2), "en")') == D(2024, 1, 2)
        assert evaluate('Date.From(1, "en")') == D(1899, 12, 31)

    @pytest.mark.parametrize("text", ["2024-03-15T00:00:00", "2024-03-15 00:00", "2024-03-15T00:00:00Z",
                                      "3/15/2024 12:00 AM", "3/15/2024 10:59"])
    def test_w15_text_with_a_time_is_an_error(self, text):
        e = err(f'Date.From("{text}")')
        assert (e.reason, e.message) == ("DataFormat.Error", NOT_PARSED)

    def test_w16_detail_is_the_text(self):
        e = err('Date.From("not a date")')
        assert (e.reason, e.message, e.detail) == ("DataFormat.Error", NOT_PARSED, "not a date")


class TestTransformColumnTypesSharesDateFrom:
    """Table.TransformColumnTypes' date conversion is Date.From itself in Desktop (one function value per culture)."""

    def cells(self, items: str, **kw):
        t = evaluate(f'Table.TransformColumnTypes(#table({{"c"}}, {{{items}}}), {{{{"c", type date}}}})', **kw)
        return [r[0] for r in t.rows]

    def test_shared_rules(self):
        out = self.cells('{" NULL "}, {0.99999999999}, {"2024-03"}, {#datetimezone(2024, 1, 1, 23, 0, 0, -5, 0)}, '
                         '{true}, {2958466}', time_zone=PLUS10)
        assert out[:4] == [None, D(1899, 12, 31), D(2024, 3, 1), D(2024, 1, 2)]
        for cell in out[4:]:
            assert isinstance(cell, CellError)
            assert (cell.error.reason, cell.error.message) == ("DataFormat.Error", NOT_DATE)
        # the evaluator's zone reaches the column conversion: 2024-01-02 04:00 UTC is 1 January at -08:00
        assert self.cells("{#datetimezone(2024, 1, 1, 23, 0, 0, -5, 0)}", time_zone=MINUS8) == [D(2024, 1, 1)]


# --- W.2 the clock --------------------------------------------------------------------------------------------------

NOW = dt.datetime(2024, 6, 30, 14, 30, 0, tzinfo=UTC)      # 2024-07-01 00:30 at +10:00


class TestClock:
    def test_w19_w21_fixed_local_now_is_the_injected_instant_in_the_zone(self):
        v = evaluate("DateTime.FixedLocalNow()", now_utc=NOW, time_zone=PLUS10)
        assert v == ticked(dt.datetime(2024, 7, 1, 0, 30)) and type(v) is MDateTime
        assert evaluate("DateTime.FixedLocalNow()", now_utc=NOW, time_zone=MINUS8) == ticked(dt.datetime(2024, 6, 30, 6, 30))

    def test_w21_fixed_for_one_evaluation_while_the_clock_moves(self, monkeypatch):
        ticks = iter([100.0, 105.0, 110.0, 115.0])
        monkeypatch.setattr(EV, "_monotonic", lambda: next(ticks))
        v = evaluate("{DateTime.FixedLocalNow(), DateTime.FixedLocalNow()}", now_utc=NOW, time_zone=PLUS10)
        assert v == ticked([dt.datetime(2024, 7, 1, 0, 30)] * 2)

    def test_w20_w23_local_now_is_the_base_plus_the_time_elapsed(self, monkeypatch):
        ticks = iter([100.0, 102.5, 104.0])     # the evaluator's creation, then each LocalNow call
        monkeypatch.setattr(EV, "_monotonic", lambda: next(ticks))
        v = evaluate("{DateTime.LocalNow(), DateTime.LocalNow()}", now_utc=NOW, time_zone=PLUS10)
        assert v == ticked([dt.datetime(2024, 7, 1, 0, 30, 2, 500000), dt.datetime(2024, 7, 1, 0, 30, 4)])
        assert all(type(x) is MDateTime for x in v)

    def test_w20_one_let_binding_is_read_once(self, monkeypatch):
        ticks = iter([100.0, 101.0, 102.0, 103.0])
        monkeypatch.setattr(EV, "_monotonic", lambda: next(ticks))
        v = evaluate("let a = DateTime.LocalNow() in {a, a}", now_utc=NOW, time_zone=UTC)
        assert v == ticked([dt.datetime(2024, 6, 30, 14, 30, 1)] * 2)

    def test_w23_the_defaults_are_the_real_clock_and_the_machines_zone(self):
        before = dt.datetime.now()
        fixed, local = evaluate("{DateTime.FixedLocalNow(), DateTime.LocalNow()}")
        after = dt.datetime.now()
        assert ticked(before - dt.timedelta(seconds=1)) <= fixed <= local <= ticked(after + dt.timedelta(seconds=1))

    def test_w23_the_injected_instant_must_be_aware(self):
        with pytest.raises(ValueError):
            evaluate("1", now_utc=dt.datetime(2024, 1, 1))

    def test_w22_a_dst_zone_gives_the_wall_time(self):
        # the instant in the engine's zone, as a wall-clock time (Sydney: +11:00 in January, +10:00 in July)
        from zoneinfo import ZoneInfo
        syd = ZoneInfo("Australia/Sydney")
        assert evaluate("DateTime.FixedLocalNow()", now_utc=dt.datetime(2024, 1, 15, 0, 0, tzinfo=UTC),
                        time_zone=syd) == ticked(dt.datetime(2024, 1, 15, 11, 0))
        assert evaluate("DateTime.FixedLocalNow()", now_utc=NOW, time_zone=syd) == ticked(dt.datetime(2024, 7, 1, 0, 30))
        # 2024-04-06 15:30 UTC is 02:30 AEDT and 16:30 UTC is 02:30 AEST: the overlap's wall time both times
        for hour in (15, 16):
            assert evaluate("DateTime.FixedLocalNow()", now_utc=dt.datetime(2024, 4, 6, hour, 30, tzinfo=UTC),
                            time_zone=syd) == ticked(dt.datetime(2024, 4, 7, 2, 30))

    @pytest.mark.parametrize("name", ["LocalNow", "FixedLocalNow"])
    def test_w24_the_volatile_function_guard(self, name):
        e = err(f"DateTime.{name}()", now_utc=NOW, throw_on_volatile_functions=True)
        assert (e.reason, e.message) == ("Expression.Error", "We don't support volatile functions in this context.")
        assert evaluate(f"DateTime.{name}", throw_on_volatile_functions=True) is not None   # only a call fails
        assert evaluate("Date.From(1)", throw_on_volatile_functions=True) == D(1899, 12, 31)

    def test_w19_no_arguments(self):
        err("DateTime.LocalNow(1)")
        err("DateTime.FixedLocalNow(1)")


# --- W.3 date - date, Duration.Days ---------------------------------------------------------------------------------

class TestDurations:
    def test_w27_date_minus_date(self):
        assert evaluate("#date(2024, 3, 1) - #date(2024, 1, 1)") == ticked(dt.timedelta(days=60))
        assert evaluate("#date(2024, 1, 1) - #date(2024, 3, 1)") == ticked(dt.timedelta(days=-60))

    def test_w28_null_and_a_duration(self):
        assert evaluate("#date(2024, 1, 1) - null") is None
        assert evaluate("null - #date(2024, 1, 1)") is None
        assert evaluate("#date(2024, 1, 1) - #duration(1, 0, 0, 0)") == D(2023, 12, 31)

    @pytest.mark.parametrize("right, name", [("#datetime(2024, 1, 1, 0, 0, 0)", "DateTime"), ('"x"', "Text"),
                                             ("1", "Number"), ("#time(1, 0, 0)", "Time")])
    def test_w29_a_mismatched_operand(self, right, name):
        e = err(f"#date(2024, 1, 1) - {right}")
        assert (e.reason, e.message) == ("Expression.Error", f"We cannot apply operator - to types Date and {name}.")
        assert e.detail["Operator"] == "-"
        assert e.detail["Left"] == D(2024, 1, 1)
        assert e.detail["Right"] == evaluate(right)

    @pytest.mark.parametrize("expr, days", [
        ("#duration(-1, -12, 0, 0)", -1), ("#duration(0, -12, 0, 0)", 0), ("#duration(1, 23, 59, 59)", 1),
        ("#duration(2, 0, 0, 0)", 2), ("#duration(-3, 0, 0, 0)", -3), ("#duration(0, 0, 0, -0.5)", 0),
        ("#duration(0, -24, 0, 0.5)", 0),    # -23:59:59.5: under a day by half a second
        ("#date(2024, 1, 1) - #date(2024, 3, 1)", -60),
    ])
    def test_w31_days_truncate_toward_zero(self, expr, days):
        v = evaluate(f"Duration.Days({expr})")
        assert v == days and type(v) is int

    def test_w30_null_and_casts(self):
        assert evaluate("Duration.Days(null)") is None
        e = err("Duration.Days(1)")
        assert (e.reason, e.message) == ("Expression.Error", "We cannot convert the value 1 to type Duration.")
        assert err("Duration.Days(#date(2024, 1, 1))").message == \
            "We cannot convert the value #date(2024, 1, 1) to type Duration."
        err("Duration.Days()")

    def test_w32_the_covid_samples_day_count(self):
        assert evaluate("Duration.Days(#date(2024, 3, 1) - #date(2024, 1, 1)) + 1") == 61
        assert evaluate("Duration.Days(#date(2024, 1, 1) - #date(2024, 3, 1)) + 1") == -59



class TestCulturesFromDotNetList:
    """W2, W17 and C5 over .NET's measured culture list (m/cultures.py, NUC 2026-12-01)."""

    def test_an_unknown_culture_is_c5s_error_even_for_a_date(self):
        with pytest.raises(MError) as e:
            evaluate('Date.From(#date(2024, 1, 1), "xx-INVALID")')
        assert (e.value.reason, e.value.message) == ("DataFormat.Error", "The specified culture is not supported.")

    def test_a_known_culture_resolves_for_a_non_text_value(self):
        assert evaluate('Date.From(#date(2024, 3, 15), "fr-FR")') == dt.date(2024, 3, 15)
        assert evaluate('Date.From(45000, "de")') == dt.date(2023, 3, 15)

    def test_any_neutral_culture_reads_the_fast_iso_forms_and_refuses_other_text(self):
        assert evaluate('Date.From("2024-03-15", "fr")') == dt.date(2024, 3, 15)
        with pytest.raises(Refusal) as e:
            evaluate('Date.From("15/03/2024", "FR")')
        assert "neutral culture" not in e.value.message and "isn't supported yet" in e.value.message   # #105d

    def test_transform_column_types_gives_c5s_error_for_an_unknown_name(self):
        # the error is a cell's: Number.From reads the culture only for text (Library.cs Number.FromFunctionValue)
        t = evaluate('Table.TransformColumnTypes(#table({"a"}, {{"1"}}), {{"a", type number}}, "xx-INVALID")')
        cell = t.rows[0][0]
        assert isinstance(cell, CellError)
        assert (cell.error.reason, cell.error.message, cell.error.detail) == (
            "DataFormat.Error", "The specified culture is not supported.", "xx-INVALID")


C5 = ("DataFormat.Error", "The specified culture is not supported.", "xx-XX")


def tct(rows: str, typ: str, culture: str) -> list:
    """The column a's cells after Table.TransformColumnTypes; a cell error as its (reason, message, detail)."""
    t = evaluate(f'Table.TransformColumnTypes(#table({{"a"}}, {{{rows}}}), {{{{"a", {typ}}}}}, {culture})')
    return [(c.error.reason, c.error.message, c.error.detail) if isinstance(c, CellError) else c
            for c in (r[0] for r in t.rows)]


class TestTransformColumnTypesCulturePerCell:
    """Desktop's GetCulture never fails (CultureService.GetCulture keeps a null CultureInfo); the C5 error is raised by
    Culture.GetCultureInfo inside each converter, so per cell (TableModule.cs TransformColumnTypesFunctionValue,
    TransformTypesHelper.cs)."""

    def test_type_any_never_reads_the_culture(self):
        assert tct("{1}", "type any", '"xx-XX"') == [1]

    def test_an_empty_table_converts(self):
        assert evaluate('Table.RowCount(Table.TransformColumnTypes(#table({"a"}, {}), {{"a", type date}}, '
                        '"xx-XX"))') == 0

    def test_date_text_and_datetime_read_it_for_every_cell_null_too(self):
        # Date.From, Text.From, DateTime.From call GetCultureInfo before looking at the value
        assert tct("{1}, {null}", "type date", '"xx-XX"') == [C5, C5]
        assert tct("{null}", "type text", '"xx-XX"') == [C5]
        assert tct("{null}", "type datetime", '"xx-XX"') == [C5]

    def test_numbers_read_it_for_text_only(self):
        assert tct('{1}, {"2"}, {null}', "type number", '"xx-XX"') == [1, C5, None]
        assert tct('{1}, {"2"}', "Int64.Type", '"xx-XX"') == [1, C5]

    def test_logical_never_reads_it(self):
        assert tct("{true}", "type logical", '"xx-XX"') == [True]

    def test_a_neutral_culture_reads_the_fast_iso_forms_as_date_from(self):
        assert tct('{"2024-03-15"}, {"3/15/2024"}', "type date", '"en"') == [
            D(2024, 3, 15),
            D(2024, 3, 15)]   # #105d: en's patterns measured on the NUC
        assert evaluate('Date.From("2024-03-15", "en")') == D(2024, 3, 15)

    def test_a_known_culture_not_held_here_converts_what_needs_no_culture_data(self):
        assert tct('{"2024-03-15"}, {45000}', "type date", '"de-DE"') == [D(2024, 3, 15), D(2023, 3, 15)]
        assert tct("{5}", "type number", '"de-DE"') == [5]

    def test_options_culture_null_is_the_default(self):
        assert tct('{"3/15/2024"}', "type date", "[Culture = null]") == [D(2024, 3, 15)]


class TestTransformColumnTypesCultureOption:
    """OptionRecordDefinition.CreateOptions: a Culture option that isn't nullable text is UnsupportedQueryOption;
    a culture argument neither a record, text nor null is InvalidOptionValue (TableModule.cs, Strings.resx)."""

    def test_a_non_text_culture_option(self):
        with pytest.raises(MError) as e:
            evaluate('Table.TransformColumnTypes(#table({"a"}, {{1}}), {{"a", type date}}, [Culture = 5])')
        assert (e.value.reason, e.value.message) == (
            "Expression.Error", "This function doesn't support the query option 'Culture' with value '5'.")

    def test_a_non_text_culture_argument(self):
        with pytest.raises(MError) as e:
            evaluate('Table.TransformColumnTypes(#table({"a"}, {{1}}), {{"a", type date}}, 5)')
        assert (e.value.reason, e.value.message) == ("Expression.Error", "The value for option 'Culture' is invalid.")
