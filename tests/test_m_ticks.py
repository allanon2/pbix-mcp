"""The 100 ns tick types (pivot-studio #407, audit-m-ticks.md). Expected values from Desktop's code (audit rules cited)
until the NUC cases tk_p1-tk_p7 are measured; each value is computed in the test from the rule, never by eye."""
from __future__ import annotations

import datetime as dt
import math
import pickle

import pytest

from pbix_mcp.m import ticks as T
from pbix_mcp.m.values import MError, Refusal

S = T.TICKS_PER_SECOND


def _err(fn, *a):
    with pytest.raises(MError) as e:
        fn(*a)
    return e.value.message


# --- TK8: seconds to ticks, half to even on the double product -----------------------------------------------------

@pytest.mark.parametrize("s, ticks", [
    (0.00000015, 2),            # 1.5 -> 2 (half to even, IEEE product exactly 1.5)
    (0.00000005, 0),            # 0.5 -> 0
    (0.00000025, 2),            # 2.5 -> 2
    (3.1234567, 31_234_567),
])
def test_seconds_to_ticks(s, ticks):
    assert T.seconds_to_ticks(s) == ticks


# --- TK3, TK9: #time --------------------------------------------------------------------------------------------------

def test_time_keeps_the_seventh_digit():
    t = T.make_time(1, 2, 3.1234567)
    assert t.ticks == (3600 + 120 + 3) * S + 1_234_567
    assert (t.hour, t.minute, t.second, t.fraction) == (1, 2, 3, 1_234_567)


def test_time_24_00_is_its_own_value():
    t = T.make_time(24, 0, 0)
    assert t.ticks == T.TICKS_PER_DAY
    assert (t.hour, t.minute, t.second) == (0, 0, 0)              # TimeSpan.Hours is % 24
    assert t != T.make_time(0, 0, 0)                              # TK23
    assert len({t, T.make_time(0, 0, 0)}) == 2                     # TK25
    assert t > T.make_time(23, 59, 59.9999999)                     # TK24


@pytest.mark.parametrize("args", [(24, 0, 1), (24, 1, 0), (0, 60, 0), (0, 0, 60), (-1, 0, 0), (0, 0, 59.99999995)])
def test_time_out_of_range(args):
    assert _err(T.make_time, *args) == T.TIME_RANGE


def test_time_whole_parts_are_int32():
    assert _err(T.make_time, 1.5, 0, 0) == "The number is out of range of a 32 bit integer value."


def test_time_rounds_59_00000015_up():
    # IEEE: 59.00000015 * 1e7 = 590000001.5 -> 590000002 (half to even)
    assert T.make_time(0, 0, 59.00000015).ticks == T.seconds_to_ticks(59.00000015) == 590_000_002


# --- TK10, TK11: #datetime and #datetimezone --------------------------------------------------------------------------

def test_datetime_rounds_the_fraction_on_its_own():
    d = T.make_datetime(2020, 1, 1, 0, 0, 59.00000015)
    assert d.second == 59
    assert d.fraction == T.seconds_to_ticks(59.00000015 - 59) == 1      # 1.4999999820… -> 1, where #time gives 2


def test_datetime_fraction_rounding_to_a_whole_second_fails():
    assert T.seconds_to_ticks(59.99999995 - 59) == S
    assert _err(T.make_datetime, 2020, 1, 1, 0, 0, 59.99999995) == T.DATETIME_RANGE


@pytest.mark.parametrize("args", [(2020, 2, 30, 0, 0, 0), (2020, 1, 1, 24, 0, 0), (2020, 1, 1, 0, 0, 60),
                                  (2020, 1, 1, 0, 0, -1), (10000, 1, 1, 0, 0, 0)])
def test_datetime_out_of_range(args):
    assert _err(T.make_datetime, *args) == T.DATETIME_RANGE


def test_datetime_nan_second_is_refused():
    with pytest.raises(Refusal):
        T.make_datetime(2020, 1, 1, 0, 0, math.nan)


def test_datetimezone_offset_truncates_and_compares_on_utc():
    z = T.make_datetimezone(2020, 1, 1, 0, 0, 0, 5.99, 0)
    assert z.offset_minutes == 359
    assert T.make_datetimezone(2020, 1, 1, 0, 0, 0, -5.99, 0).offset_minutes == -359   # toward zero
    a = T.make_datetimezone(2020, 1, 1, 10, 0, 0, 10, 0)
    b = T.make_datetimezone(2020, 1, 1, 0, 0, 0, 0, 0)
    assert a == b and hash(a) == hash(b)                           # one instant, two offsets (TK23)
    assert a.hour == 10                                            # parts are the clock's (HL52)


