"""Text with one format to a date, time and offset as .NET Framework's ``DateTimeOffset.TryParseExact`` and
``DateTime.TryParseExact`` read it: the parse ``DateTimeZone.FromText``, ``DateTime.FromText`` and ``Date.FromText``
run when their options carry a Format, and ``Time.From``'s time patterns (pivot-studio #381, #385), after Power
Query's own check of the format (``format_problem``). Checked on the NUC 2026-12-04 against .NET Framework: 20,693
texts and formats as a DateTimeOffset, the same and 148 more as a DateTime with two styles (41,682).

A Python port of .NET Framework 4.8's strict parse (microsoft/referencesource, ``mscorlib/system``:
``globalization/datetimeparse.cs`` ``TryParseExact``, ``DoStrictParse``, ``ParseByFormat``, ``ParseTimeZoneOffset``,
``ParseSign``, ``ParseDigits``, ``ParseFractionExact``, ``TryParseQuoteString``, ``CheckNewValue``,
``CheckDefaultDateTime``, ``GetDateTimeNow``, ``ExpandPredefinedFormat``, ``GetTimeZoneName``, ``MatchWord``, the
month, day, era and time-mark matchers, ``DateTimeOffsetTimeZonePostProcessing`` and ``__DTString``;
``globalization/datetimeformat.cs`` ``GetRealFormat``; ``datetimeoffset.cs`` ``TryParseExact`` and
``ValidateStyles``; ``globalization/gregoriancalendar.cs`` and ``calendar.cs`` ``ToFourDigitYear`` and
``TryToDateTime``). MIT License, Copyright (c) Microsoft Corporation; see THIRD_PARTY_NOTICES.md. Desktop's refresh
runs on .NET Framework (4.0.30319.42000 on the NUC), so the Framework's code is ported, not .NET 8's: their strict
parses differ (.NET 8 has fast paths for "O" and "R" and matches U+00A0 and U+202F for a space).

The culture's fields are Windows' (``dtparse.CULTURE_DATA``; measured on the NUC 2026-12-04 for en-US, en-AU, en
and the invariant culture: no genitive or leap month names, no spaces in names, 12 months, TwoDigitYearMax 2049).
"""
from __future__ import annotations

import datetime as dt
import math
import re
from dataclasses import dataclass
from typing import Callable, Optional

from . import dtparse

TICKS_PER_SECOND = 10_000_000
TICKS_PER_MINUTE = 60 * TICKS_PER_SECOND
TICKS_PER_DAY = 86_400 * TICKS_PER_SECOND
MAX_TICKS = 3_155_378_975_999_999_999          # DateTime.MaxValue.Ticks
_MAX_OFFSET = 14 * 60 * TICKS_PER_MINUTE        # DateTimeOffset.MaxOffset
_GMT, _ZULU = "GMT", "Z"
_ROUNDTRIP = "yyyy'-'MM'-'dd'T'HH':'mm':'ss.fffffffK"
_RFC1123 = "ddd, dd MMM yyyy HH':'mm':'ss 'GMT'"
_SORTABLE = "yyyy'-'MM'-'dd'T'HH':'mm':'ss"
_UNIVERSAL_SORTABLE = "yyyy'-'MM'-'dd HH':'mm':'ss'Z'"
# Calendar.TwoDigitYearMax: 2049 in every culture held here, the invariant one included (measured 2026-12-04;
# dtparse's lenient parse still refuses an invariant two-digit year, as it was written before this was measured)
_TWO_DIGIT_YEAR_MAX = 2049
_DAYS_TO_MONTH_365 = (0, 31, 59, 90, 120, 151, 181, 212, 243, 273, 304, 334, 365)
_DAYS_TO_MONTH_366 = (0, 31, 60, 91, 121, 152, 182, 213, 244, 274, 305, 335, 366)


class FormatError(Exception):
    """.NET's FormatException out of TryParseExact (GetRealFormat's unknown standard format): the Mashup engine
    catches only ArgumentException there, so Desktop's refresh fails ("Input string was not in a correct format.")."""


