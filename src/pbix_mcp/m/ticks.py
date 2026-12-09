"""M's time, datetime, datetimezone and duration values as whole 100 ns ticks, as Power Query holds them (.NET's
TimeSpan, DateTime and DateTimeOffset; pivot-studio #407, audit-m-ticks.md TK1-TK40).

Python's ``datetime`` types stop at 1 µs, so a seventh fractional digit was lost everywhere. These classes hold the
ticks themselves. They deliberately do **not** subclass Python's types: a site that still mixes one with a
``datetime``/``timedelta`` raises a ``TypeError`` instead of dropping the digit quietly. Python's types are reached only
through ``to_py``/``from_py`` at the named boundaries (the model load, zone rules, the clock, Python steps).

A date stays ``dt.date``: its ticks are whole days (TK1), so nothing is lost.
"""
from __future__ import annotations

import datetime as dt
import math
from typing import Any, ClassVar, Optional

TICKS_PER_MICROSECOND = 10
TICKS_PER_MILLISECOND = 10_000
TICKS_PER_SECOND = 10_000_000
TICKS_PER_MINUTE = 60 * TICKS_PER_SECOND
TICKS_PER_HOUR = 60 * TICKS_PER_MINUTE
TICKS_PER_DAY = 24 * TICKS_PER_HOUR
MAX_DATETIME_TICKS = 3_155_378_975_999_999_999          # DateTime.MaxValue.Ticks (TK2)
LONG_MIN, LONG_MAX = -(2 ** 63), 2 ** 63 - 1             # TimeSpan's range (TK5)
MAX_OFFSET_MINUTES = 14 * 60                             # DateTimeOffset.MaxOffset (TK4)
MAX_SECOND_FRACTION_TICKS = 9_999_999                    # ConvertSecondToTicks(0.9999999) (TK6)

TIME_RANGE = "The Time operation failed because the resulting value falls outside the range of allowed values."
DATETIME_RANGE = "The DateTime operation failed because the resulting value falls outside the range of allowed values."
DATETIMEZONE_RANGE = ("The DateTimeZone operation failed because the resulting value falls outside the range of "
                      "allowed values.")
DURATION_RANGE = ("The Duration operation failed because the resulting duration falls outside the range of allowed "
                  "values.")
DATE_RANGE = "The Date operation failed because the resulting value falls outside the range of allowed values."


def _range(message: str) -> Exception:
    from .values import MError
    return MError("Expression.Error", message)


def tdiv(a: int, b: int) -> int:
    """C#'s integer division: truncated toward zero (Python's ``//`` floors)."""
    q = abs(a) // abs(b)
    return q if (a < 0) == (b < 0) else -q


def trem(a: int, b: int) -> int:
    """C#'s ``%``: the remainder takes the dividend's sign."""
    return a - b * tdiv(a, b)


def seconds_to_ticks(seconds: float) -> int:
    """TK8, ``ConvertSecondToTicks``: ``(long)Math.Round(s * 1e7)`` on the double product, half to even (Python's
    ``round`` of a float is half to even too). The caller checks the range."""
    return round(float(seconds) * 1e7)


def _float_ticks_to_long(x: float, message: str) -> int:
    """``checked((long)x)``: truncated toward zero; NaN, the infinities and a value past a long raise ``message``."""
    if not math.isfinite(x):
        raise _range(message)
    n = math.trunc(x)
    if not LONG_MIN <= n <= LONG_MAX:
        raise _range(message)
    return n