def test_datetimezone_range():
    assert _err(T.make_datetimezone, 2020, 1, 1, 0, 0, 0, 14, 1) == T.DATETIMEZONE_RANGE
    # UTC past 9999 (TK4)
    assert _err(T.make_datetimezone, 9999, 12, 31, 23, 0, 0, -14, 0) == T.DATETIMEZONE_RANGE


# --- TK12: #duration --------------------------------------------------------------------------------------------------

def test_duration_parts_are_int32():
    assert _err(T.make_duration, 1.5, 0, 0, 0) == "The number is out of range of a 32 bit integer value."


def test_duration_range_and_nan():
    assert _err(T.make_duration, 10675200, 0, 0, 0) == T.DURATION_RANGE
    assert _err(T.make_duration, 0, 0, 0, math.nan) == T.DURATION_RANGE


def test_duration_min_value_and_ticks():
    assert T.make_duration(-10675199, -2, -48, -5.4775808).ticks == T.LONG_MIN
    assert T.make_duration(0, 0, 0, 0.00000015).ticks == 2
    d = T.make_duration(0, -1, 0, 0)
    assert (d.days, d.hours, d.minutes, d.seconds) == (0, -1, 0, 0)


# --- TK14-TK22: arithmetic --------------------------------------------------------------------------------------------

def test_time_plus_duration_wraps_both_ways():
    assert T.time_add(T.make_time(23, 0, 0), T.make_duration(0, 2, 0, 0)) == T.make_time(1, 0, 0)
    assert T.time_add(T.make_time(1, 0, 0), T.make_duration(0, -2, 0, 0)) == T.make_time(23, 0, 0)
    assert T.time_add(T.make_time(0, 0, 0), T.MDuration(1)).ticks == 1


def test_time_minus_time_is_never_wrapped():
    assert T.time_sub(T.make_time(1, 2, 3), T.make_time(1, 2, 4)) == T.MDuration(-S)
    assert T.time_sub(T.make_time(24, 0, 0), T.make_time(0, 0, 0)) == T.MDuration(0)


def test_duration_times_number_truncates():
    one = T.MDuration(S)
    assert T.duration_mul(one, 1 / 3).ticks == math.trunc(float(S) * (1 / 3)) == 3_333_333
    assert T.duration_mul(T.MDuration(-S), 1 / 3).ticks == -3_333_333
    assert T.duration_div(one, 3).ticks == 3_333_333
    assert T.duration_mul(one, 2 / 3).ticks == math.trunc(float(S) * (2 / 3)) == 6_666_666   # not 6666667
    assert _err(T.duration_mul, one, math.nan) == T.DURATION_RANGE
    assert _err(T.duration_div, one, 0) == T.DURATION_RANGE
    assert T.duration_ratio(T.MDuration(T.TICKS_PER_DAY), T.MDuration(12 * T.TICKS_PER_HOUR)) == 2.0
    assert T.duration_ratio(one, T.MDuration(0)) == math.inf


def test_negate_min_value_fails():
    assert _err(T.negate, T.MDuration(T.LONG_MIN)) == T.DURATION_RANGE
    assert T.negate(T.MDuration(5)) == T.MDuration(-5)


def test_datetimezone_add_checks_utc():
    z = T.make_datetimezone(9999, 12, 31, 0, 0, 0, -14, 0)
    assert _err(T.datetimezone_add, z, T.make_duration(0, 12, 0, 0)) == T.DATETIMEZONE_RANGE


def test_date_plus_negative_tick_floors():
    assert T.date_add(dt.date(2024, 1, 1), T.MDuration(-1)) == dt.date(2023, 12, 31)


def test_date_and_midnight_24_is_next_day():
    assert T.date_and_time(dt.date(2020, 1, 1), T.make_time(24, 0, 0)) == T.MDateTime.of(dt.date(2020, 1, 2))


# --- TK23-TK25: kinds never mix ---------------------------------------------------------------------------------------

def test_kinds_never_equal_or_ordered():
    assert T.MTime(5) != T.MDuration(5)
    with pytest.raises(TypeError):
        T.MTime(5) < T.MDuration(5)
    with pytest.raises(TypeError):
        T.MTime(5) < dt.time(0)                   # a missed site mixing Python's types fails loudly
    with pytest.raises(TypeError):
        T.MDateTime(0) != dt.datetime(1, 1, 1)


def test_sub_microsecond_values_differ():
    a, b = T.make_time(1, 2, 3.1234567), T.make_time(1, 2, 3.1234568)
    assert a != b and a < b and len({a, b}) == 2