@dataclass
class Parsed:
    """A parse's result: the wall time as DateTime ticks, and the offset in ticks (None: the text had none, so it
    takes the machine's local offset of that wall time, DateTimeOffsetTimeZonePostProcessing)."""
    ticks: int
    offset: Optional[int]
    time_only: bool = False                      # bTimeOnly: the text gave no year, month or day


def _int32(x: int) -> int:
    """C#'s unchecked int arithmetic (ParseDigits accumulates in an int)."""
    x &= 0xFFFFFFFF
    return x - (1 << 32) if x >= 1 << 31 else x


class _S:
    """__DTString: the text (or the format) with an index that starts before the first character."""
    __slots__ = ("v", "i", "n")

    def __init__(self, v: str) -> None:
        self.v, self.i, self.n = v, -1, len(v)

    def get_next(self) -> bool:
        self.i += 1
        return self.i < self.n

    def char(self) -> str:
        return self.v[self.i]

    def match_char(self, ch: str) -> bool:
        self.i += 1
        if self.i >= self.n:
            return False                         # the index stays past the end, as .NET's does
        if self.v[self.i] == ch:
            return True
        self.i -= 1
        return False

    def match_str(self, s: str) -> bool:
        self.i += 1                              # not undone on a failure, as .NET's Match(String)
        if self.i >= self.n:
            return False
        if len(s) > self.n - self.i:
            return False
        if self.v[self.i:self.i + len(s)] == s:  # CompareOptions.Ordinal
            self.i += len(s) - 1
            return True
        return False

    def match_word(self, target: str) -> bool:
        """MatchSpecifiedWord: the next len(target) characters equal it, ignoring case (no word boundary)."""
        if self.i + len(target) > self.n:
            return False
        return dtparse._same(self.v[self.i:self.i + len(target)], target)

    def repeat(self) -> int:
        ch, p = self.v[self.i], self.i + 1
        while p < self.n and self.v[p] == ch:
            p += 1
        count, self.i = p - self.i, p - 1
        return count

    def next_digit(self) -> bool:
        self.i += 1
        return self.i < self.n and "0" <= self.v[self.i] <= "9"


def _digits(s: _S, lo: int, hi: Optional[int] = None) -> Optional[int]:
    """ParseDigits: one digit means one or two; otherwise exactly that many (both overloads)."""
    if hi is None:
        lo, hi = (1, 2) if lo == 1 else (lo, lo)
    start, result, count = s.i, 0, 0
    while count < hi:
        if not s.next_digit():
            s.i -= 1
            break
        result = _int32(result * 10 + ord(s.v[s.i]) - 48)
        count += 1
    if count < lo:
        s.i = start
        return None
    return result


def _fraction(s: _S, max_len: int) -> tuple[bool, float]:
    """ParseFractionExact: (all max_len digits read, the value); no digit leaves the value 0."""
    if not s.next_digit():
        s.i -= 1
        return False, 0.0
    result, n = float(ord(s.v[s.i]) - 48), 1
    while n < max_len:
        if not s.next_digit():
            s.i -= 1
            break
        result = result * 10 + (ord(s.v[s.i]) - 48)
        n += 1
    return n == max_len, result / math.pow(10, n)


def _offset(s: _S, length: int) -> Optional[int]:
    """ParseTimeZoneOffset: "z" and "zz" a sign and hours; "zzz" (and "K") a sign, hours, an optional ':' and two
    digits of minutes. The hours aren't bounded here (the post-processing's ±14:00 check is)."""
    if not s.get_next():                         # ParseSign
        return None
    ch = s.char()
    if ch not in "+-":
        return None
    positive = ch == "+"
    if length in (1, 2):
        hours = _digits(s, length)
        if hours is None:
            return None
        minutes = 0
    else:
        hours = _digits(s, 1)
        if hours is None:
            return None
        if not s.match_str(":"):
            s.i -= 1
        minutes = _digits(s, 2)
        if minutes is None:
            return None
    if minutes < 0 or minutes >= 60:
        return None
    ticks = (hours * 60 + minutes) * TICKS_PER_MINUTE   # new TimeSpan(hours, minutes, 0)
    return ticks if positive else -ticks