class _Ticks:
    """A value of one kind, held as ticks. Equal, ordered and hashed on (kind, ticks) only (TK23-TK25): another kind
    is never equal and never ordered against it."""

    __slots__ = ("ticks",)
    ticks: int
    kind: ClassVar[str] = ""

    def __init__(self, ticks: int) -> None:
        if type(ticks) is not int:              # never a float or a bool: a float would lose ticks past 2^53
            raise TypeError(f"{type(self).__name__} needs int ticks, not {type(ticks).__name__}")
        object.__setattr__(self, "ticks", ticks)

    def __setattr__(self, name: str, value: Any) -> None:
        if name in ("_meta", "_m_type"):         # the metadata carriers' fields (values.py, MD6-MD8)
            object.__setattr__(self, name, value)
            return
        raise AttributeError(f"{type(self).__name__} is immutable")

    def _key(self) -> int:
        return self.ticks

    def __eq__(self, other: Any) -> bool:
        if isinstance(other, _Ticks):
            return self.kind == other.kind and self._key() == other._key()
        if isinstance(other, (dt.datetime, dt.time, dt.timedelta)):
            # a site still holding Python's types: fail, never compare at 1 µs (a plain date is another kind: False)
            raise TypeError(f"{type(self).__name__} compared with Python's {type(other).__name__} (#407)")
        return NotImplemented

    def __ne__(self, other: Any) -> bool:
        r = self.__eq__(other)
        return r if r is NotImplemented else not r

    def __hash__(self) -> int:
        return hash((self.kind, self._key()))

    def _cmp(self, other: Any) -> int:
        if not isinstance(other, _Ticks) or other.kind != self.kind:
            raise TypeError(f"can't order {self.kind} against {type(other).__name__}")
        a, b = self._key(), other._key()
        return (a > b) - (a < b)

    def __lt__(self, other: Any) -> bool:
        return self._cmp(other) < 0

    def __le__(self, other: Any) -> bool:
        return self._cmp(other) <= 0

    def __gt__(self, other: Any) -> bool:
        return self._cmp(other) > 0

    def __ge__(self, other: Any) -> bool:
        return self._cmp(other) >= 0

    def __reduce__(self) -> Any:
        return type(self), (self.ticks,)

    def __repr__(self) -> str:
        return f"{type(self).__name__}({self.ticks})"


def _clock_parts(ticks: int) -> tuple[int, int, int, int]:
    """Hour, minute, whole second and the fraction in ticks of a non-negative tick count within a day."""
    hour, rest = divmod(ticks, TICKS_PER_HOUR)
    minute, rest = divmod(rest, TICKS_PER_MINUTE)
    second, fraction = divmod(rest, TICKS_PER_SECOND)
    return hour, minute, second, fraction


