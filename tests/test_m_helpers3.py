"""Number.IsNaN, Number.ToText, Table.ColumnCount and #binary (pbix_mcp.m.helpers3): Power Query's rules
(pivot-studio #384, audit rules TB1-TB12). Expected values are Desktop 2.157's answers measured on Windows on
2026-12-03 (pivot-studio's m-desktop fixtures x_number_constants, x_random, v_number_from_kinds, v_binary_from), or
worked out by hand from the rule; none is computed by the code under test."""
import datetime as dt
from zoneinfo import ZoneInfo

import pytest

from pbix_mcp.m import MError, Refusal, evaluate
from pbix_mcp.m.values import LazyBinary, binary_bytes

NOW = dt.datetime(2026, 12, 5, 1, 2, 3, tzinfo=dt.timezone.utc)


def ev(expr: str, **kw):
    kw.setdefault("time_zone", ZoneInfo("Australia/Sydney"))
    kw.setdefault("now_utc", NOW)
    return evaluate(expr, **kw)


def err(expr: str) -> MError:
    with pytest.raises(MError) as e:
        v = ev(expr)
        if isinstance(v, LazyBinary):
            v.read()
    return e.value


def refusal(expr: str) -> Refusal:
    with pytest.raises(Refusal) as e:
        v = ev(expr)
        if isinstance(v, LazyBinary):
            v.read()
    return e.value


# --- Number.IsNaN (TB1) -----------------------------------------------------------------------------------------

def test_tb1_is_nan():
    assert ev("{Number.IsNaN(Number.NaN), Number.IsNaN(0 / 0), Number.IsNaN(1), Number.IsNaN(1.5), "
              "Number.IsNaN(Number.PositiveInfinity), Number.IsNaN(-0)}") == [True, True, False, False, False, False]


def test_tb1_is_nan_takes_a_number_not_null():
    e = err("Number.IsNaN(null)")
    assert (e.reason, e.message) == ("Expression.Error", "We cannot convert the value null to type Number.")
    assert err('Number.IsNaN("1")').message == 'We cannot convert the value "1" to type Number.'


# --- Number.ToText (TB2-TB8) ------------------------------------------------------------------------------------

def test_tb4_default_format_is_round_trip():
    # TB5: Int32 kind "R" is "G"; TB6: a Double kind's "R" (15 digits, else 17; exponent below 1E-04)
    assert ev('{Number.ToText(5), Number.ToText(-12), Number.ToText(0.1 + 0.2), Number.ToText(0.5), '
              'Number.ToText(0.00001), Number.ToText(Number.Epsilon, "R", "en-US"), Number.ToText(1, "r")}') == \
        ["5", "-12", "0.30000000000000004", "0.5", "1E-05", "4.94065645841247E-324", "1"]


def test_tb6_whole_double_past_15_digits_is_its_decimal():
    # DoubleNumberValue.ToString: past 999999999999999 and whole, ToDecimal().ToString("G"): no exponent
    assert ev("{Number.ToText(1e21), Number.ToText(1e15), Number.ToText(-1e16)}") == \
        ["1000000000000000000000", "1000000000000000", "-10000000000000000"]


def test_tb8_nan_and_infinity_symbols():
    assert ev('{Number.ToText(Number.NaN), Number.ToText(Number.PositiveInfinity, null, ""), '
              'Number.ToText(Number.NegativeInfinity, null, "")}') == ["NaN", "Infinity", "-Infinity"]


def test_tb3_null_is_null_before_the_format_is_read():
    assert ev('{Number.ToText(null), Number.ToText(null, "F2"), Number.ToText(null, "x")}') == [None, None, None]


def test_tb2_parameter_types_checked_at_the_call():
    assert err('Number.ToText("1")').message == 'We cannot convert the value "1" to type Number.'
    assert err("Number.ToText(1, 2)").message == "We cannot convert the value 2 to type Text."
    assert err("Number.ToText(null, 2)").message == "We cannot convert the value 2 to type Text."
    assert err('Number.ToText(1, null, 3)').message == "We cannot convert the value 3 to type Text."


# #388: the formats, .NET Framework 4.8's (pbix_mcp.m.numfmt). Expected values: .NET's own answers on Windows for the
# same number, format and culture (2026-12-07, docs/reverse-engineering/experiments/2026-12-07-number-format, mini batch)