def _longest(s: _S, names: tuple[str, ...], first: int) -> Optional[int]:
    """The month and day matchers: of the names matching here, the longest (the first of equals); its number."""
    best, result = 0, None
    if s.get_next():
        for k, name in enumerate(names):
            if name and s.match_word(name) and len(name) > best:
                best, result = len(name), k + first
    if result is None:
        return None
    s.i += best - 1
    return result


def _time_mark(s: _S, c: dtparse.DateCulture, abbreviated: bool) -> Optional[str]:
    if abbreviated:                              # MatchAbbreviatedTimeMark: the designators' first characters
        if s.get_next():
            if s.char() == c.am[0]:
                return "AM"
            if s.char() == c.pm[0]:
                return "PM"
        return None
    result = "AM" if not c.am else None          # MatchTimeMark
    if not c.pm:
        result = "PM"
    if s.get_next():
        for name, mark in ((c.am, "AM"), (c.pm, "PM")):
            if name and s.match_word(name):
                s.i += len(name) - 1
                return mark
        s.i -= 1
    return result


def _era(s: _S, c: dtparse.DateCulture) -> Optional[int]:
    """MatchEraName over GregorianCalendar.Eras ({1}): the era's name, then its abbreviation."""
    if s.get_next():
        for name in (c.eras[0], c.abbr_eras[0]):
            if s.match_word(name):
                s.i += len(name) - 1
                return 1
    return None


def _quoted(fmt: str, pos: int) -> Optional[tuple[str, int]]:
    """TryParseQuoteString: the run up to the matching quote, a backslash escaping the next character; the length
    taken with both quotes."""
    begin, quote, pos, out = pos, fmt[pos], pos + 1, []
    while pos < len(fmt):
        ch = fmt[pos]
        pos += 1
        if ch == quote:
            return "".join(out), pos - begin
        if ch == "\\":
            if pos < len(fmt):
                out.append(fmt[pos])
                pos += 1
            else:
                return None
        else:
            out.append(ch)
    return None


def _match_time_zone_name(s: _S) -> bool:
    """GetTimeZoneName: MatchWord "GMT" then "Z": ignoring case, and not followed by a letter."""
    for target in (_GMT, _ZULU):
        if len(target) > s.n - s.i:
            continue
        if not dtparse._same(s.v[s.i:s.i + len(target)], target):
            continue
        nxt = s.i + len(target)
        if nxt < s.n and s.v[nxt].isalpha():
            continue
        s.i = nxt
        return True
    return False


class _Fail(Exception):
    pass


@dataclass
class _Result:
    year: int = -1
    month: int = -1
    day: int = -1
    hour: int = -1
    minute: int = -1
    second: int = -1
    era: int = -1
    fraction: float = -1.0
    offset: Optional[int] = None                 # ParseFlags.TimeZoneUsed with timeZoneOffset
    month_name: bool = False
    rfc1123: bool = False
    utc_sort: bool = False
    day_of_week: int = -1                        # ParsingInfo.dayOfWeek
    two_digit_year: bool = False                 # ParsingInfo.fUseTwoDigitYear
    hour12: bool = False                         # ParsingInfo.fUseHour12
    time_mark: Optional[str] = None              # ParsingInfo.timeMark


def _check(current: int, new: int) -> int:
    """CheckNewValue: a part given twice must agree."""
    if current == -1:
        return new
    if new != current:
        raise _Fail
    return current


def _set_offset(r: _Result, ticks: int) -> None:
    if r.offset is not None and ticks != r.offset:
        raise _Fail                              # Format_RepeatDateTimePattern
    r.offset = ticks