def test_ticks_must_be_int():
    with pytest.raises(TypeError):
        T.MTime(1.0)
    with pytest.raises(TypeError):
        T.MTime(True)


# --- TK28, TK29: totals and parts -------------------------------------------------------------------------------------

def test_total_days_multiplies_by_the_reciprocal():
    d = T.make_duration(0, 3, 0, 0.000043)
    assert d.total_days() == float(d.ticks) * (1.0 / T.TICKS_PER_DAY)
    assert d.total_seconds() == float(d.ticks) * (1.0 / S)


def test_calculate_seconds_is_net_round():
    t = T.make_time(1, 2, 3.1234567)
    assert T.second_with_fraction(t) == T.net_round(float(31_234_567) * 1e-7, 7)
    assert T.net_round(2.5e-7, 7) == 2e-7                         # half to even on the scaled value
    assert T.net_round(1.5e-7, 7) == 2e-7 != round(1.5e-7, 7)     # scaled, not Python's exact decimal


# --- boundaries -------------------------------------------------------------------------------------------------------

def test_py_round_trips_at_microseconds():
    d = dt.datetime(2015, 11, 20, 10, 59, 0, 123456)
    assert T.MDateTime.from_py(d).to_py() == d
    assert T.MDateTime.from_py(d).ticks == T.make_datetime(2015, 11, 20, 10, 59, 0.123456).ticks
    z = dt.datetime(2020, 1, 1, 10, tzinfo=dt.timezone(dt.timedelta(hours=10)))
    assert T.MDateTimeZone.from_py(z).to_py() == z
    assert T.MDuration.from_py(dt.timedelta(microseconds=-1)).ticks == -10
    assert T.MDuration(-15).to_py() == dt.timedelta(microseconds=-1)   # truncated toward zero
    assert T.MTime(T.TICKS_PER_DAY).to_py() == dt.time(0)


def test_pickle():
    for v in (T.MTime(5), T.MDateTime(5), T.MDuration(-5), T.MDateTimeZone(10 ** 15, 60)):
        assert pickle.loads(pickle.dumps(v)) == v


# --- measured on Desktop 2.157 (NUC, 2026-12-10, pivot-studio m_probes tk_p1-tk_p7, case and row in each comment) ---

def test_measured_totals():
    d, e = T.make_duration(0, 3, 0, 0.000043), T.make_duration(0, 0, 0, 3.1234567)
    assert repr(d.total_days()) == "0.12500000049768517"           # tk_p7 0 (and Number.From, row 4)
    assert repr(e.total_seconds()) == "3.1234566999999998"         # tk_p7 1
    assert repr(e.total_hours()) == "0.000867626861111111"         # tk_p7 2
    assert repr(e.total_minutes()) == "0.05205761166666667"        # tk_p7 3


def test_measured_constructors():
    assert T.make_time(0, 0, 0.00000015).fraction == 2              # tk_p2 0: 00:00:00.0000002
    assert T.make_time(0, 0, 0.00000005).fraction == 0              # tk_p2 1
    assert T.make_time(0, 0, 59.00000015).fraction == 2             # tk_p2 2: 59.0000002
    assert T.make_datetime(2020, 1, 1, 0, 0, 59.00000015).fraction == 1   # tk_p2 3: 59.0000001
    assert T.make_time(0, 0, 0.00000025).fraction == 2              # tk_p2 8
    assert T.make_datetime(2020, 1, 1, 0, 0, 0.00000025).fraction == 2    # tk_p2 9
    assert T.make_duration(0, 0, 0, 0.00000015).ticks == 2          # tk_p3 3


def test_measured_operators():
    one = T.MDuration(S)
    assert T.time_sub(T.make_time(1, 2, 3), T.make_time(1, 2, 4)).ticks == -S          # tk_p4 0: -00:00:01
    assert T.duration_mul(one, 1 / 3).ticks == 3_333_333                                # tk_p4 1
    assert T.duration_mul(T.MDuration(-S), 1 / 3).ticks == -3_333_333                   # tk_p4 11
    assert T.duration_ratio(one, T.MDuration(0)) == math.inf                            # tk_p4 5: ∞
    assert T.date_add(dt.date(2024, 1, 1), T.make_duration(0, 0, 0, -0.0000001)) == dt.date(2023, 12, 31)  # tk_p4 10
    assert T.date_and_time(dt.date(2020, 1, 1), T.make_time(24, 0, 0)).date() == dt.date(2020, 1, 2)       # tk_p1 4