class MTime(_Ticks):
    """TK3: a TimeSpan of ticks since midnight, 0 to 864e9 inclusive: 24:00 exists (``#time(24, 0, 0)``), its parts
    are 0:00 (``TimeSpan.Hours`` is ``% 24``), its ticks stay 864e9 for equality, ordering and ``Number.From``."""

    __slots__ = ()
    kind = "time"

    @property
    def hour(self) -> int:
        return _clock_parts(self.ticks)[0] % 24

    @property
    def minute(self) -> int:
        return _clock_parts(self.ticks)[1]

    @property
    def second(self) -> int:
        return _clock_parts(self.ticks)[2]

    @property
    def fraction(self) -> int:
        """The ticks below a whole second, 0 to 9 999 999."""
        return _clock_parts(self.ticks)[3]

    def to_py(self) -> dt.time:
        """Boundary only: a Python time, truncated to µs (24:00 is 00:00)."""
        h, m, s, f = _clock_parts(self.ticks % TICKS_PER_DAY)
        return dt.time(h, m, s, f // TICKS_PER_MICROSECOND)

    @classmethod
    def from_py(cls, t: dt.time) -> "MTime":
        return cls(((t.hour * 60 + t.minute) * 60 + t.second) * TICKS_PER_SECOND + t.microsecond * TICKS_PER_MICROSECOND)


class MDateTime(_Ticks):
    """TK2: a DateTime's ticks since 0001-01-01, 0 to MAX_DATETIME_TICKS."""

    __slots__ = ()
    kind = "datetime"

    def __init__(self, ticks: int) -> None:
        super().__init__(ticks)
        if not 0 <= ticks <= MAX_DATETIME_TICKS:
            raise _range(DATETIME_RANGE)

    def date(self) -> dt.date:
        return dt.date.fromordinal(self.ticks // TICKS_PER_DAY + 1)

    @property
    def time_of_day(self) -> int:
        return self.ticks % TICKS_PER_DAY

    @property
    def year(self) -> int:
        return self.date().year

    @property
    def month(self) -> int:
        return self.date().month

    @property
    def day(self) -> int:
        return self.date().day

    @property
    def hour(self) -> int:
        return _clock_parts(self.time_of_day)[0]

    @property
    def minute(self) -> int:
        return _clock_parts(self.time_of_day)[1]

    @property
    def second(self) -> int:
        return _clock_parts(self.time_of_day)[2]

    @property
    def fraction(self) -> int:
        return _clock_parts(self.time_of_day)[3]

    def to_py(self) -> dt.datetime:
        """Boundary only: a naive Python datetime, truncated to µs."""
        h, m, s, f = _clock_parts(self.time_of_day)
        return dt.datetime.combine(self.date(), dt.time(h, m, s, f // TICKS_PER_MICROSECOND))

    @classmethod
    def from_py(cls, d: dt.datetime) -> "MDateTime":
        return cls(date_ticks(d.date()) + MTime.from_py(d.time()).ticks)

    @classmethod
    def of(cls, day: dt.date, time_ticks: int = 0) -> "MDateTime":
        return cls(date_ticks(day) + time_ticks)


class MDateTimeZone(_Ticks):
    """TK4: a DateTimeOffset: the clock's DateTime ticks and an offset in whole minutes (|offset| <= 14 h); its UTC
    instant in DateTime's range too. Equal, ordered and hashed on the UTC instant (TK23-TK25); its parts are the
    clock's (HL52)."""

    __slots__ = ("offset_minutes",)
    kind = "datetimezone"

    def __init__(self, ticks: int, offset_minutes: int) -> None:
        super().__init__(ticks)
        if type(offset_minutes) is not int:
            raise TypeError("offset_minutes must be an int")
        object.__setattr__(self, "offset_minutes", offset_minutes)
        utc = ticks - offset_minutes * TICKS_PER_MINUTE
        if not (abs(offset_minutes) <= MAX_OFFSET_MINUTES and 0 <= ticks <= MAX_DATETIME_TICKS
                and 0 <= utc <= MAX_DATETIME_TICKS):
            raise _range(DATETIMEZONE_RANGE)

    @property
    def utc_ticks(self) -> int:
        return self.ticks - self.offset_minutes * TICKS_PER_MINUTE

    def _key(self) -> int:
        return self.utc_ticks

    def utcoffset(self) -> dt.timedelta:
        return dt.timedelta(minutes=self.offset_minutes)

    @property
    def clock(self) -> MDateTime:
        return MDateTime(self.ticks)

    def __getattr__(self, name: str) -> Any:     # year, month, …, fraction, date(): the clock's
        if name in ("year", "month", "day", "hour", "minute", "second", "fraction", "date", "time_of_day"):
            return getattr(self.clock, name)
        raise AttributeError(name)

    def __reduce__(self) -> Any:
        return type(self), (self.ticks, self.offset_minutes)

    def __repr__(self) -> str:
        return f"{type(self).__name__}({self.ticks}, {self.offset_minutes})"

    def to_py(self) -> dt.datetime:
        """Boundary only: an aware Python datetime at the same offset, truncated to µs."""
        return self.clock.to_py().replace(tzinfo=dt.timezone(dt.timedelta(minutes=self.offset_minutes)))

    @classmethod
    def from_py(cls, d: dt.datetime) -> "MDateTimeZone":
        off = d.utcoffset()
        if off is None or off % dt.timedelta(minutes=1):
            raise ValueError("an aware datetime with a whole-minute offset is needed")
        return cls(MDateTime.from_py(d.replace(tzinfo=None)).ticks, off // dt.timedelta(minutes=1))


class MDuration(_Ticks):
    """TK5: a TimeSpan: any signed 64-bit tick count."""

    __slots__ = ()
    kind = "duration"

    def __init__(self, ticks: int) -> None:
        super().__init__(ticks)
        if not LONG_MIN <= ticks <= LONG_MAX:
            raise _range(DURATION_RANGE)

    # TimeSpan's parts truncate toward zero and take the duration's sign
    @property
    def days(self) -> int:
        return tdiv(self.ticks, TICKS_PER_DAY)

    @property
    def hours(self) -> int:
        return trem(tdiv(self.ticks, TICKS_PER_HOUR), 24)

    @property
    def minutes(self) -> int:
        return trem(tdiv(self.ticks, TICKS_PER_MINUTE), 60)

    @property
    def seconds(self) -> int:
        return trem(tdiv(self.ticks, TICKS_PER_SECOND), 60)

    @property
    def fraction(self) -> int:
        return trem(self.ticks, TICKS_PER_SECOND)

    # TimeSpan.Total*: the ticks times a constant reciprocal, as .NET Framework does (TK28), never a division
    def total_days(self) -> float:
        return float(self.ticks) * (1.0 / TICKS_PER_DAY)

    def total_hours(self) -> float:
        return float(self.ticks) * (1.0 / TICKS_PER_HOUR)

    def total_minutes(self) -> float:
        return float(self.ticks) * (1.0 / TICKS_PER_MINUTE)

    def total_seconds(self) -> float:
        return float(self.ticks) * (1.0 / TICKS_PER_SECOND)

    def to_py(self) -> dt.timedelta:
        """Boundary only: a Python timedelta, truncated toward zero to µs."""
        return dt.timedelta(microseconds=tdiv(self.ticks, TICKS_PER_MICROSECOND))

    @classmethod
    def from_py(cls, d: dt.timedelta) -> "MDuration":
        return cls(((d.days * 86_400 + d.seconds) * 1_000_000 + d.microseconds) * TICKS_PER_MICROSECOND)


def of_py(v: Any) -> Any:
    """A boundary's Python value as M's: a naive datetime an MDateTime, an aware one an MDateTimeZone (whole-minute
    offset), a time an MTime, a timedelta an MDuration; a date, and any other value, as it is."""
    if isinstance(v, dt.datetime):
        return MDateTimeZone.from_py(v) if v.tzinfo is not None else MDateTime.from_py(v)
    if isinstance(v, dt.time):
        return MTime.from_py(v)
    if isinstance(v, dt.timedelta):
        return MDuration.from_py(v)
    return v


def date_ticks(day: dt.date) -> int:
    return (day.toordinal() - 1) * TICKS_PER_DAY


# --- the literal constructors (TK8-TK12) ----------------------------------------------------------------------------

def _int32(v: Any) -> int:
    from .dates import _int32 as as_int32  # C2's AsInteger32; imported late (dates imports the values)
    return as_int32(v)


def _double(v: Any) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        from .dates import cast_error
        raise cast_error(v, "Number")
    return float(v)


def make_time(hour: Any, minute: Any, second: Any) -> MTime:
    """TK9, ``#time``: Int32 hour and minute, a double second; 0 <= h < 24, 0 <= m < 60, 0 <= s < 60 or exactly
    (24, 0, 0); the second's ticks by TK8, and 6e8 ticks or more is the same error."""
    h, m, s = _int32(hour), _int32(minute), _double(second)
    if not ((0 <= h < 24 and 0 <= m < 60 and 0 <= s < 60) or (h == 24 and m == 0 and s == 0)):
        raise _range(TIME_RANGE)
    st = seconds_to_ticks(s)
    if st >= 60 * TICKS_PER_SECOND:
        raise _range(TIME_RANGE)
    return MTime(h * TICKS_PER_HOUR + m * TICKS_PER_MINUTE + st)


def _datetime_ticks(year: Any, month: Any, day: Any, hour: Any, minute: Any, second: Any, message: str) -> int:
    """TK10, ``ToDateTime``: five Int32 parts and a double second; a negative second fails; the fraction is rounded on
    its own (TK8 of ``s - Math.Truncate(s)``) and 1e7 ticks or more fails; then ``new DateTime(y, mo, d, h, mi, (int)s)``
    (out of range fails) plus the fraction."""
    y, mo, d, h, mi = (_int32(v) for v in (year, month, day, hour, minute))
    s = _double(second)
    if not s >= 0 or not math.isfinite(s):     # NaN and +inf: unsettled (code), see below
        if math.isnan(s) or s == math.inf:
            from .values import Refusal
            raise Refusal("Expression.Error", "#datetime's NaN or infinite second isn't measured (#407)")
        raise _range(message)
    whole = math.trunc(s)
    frac = seconds_to_ticks(s - whole)
    if frac >= TICKS_PER_SECOND or whole >= 60 or not (0 <= h < 24 and 0 <= mi < 60):
        raise _range(message)
    try:
        day_ticks = date_ticks(dt.date(y, mo, d))
    except (ValueError, OverflowError):
        raise _range(message) from None
    return day_ticks + h * TICKS_PER_HOUR + mi * TICKS_PER_MINUTE + whole * TICKS_PER_SECOND + frac


def make_datetime(year: Any, month: Any, day: Any, hour: Any, minute: Any, second: Any) -> MDateTime:
    return MDateTime(_datetime_ticks(year, month, day, hour, minute, second, DATETIME_RANGE))


def make_datetimezone(year: Any, month: Any, day: Any, hour: Any, minute: Any, second: Any,
                      offset_hours: Any, offset_minutes: Any) -> MDateTimeZone:
    """TK11: the clock as TK10; the offset ``(int)(hours * 60 + minutes)`` minutes, truncated toward zero."""
    # every argument is converted before the value is built (AsInteger32 ×5, AsScientific64 ×2, AsInteger32)
    year, month, day, hour, minute = (_int32(x) for x in (year, month, day, hour, minute))
    second, offset_hours, offset_minutes = _double(second), _double(offset_hours), _int32(offset_minutes)
    ticks = _datetime_ticks(year, month, day, hour, minute, second, DATETIME_RANGE)
    total = offset_hours * 60 + offset_minutes
    if not math.isfinite(total) or abs(math.trunc(total)) > MAX_OFFSET_MINUTES:
        raise _range(DATETIMEZONE_RANGE)
    return MDateTimeZone(ticks, math.trunc(total))


def make_duration(days: Any, hours: Any, minutes: Any, seconds: Any) -> MDuration:
    """TK12, ``#duration``: Int32 days, hours and minutes, a double second; the sum in a checked context, so an
    overflow, a NaN or an infinite second fails with Duration_OutOfRangeError."""
    d, h, m, s = _int32(days), _int32(hours), _int32(minutes), _double(seconds)
    if not math.isfinite(s):
        raise _range(DURATION_RANGE)
    st = round(s * 1e7)
    if not LONG_MIN <= st <= LONG_MAX:
        raise _range(DURATION_RANGE)
    total = 0
    for part in (d * TICKS_PER_DAY, h * TICKS_PER_HOUR, m * TICKS_PER_MINUTE, st):
        total += part                           # C#'s checked sum, left to right: each partial sum is a long
        if not LONG_MIN <= total <= LONG_MAX:
            raise _range(DURATION_RANGE)
    return MDuration(total)


# --- arithmetic (TK14-TK22) ------------------------------------------------------------------------------------------

def time_add(t: MTime, d: MDuration) -> MTime:
    """TK14: ``(time + duration) % 864e9``, plus 864e9 when negative: wraps both ways."""
    r = trem(t.ticks + d.ticks, TICKS_PER_DAY)
    return MTime(r + TICKS_PER_DAY if r < 0 else r)


def negate(d: MDuration) -> MDuration:
    """TK21: ``TimeSpan.Negate``: MinValue has no negation."""
    if d.ticks == LONG_MIN:
        raise _range(DURATION_RANGE)
    return MDuration(-d.ticks)


def time_sub(t: MTime, other: Any) -> Any:
    """TK14 (``time - duration`` = ``time + (-duration)``) and TK15 (``time - time`` = a duration of the C# remainder of
    the difference, never wrapped)."""
    if isinstance(other, MDuration):
        return time_add(t, negate(other))
    return MDuration(trem(t.ticks - other.ticks, TICKS_PER_DAY))


def datetime_add(a: MDateTime, d: MDuration) -> MDateTime:
    """TK16: ``DateTime.Add``."""
    return MDateTime(a.ticks + d.ticks)


def datetimezone_add(a: MDateTimeZone, d: MDuration) -> MDateTimeZone:
    """TK17: the clock moved, the offset kept, the UTC instant checked again."""
    t = a.ticks + d.ticks
    if not 0 <= t <= MAX_DATETIME_TICKS:
        raise _range(DATETIMEZONE_RANGE)
    return MDateTimeZone(t, a.offset_minutes)


def date_add(day: dt.date, d: MDuration) -> dt.date:
    """TK18: ``DateTime.Add`` then ``.Date``: the time part floors."""
    t = date_ticks(day) + d.ticks
    if not 0 <= t <= MAX_DATETIME_TICKS:
        raise _range(DATE_RANGE)
    return dt.date.fromordinal(t // TICKS_PER_DAY + 1)


def duration_add(a: MDuration, b: MDuration) -> MDuration:
    """TK19: TimeSpan ``+``; MinValue is a valid result."""
    return MDuration(a.ticks + b.ticks)


def duration_mul(d: MDuration, n: float) -> MDuration:
    """TK20: ``checked((long)((double)ticks * n))``: truncated toward zero."""
    return MDuration(_float_ticks_to_long(float(d.ticks) * float(n), DURATION_RANGE))


def duration_div(d: MDuration, n: float) -> MDuration:
    """TK20: ``checked((long)((double)ticks / n))``; ÷ 0 is ±∞ (or NaN), so the range error."""
    n = float(n)
    if n == 0:
        raise _range(DURATION_RANGE)
    return MDuration(_float_ticks_to_long(float(d.ticks) / n, DURATION_RANGE))


def duration_ratio(a: MDuration, b: MDuration) -> float:
    """TK20: ``(double)ticks / (double)ticks``: a number; ÷ a zero duration is IEEE's ±∞ or NaN (hyp)."""
    x, y = float(a.ticks), float(b.ticks)
    if y == 0:
        return math.nan if x == 0 else math.copysign(math.inf, x)
    return x / y


def date_and_time(day: dt.date, t: MTime) -> MDateTime:
    """TK22: ``date & time`` and ``time & date``: the date's ticks plus the time's (24:00 is the next day)."""
    return MDateTime(date_ticks(day) + t.ticks)


# --- parts (TK29) ----------------------------------------------------------------------------------------------------

def net_round(value: float, digits: int) -> float:
    """.NET Framework's ``Math.Round(double, digits)`` (InternalRound): scale by 10^digits, round half to even, scale
    back; a value of 1e16 or more is returned as it is. Not Python's ``round(x, n)``, which rounds the decimal
    expansion exactly."""
    if abs(value) >= 1e16:
        return value
    p = 10.0 ** digits
    return round(value * p) / p


def calculate_seconds(ticks_in_minute: int) -> float:
    """``CalculateSeconds`` (DurationValue.cs 109-112): ``Math.Round(remainder.TotalSeconds, 7)``, TotalSeconds being
    the ticks times 1e-7 (TK28's multiply)."""
    return net_round(float(ticks_in_minute) * (1.0 / TICKS_PER_SECOND), 7)


def second_with_fraction(v: Any) -> float:
    """Time.Second, DateTime's and DateTimeZone's Second, from the ticks below the minute."""
    if isinstance(v, MDuration):
        return calculate_seconds(trem(v.ticks, TICKS_PER_MINUTE))
    return calculate_seconds((v.ticks if isinstance(v, MTime) else v.time_of_day) % TICKS_PER_MINUTE)


def timespan_text(ticks: int) -> str:
    """TimeSpan's constant ("c") text: [-][d.]hh:mm:ss[.fffffff] (measured tk_p3, tk_p4)."""
    sign = "-" if ticks < 0 else ""
    days, rest = divmod(abs(ticks), TICKS_PER_DAY)
    hours, rest = divmod(rest, TICKS_PER_HOUR)
    minutes, rest = divmod(rest, TICKS_PER_MINUTE)
    seconds, fraction = divmod(rest, TICKS_PER_SECOND)
    text = f"{sign}{f'{days}.' if days else ''}{hours:02d}:{minutes:02d}:{seconds:02d}"
    return text + (f".{fraction:07d}" if fraction else "")


def fraction_digits(fraction: int, digits: int = 7) -> str:
    """The ticks below a second written with ``digits`` places (TK30, TK31's ``fffffff``)."""
    return f"{fraction:07d}"[:digits]


def is_temporal(v: Any) -> Optional[str]:
    return v.kind if isinstance(v, _Ticks) else None