def _by_format(s: _S, f: _S, r: _Result, c: dtparse.DateCulture) -> bool:
    """ParseByFormat: one format token against the text. False is a failed parse (raised as _Fail)."""
    ch = f.char()
    if ch == "y":
        n = f.repeat()
        if n <= 2:
            r.two_digit_year = True
        v = _digits(s, n)
        if v is None:
            raise _Fail
        r.year = _check(r.year, v)
    elif ch == "M":
        n = f.repeat()
        if n <= 2:
            v = _digits(s, n)
        else:
            names = c.abbr_months if n == 3 else c.months
            v = _longest(s, names, 1)
            r.month_name = True
        if v is None:
            raise _Fail
        r.month = _check(r.month, v)
    elif ch == "d":
        n = f.repeat()
        if n <= 2:
            v = _digits(s, n)
            if v is None:
                raise _Fail
            r.day = _check(r.day, v)
        else:
            v = _longest(s, c.abbr_days if n == 3 else c.days, 0)
            if v is None:
                raise _Fail
            r.day_of_week = _check(r.day_of_week, v)
    elif ch == "g":
        f.repeat()
        v = _era(s, c)
        if v is None:
            raise _Fail
        r.era = v
    elif ch in "hHms":
        if ch == "h":
            r.hour12 = True
        n = f.repeat()
        v = _digits(s, 1 if n < 2 else 2)
        if v is None:
            raise _Fail
        if ch in "hH":
            r.hour = _check(r.hour, v)
        elif ch == "m":
            r.minute = _check(r.minute, v)
        else:
            r.second = _check(r.second, v)
    elif ch in "fF":
        n = f.repeat()
        if n > 7:                                # DateTimeFormat.MaxSecondsFractionDigits
            raise _Fail
        ok, v = _fraction(s, n)
        if not ok and ch == "f":
            raise _Fail
        if r.fraction < 0:
            r.fraction = v
        elif v != r.fraction:
            raise _Fail
    elif ch == "t":
        n = f.repeat()
        mark = _time_mark(s, c, n == 1)
        if mark is None:
            raise _Fail
        if r.time_mark is None:
            r.time_mark = mark
        elif r.time_mark != mark:
            raise _Fail
    elif ch == "z":
        n = f.repeat()
        v = _offset(s, n)
        if v is None:
            raise _Fail
        _set_offset(r, v)
    elif ch == "Z":
        if r.offset is not None and r.offset != 0:
            raise _Fail
        r.offset = 0
        s.i += 1
        if not _match_time_zone_name(s):
            raise _Fail
        s.i -= 1
    elif ch == "K":
        if s.match_char("Z"):
            if r.offset is not None and r.offset != 0:
                raise _Fail
            r.offset = 0
        elif s.match_char("+") or s.match_char("-"):
            s.i -= 1
            v = _offset(s, 3)
            if v is None:
                raise _Fail
            _set_offset(r, v)
    elif ch == ":":
        if ((len(c.time_sep) > 1 and c.time_sep[0] == ":") or not s.match_char(":")) and not s.match_str(c.time_sep):
            raise _Fail
    elif ch == "/":
        if ((len(c.date_sep) > 1 and c.date_sep[0] == "/") or not s.match_char("/")) and not s.match_str(c.date_sep):
            raise _Fail
    elif ch in "\"'":
        q = _quoted(f.v, f.i)
        if q is None:
            raise _Fail                          # Format_BadQuote
        text, n = q
        f.i += n - 1
        for x in text:                           # AllowInnerWhite is never set here
            if not s.match_char(x):
                raise _Fail
        if (r.rfc1123 and text == _GMT) or (r.utc_sort and text == _ZULU):
            r.offset = 0
    elif ch == "%":
        if f.i >= f.n - 1 or f.v[f.i + 1] == "%":
            raise _Fail                          # Format_BadFormatSpecifier
    elif ch == "\\":
        if not f.get_next():
            raise _Fail
        if not s.match_char(f.char()):
            raise _Fail
    elif ch == ".":
        if not s.match_char(ch):
            if f.get_next() and f.match_char("F"):
                f.repeat()                       # ".F…" with no dot: the fraction is optional
                return True
            raise _Fail
    elif ch == " ":
        if not s.match_char(ch):                 # AllowInnerWhite and AllowTrailingWhite are never set here
            raise _Fail
    elif f.match_word(_GMT):
        f.i += len(_GMT) - 1
        r.offset = 0
        if not s.match_str(_GMT):
            raise _Fail
    elif not s.match_char(ch):
        raise _Fail
    return True