@pytest.mark.parametrize("expr, want", [
    ('Number.ToText(1234.5678, "N2", "en-US")', "1,234.57"),
    ('Number.ToText(-1234.5, "C", "en-US")', "($1,234.50)"),
    ('Number.ToText(-1234.5, "C", "en-AU")', "-$1,234.50"),
    ('Number.ToText(-1234.5, "C", "")', "(\u00a41,234.50)"),
    ('Number.ToText(0.5, "P", "en-US")', "50.00%"),
    ('Number.ToText(0.5, "P", "")', "50.00 %"),
    ('Number.ToText(123.456, "E", "en-US")', "1.234560E+002"),
    ('Number.ToText(12345, "#,##0.00", "en-US")', "12,345.00"),
    ('Number.ToText(-5, "0.0;(0.0);zero", "en-US")', "(5.0)"),
    ('Number.ToText(0, "0.0;(0.0);zero", "en-US")', "zero"),
    ('Number.ToText(0.125, "F2", "en-US")', "0.13"),            # 15 digits first, then half up: no binary tie
    ('Number.ToText(-0.001, "F2", "en-US")', "0.00"),           # .NET Framework drops the sign of a zero
    ('Number.ToText(1/3, "G17", "en-US")', "0.33333333333333331"),
    ('Number.ToText(2.5, "0", "en-US")', "3"),
    ('Number.ToText(1234567, "#,,", "en-US")', "1"),
    ('Number.ToText(0.5, "r5", "en-US")', "0.5"),               # a Double's "R" ignores a precision
    ('Number.ToText(Number.NaN, "Z", "en-US")', "NaN"),          # NaN before the format is read
    ('Number.ToText(Number.PositiveInfinity, "R", "en-US")', "\u221e"),
    ('Number.ToText(Number.NegativeInfinity, null, "en-AU")', "-\u221e"),
    ('Number.ToText(7, "R", "en-US")', "7"),
])
def test_388_formats(expr, want):
    assert ev(expr) == want


@pytest.mark.parametrize("expr, want", [
    ('Number.ToText(255, "X4")', "00FF"),
    ('Number.ToText(-255, "x")', "ffffffffffffff01"),           # Int64's two's complement
    ('Number.ToText(-42, "D5")', "-00042"),
])
def test_388_x_and_d_format_the_int64(expr, want):
    assert ev(expr) == want


def test_388_x_and_d_need_a_whole_number():
    # Number.ConvertToText: (long)AsScientific64 must give the double back; the number is the detail
    for expr in ('Number.ToText(1.5, "x")', 'Number.ToText(Number.NaN, "D")', 'Number.ToText(1e19, "X")'):
        e = err(expr)
        assert (e.reason, e.message) == ("Expression.Error", "We expected an integer value."), expr


def test_388_a_bad_format_is_an_expression_error_with_the_format_as_detail():
    e = err('Number.ToText(1.5, "Z")')
    assert (e.reason, e.message, e.detail) == ("Expression.Error", "Format specifier was invalid.", "Z")
    assert ev('try Number.ToText(1.5, "Z") otherwise "caught"') == "caught"


def test_388_a_whole_double_past_15_digits_ignores_the_format():
    # DoubleNumberValue.ToString (code): ToDecimal().ToString("G"); .NET's own double "F2" would add ".00"
    # (a Double: the literal 1e21 is read as a decimal kind, whose "F2" keeps ".00")
    assert ev('Number.ToText(1000000000000000 * 1000000, "F2", "en-US")') == "1000000000000000000000"
    assert ev('Number.ToText(1e21, "F2", "en-US")') == "1000000000000000000000.00"


def test_388_r_with_a_precision_on_a_whole_number_is_refused():
    # an Int32 raises "Format specifier was invalid." and a Double writes "1" (measured); the kind isn't held
    e = refusal('Number.ToText(1, "R2")')
    assert e.reason == "Expression.Error" and "'R2'" in e.message and "isn't supported yet" in e.message


