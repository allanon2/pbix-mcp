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


@pytest.mark.parametrize("fmt", ["F2", "G", "N", "E3", "D", "D5", "X", "x4", "0.00", "", "RR"])
def test_tb4_other_formats_are_refused_by_name(fmt):
    e = refusal(f'Number.ToText(12, "{fmt}")')
    assert e.reason == "Expression.Error" and f"'{fmt}'" in e.message and "isn't supported yet" in e.message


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