def _is_leap(y: int) -> bool:
    return y % 4 == 0 and (y % 100 != 0 or y % 400 == 0)


def _date_ticks(y: int, m: int, d: int, hh: int, mm: int, ss: int) -> Optional[int]:
    """GregorianCalendar.TryToDateTime (era 0 or 1): DateTime.TryCreate's checks, then the ticks."""
    if not (1 <= y <= 9999 and 1 <= m <= 12):
        return None
    days = _DAYS_TO_MONTH_366 if _is_leap(y) else _DAYS_TO_MONTH_365
    if not 1 <= d <= days[m] - days[m - 1]:
        return None
    if not (0 <= hh < 24 and 0 <= mm < 60 and 0 <= ss < 60):
        return None
    yy = y - 1
    n = yy * 365 + yy // 4 - yy // 100 + yy // 400 + days[m - 1] + d - 1
    return n * TICKS_PER_DAY + (hh * 3600 + mm * 60 + ss) * TICKS_PER_SECOND


def ticks_to_ymd(ticks: int) -> tuple[int, int, int]:
    d = dt.date.fromordinal(ticks // TICKS_PER_DAY + 1)
    return d.year, d.month, d.day


def _expand(fmt: str, c: dtparse.DateCulture, r: _Result, capture: bool) -> tuple[str, dtparse.DateCulture]:
    """ExpandPredefinedFormat and GetRealFormat: a one-character format is a standard one; "o", "r", "s" and "u"
    read with the invariant culture (their quoted "GMT" and "Z" set the offset only for a DateTimeOffset); "U" (a
    DateTime only) is the full pattern read as UTC; any other character throws FormatException."""
    ch = fmt[0]
    if ch in "oOrRsu":
        c = dtparse.CULTURE_DATA[""]
        r.rfc1123 = capture and ch in "rR"
        r.utc_sort = capture and ch == "u"
    if ch == "U":
        r.offset = 0                             # TimeZoneUsed, TimeZoneUtc, offset zero
    real = {
        "d": c.short_date, "D": c.long_date, "f": f"{c.long_date} {c.short_time}", "F": c.full_date_time,
        "g": f"{c.short_date} {c.short_time}", "G": f"{c.short_date} {c.long_time}", "m": c.month_day,
        "M": c.month_day, "o": _ROUNDTRIP, "O": _ROUNDTRIP, "r": _RFC1123, "R": _RFC1123, "s": _SORTABLE,
        "t": c.short_time, "T": c.long_time, "u": _UNIVERSAL_SORTABLE, "U": c.full_date_time, "y": c.year_month,
        "Y": c.year_month,
    }.get(ch)
    if real is None:
        raise FormatError(fmt)
    return real, c


def try_parse_exact(text: str, fmt: str, culture: str, now_ticks: Callable[[Optional[int]], int], *,
                    datetime: bool = False, no_current_date_default: bool = False) -> Optional[Parsed]:
    """DateTimeOffset.TryParseExact(text, fmt, culture, AssumeLocal): None when the text doesn't follow the format.

    ``now_ticks(offset)`` is GetDateTimeNow's wall clock in ticks: with the text's offset, UTC now plus it; with
    None, the machine's local now. It is called only when the format leaves out the date (or part of it).
    The style AssumeLocal is dropped by DateTimeOffset.ValidateStyles, so the strict parse runs with none.

    ``datetime``: DateTime.TryParseExact instead (no CaptureOffset): "U" is allowed, a date without a year may take
    an offset, and now is always local; ``no_current_date_default`` is the style of that name. The caller does
    DetermineTimeZoneAdjustments with ``Parsed.time_only`` (AdjustTimeZoneToLocal when an offset was read)."""
    capture = not datetime
    c = dtparse.CULTURE_DATA[culture]
    if len(text) == 0 or len(fmt) == 0:
        return None                              # Format_BadDateTime, Format_BadFormatSpecifier
    r = _Result()
    if len(fmt) == 1:
        if capture and fmt == "U":
            return None                          # not allowed for a DateTimeOffset
        fmt, c = _expand(fmt, c, r, capture)
    s, f = _S(text), _S(fmt)
    try:
        while f.get_next():
            _by_format(s, f, r, c)
    except _Fail:
        return None
    if s.i < s.n - 1:
        return None                              # text left over
    if r.two_digit_year:
        if r.year >= 100:
            return None
        if r.year >= 0:                          # ToFourDigitYear (Calendar's, below 100)
            r.year = (_TWO_DIGIT_YEAR_MAX // 100 - (1 if r.year > _TWO_DIGIT_YEAR_MAX % 100 else 0)) * 100 + r.year
    if r.hour12:
        if r.time_mark is None:
            r.time_mark = "AM"
        if r.hour > 12:
            return None
        if r.time_mark == "AM":
            if r.hour == 12:
                r.hour = 0
        else:
            r.hour = 12 if r.hour == 12 else r.hour + 12
    elif (r.time_mark == "AM" and r.hour >= 12) or (r.time_mark == "PM" and r.hour < 12):
        return None
    time_only = r.year == -1 and r.month == -1 and r.day == -1
    # CheckDefaultDateTime, for a DateTimeOffset: a month or day with no year can't take an offset
    if capture and (r.month != -1 or r.day != -1) and r.year == -1 and r.offset is not None:
        return None
    if r.year == -1 or r.month == -1 or r.day == -1:
        y, m, d = ticks_to_ymd(now_ticks(r.offset if capture else None))   # GetDateTimeNow: local for a DateTime
        if r.month == -1 and r.day == -1:
            if r.year == -1:
                r.year, r.month, r.day = (1, 1, 1) if no_current_date_default else (y, m, d)
            else:
                r.month = r.day = 1
        else:
            if r.year == -1:
                r.year = y
            if r.month == -1:
                r.month = 1
            if r.day == -1:
                r.day = 1
    r.hour = 0 if r.hour == -1 else r.hour
    r.minute = 0 if r.minute == -1 else r.minute
    r.second = 0 if r.second == -1 else r.second
    if r.era not in (-1, 0, 1):
        return None
    ticks = _date_ticks(r.year, r.month, r.day, r.hour, r.minute, r.second)
    if ticks is None:
        return None                              # Format_BadDateTimeCalendar
    if r.fraction > 0:
        ticks += round(r.fraction * TICKS_PER_SECOND)   # Math.Round: half to even, as Python's round
    if r.day_of_week != -1:
        if r.day_of_week != (ticks // TICKS_PER_DAY + 1) % 7:   # day 0 (0001-01-01) is a Monday
            return None
    if not capture:
        return Parsed(ticks, r.offset, time_only)
    if r.offset is not None:
        utc = ticks - r.offset
        if utc < 0 or utc > MAX_TICKS:
            return None                          # Format_UTCOutOfRange
        if not -_MAX_OFFSET <= r.offset <= _MAX_OFFSET:
            return None                          # Format_OffsetOutOfRange
    return Parsed(ticks, r.offset, time_only)


# --- Power Query's check of a format before the parse (DateTimeFormat.ValidateFormat, HL69) ----------------------

# The custom specifiers' longest runs, in the order Power Query's table lists them (its regex's alternatives)
_CUSTOM_RUNS = (("d", 4), ("f", 7), ("F", 7), ("g", 2), ("h", 2), ("H", 2), ("K", 1), ("m", 2), ("M", 4), ("s", 2),
                ("t", 2), ("y", 5), ("z", 3), (":", 1), ("/", 1))
_STANDARD = "dDfFgGmMoOtTyYrRsuU"


def _format_matcher() -> re.Pattern:
    def runs(prefix: str) -> list[str]:
        return [prefix + "(?:" + (re.escape(ch) + "{1," + str(n) + "}" if n > 1 else re.escape(ch)) + ")"
                for ch, n in _CUSTOM_RUNS]
    standard = "^(?:" + "|".join(_STANDARD) + ")$"
    percent = "(?:" + "|".join(runs("^%")) + ")$"
    custom = "(?:" + "|".join(runs("")) + ")"
    escaped = r"\\."
    quoted = "(?:\"[^\"]*\"|'.*'|(?:\"[^\"]*)$)"
    escape_at_end = r"\\$"
    return re.compile("(?:" + "|".join((standard, percent, custom, escaped, quoted, escape_at_end, ".")) + ")",
                      re.DOTALL)


_MATCHER = _format_matcher()


def format_is_valid(fmt: str) -> bool:
    """TryParseDateTimeFormat's validity: an empty format, or any token that starts with a double quote or a
    backslash (an escape, a double-quoted run, an unmatched double quote, a trailing backslash), is "truncated".
    For a datetimezone no component is refused, so this is the whole check."""
    if fmt == "":
        return False
    if len(fmt) == 1:
        return True
    return not any(m.group(0)[0] in "\"\\" for m in _MATCHER.finditer(fmt))


# DateTimeFormat's component table (FormatComponentType: Date 1, Time 2, Zone 4, Utc 8, CultureDependent 16)
_DATE, _TIME, _ZONE, _UTC, _CULT = 1, 2, 4, 8, 16
_STANDARD_COMPONENTS = {
    **{ch: _DATE | _CULT for ch in "dDmMyY"}, **{ch: _DATE | _TIME | _CULT for ch in "fFgGoO"},
    **{ch: _TIME | _CULT for ch in "tT"}, "r": _DATE | _TIME, "R": _DATE | _TIME, "s": _DATE | _TIME,
    "u": _DATE | _TIME | _UTC, "U": _DATE | _TIME,
}
_CUSTOM_COMPONENTS = {
    **{"d" * n: _DATE for n in (1, 2)}, **{"d" * n: _DATE | _CULT for n in (3, 4)},
    **{ch * n: _TIME for ch in "fF" for n in range(1, 8)}, "g": _CULT, "gg": _CULT,
    **{ch * n: _TIME for ch in "hHms" for n in (1, 2)}, "K": 0,
    **{"M" * n: _DATE for n in (1, 2)}, **{"M" * n: _DATE | _CULT for n in (3, 4)},
    "t": _TIME | _CULT, "tt": _TIME | _CULT, **{"y" * n: _DATE for n in range(1, 6)},
    **{"z" * n: _ZONE for n in range(1, 4)}, ":": _TIME | _CULT, "/": _DATE | _CULT,
}
_COMPONENT_NAMES = ((_DATE, "date"), (_TIME, "time"), (_ZONE, "time zone"))
# ValidateFormat, per M type: the components it refuses, checked in this order for each token
_REFUSED = {"time": (_DATE, _ZONE), "date": (_TIME, _ZONE), "datetime": (_ZONE,), "datetimezone": ()}


def format_components(fmt: str) -> list[int]:
    """TryParseDateTimeFormat's tokens' component types (a nonempty format that is valid): a one-character format is
    the standard table's (None when not in it); else each regex match is the custom table's when it is a key there
    (a "%x" match isn't), else None."""
    if len(fmt) == 1:
        return [_STANDARD_COMPONENTS.get(fmt, 0)]
    return [_CUSTOM_COMPONENTS.get(m.group(0), 0) for m in _MATCHER.finditer(fmt)]


def format_problem(kind: str, fmt: str) -> Optional[str]:
    """DateTimeFormat.ValidateFormat for a format of an M ``kind`` (date, datetime, datetimezone, time): None, or the
    Parameter.Error's message: "truncated" when TryParseDateTimeFormat fails, else the first token (in order)
    holding a component the kind can't have (a time's date before its zone, a date's time before its zone)."""
    if not format_is_valid(fmt):
        return "We couldn't parse your format string as it appears to be truncated."
    for comp in format_components(fmt):
        for refused in _REFUSED[kind]:
            if comp & refused:
                name = dict(_COMPONENT_NAMES)[refused]
                return f"We couldn't use the specified value as a {kind} format because it includes a {name} component."
    return None