def test_388_r_and_a_nul_on_a_whole_number_is_refused_too():
    # Int32NumberValue maps only an exact "R" to "G"; "R" and a NUL reaches the native parser as "R": an Int32 raises
    # (number.cpp's NumberToString has no R case), a Double writes the number (review of 2f6d382)
    e = refusal('Number.ToText(5, "R#(0000)x")')
    assert e.reason == "Expression.Error" and "isn't supported yet" in e.message


def test_388_a_whole_double_past_a_long_is_net_s_decimal():
    # (decimal)double is VarDecFromR8: 1.273891091663345E+27 is 1273891091663340000000000000 on .NET Framework 4.8
    # (measured, fixtures/decimal_from_double_net48.tsv); an exact 15-digit rounding gives ...350000...
    assert ev("Text.From(1.273891091663345e27 * 1)") == "1273891091663340000000000000"
    assert ev('Number.ToText(1.273891091663345e27 * 1, "F2")') == "1273891091663340000000000000"


def test_388_promote_headers_writes_numbers_in_the_invariant_culture():
    # TableModule.cs GetOptions: the invariant culture unless a Culture is given or PromoteAllScalars (review of 2f6d382)
    t = '#table({"a", "b", "c"}, {{#infinity, -#infinity, 1.5}})'
    assert ev(f"Table.ColumnNames(Table.PromoteHeaders({t}))") == ["Infinity", "-Infinity", "1.5"]
    assert ev(f"Table.ColumnNames(Table.PromoteHeaders({t}, [PromoteAllScalars = false]))") == \
        ["Infinity", "-Infinity", "1.5"]
    assert ev(f'Table.ColumnNames(Table.PromoteHeaders({t}, [Culture = "en-US"]))') == ["\u221e", "-\u221e", "1.5"]


def test_388_text_from_rounds_17_digits_as_net_does():
    # 656696535413197 / 16 is 41043533463324.8125 exactly: 17 digits round its tie up, as .NET's _ecvt
    assert ev("Text.From(656696535413197 / 16)") == "41043533463324.813"
    assert ev('{Text.From(Number.PositiveInfinity), Text.From(Number.NaN)}', culture="en-US") == ["\u221e", "NaN"]


# --- Table.ColumnCount (TB9) ------------------------------------------------------------------------------------

def test_tb9_column_count():
    assert ev('{Table.ColumnCount(#table({"a", "b", "c"}, {})), Table.ColumnCount(#table({}, {})), '
              'Table.ColumnCount(#table({"a"}, {{error "x"}}))}') == [3, 0, 1]


def test_tb9_column_count_takes_a_table():
    assert err("Table.ColumnCount({1})").message == "We cannot convert a value of type List to type Table."
    assert err("Table.ColumnCount(null)").message == "We cannot convert the value null to type Table."


# --- #binary (TB10-TB12) ----------------------------------------------------------------------------------------

def test_tb11_list_of_bytes():
    assert ev("#binary({1, 2, 255, 0})").read() == b"\x01\x02\xff\x00"
    assert ev("#binary({})").read() == b""
    assert ev("#binary({2.0, 3})").read() == b"\x02\x03"


def test_tb12_text_is_base64():
    assert binary_bytes(ev('#binary("AQID")')) == b"\x01\x02\x03"   # eager, as Binary.FromText
    e = err('#binary("AQI")')
    assert (e.reason, e.message) == ("Expression.Error", "Invalid binary encoding.")


def test_tb11_items_are_read_lazily():
    assert ev('let b = #binary({1, error "e", 300, "a"}) in 7') == 7
    assert isinstance(ev('#binary({300})'), LazyBinary)


def test_tb11_item_errors_on_reading():
    e = err("#binary({1, 256})")
    assert (e.reason, e.message) == ("Expression.Error", "The number is out of range of a byte value.")
    assert err("#binary({-1})").message == "The number is out of range of a byte value."
    assert err("#binary({1.5})").message == "The number is out of range of a 64 bit integer value."
    assert err('#binary({"a"})').message == 'We cannot convert the value "a" to type Number.'
    assert err('#binary({error "boom"})').message == "boom"


@pytest.mark.parametrize("arg", ["null", "1", "true", "[a = 1]", "#date(2020, 1, 1)"])
def test_tb10_other_kinds_are_data_format_errors(arg):
    e = err(f"#binary({arg})")
    assert (e.reason, e.message) == ("DataFormat.Error", "We couldn't convert to Binary.")
