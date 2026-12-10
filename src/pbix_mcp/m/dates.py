"""Tier 1 of the library, continued: the date, duration, list and text functions a date table's query uses
(``Date.Year`` … ``Date.EndOfWeek``, ``Date.ToText``, ``Duration.TotalDays``, ``List.Dates``, ``Text.From``,
``Text.PadStart``) and the ``Day.*`` and ``Int8.Type`` values.

The rules are Power Query's own: each follows what Desktop's M engine does, as its behaviour is published by
Microsoft and as Desktop's refreshes show it, rule by rule (pivot-studio #105). Where a rule depends on a culture,
the culture is the function's argument, else the query's default (the model's culture). A first day of week left
out is the culture's. ``Date.ToText`` writes with .NET's date format language, which Power Query uses: the custom
specifiers, and the one-letter standard formats whose patterns a culture here holds. A format this module can't
write as Desktop would is refused with a reason, never guessed.
"""
from __future__ import annotations

import datetime as dt
import math
from typing import Any, Callable, Optional

from . import dtparse
from . import ticks as T
from .values import (
    DoubleDecimal,
    Function,
    MError,
    MType,
    Record,
    bare,
    decimal_text,
    force,
    kind_of,
    refused,  # noqa: E402  (#399: refusals aren't M errors)
)

INT8_TYPE = MType("number", facet="Int8.Type")
DAYS = ("Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday")   # Day.Type: 0 is Sunday

# Every date List.Dates can make lies in 0001-01-01..9999-12-31; past that many items every one is an error.
_MAX_ITEMS = (dt.date.max - dt.date.min).days + 1


def _error(message: str, reason: str = "Expression.Error") -> MError:
    return MError(reason, message)


# --- argument checks, as Power Query words them -------------------------------------------------------------
_KIND_NAME = {"null": "Null", "logical": "Logical", "number": "Number", "text": "Text", "binary": "Binary",
              "date": "Date", "datetime": "DateTime", "datetimezone": "DateTimeZone", "time": "Time",
              "duration": "Duration", "list": "List", "record": "Record", "table": "Table", "type": "Type",
              "function": "Function"}


def _trunc_div(a: int, b: int) -> int:
    """C#'s integer division (toward zero)."""
    q = abs(a) // abs(b)
    return q if (a >= 0) == (b > 0) else -q


def number_source(v: float) -> str:
    """A number's M source (DoubleNumberValue.ToString): a whole number past 15 digits as the decimal .NET converts
    the double to (15 significant digits), else .NET's round-trip "R" text (15 digits, or 17 when 15 don't give
    the number back; an exponent from 1E+15 or below 1E-05)."""
    if isinstance(v, DoubleDecimal):                 # N9: a decimal kind's source is its decimal
        return decimal_text(v.decimal)
    if float(v).is_integer() and -2.0 ** 63 <= v < 2.0 ** 63:   # N9: a whole double within a long converts exactly
        return str(int(v))
    if float(v).is_integer() and abs(v) > 999999999999999.0 and abs(v) < 7.9228162514264337593543950335e28:
        from decimal import Decimal
        d = Decimal(float(v))
        return str(int(Decimal(f"{d:.15g}" if d == d else "0")))
    text = "%.15G" % v
    return text if float(text) == v else "%.17G" % v


def _duration_source(td: "T.MDuration") -> str:
    """#duration(days, hours, minutes, seconds) of TimeSpan's own signed parts (#duration(0, -1, 0, 0), never
    Python's normalised #duration(-1, 23, 0, 0))."""
    ticks = td.ticks
    days = _trunc_div(ticks, 864_000_000_000)
    hours = _trunc_div(ticks, 36_000_000_000) - days * 24
    minutes = _trunc_div(ticks, 600_000_000) - _trunc_div(ticks, 36_000_000_000) * 60
    rest = ticks - _trunc_div(ticks, 600_000_000) * 600_000_000
    return f"#duration({days}, {hours}, {minutes}, {number_source(rest / 10_000_000)})"


def _second_source(v: Any) -> str:
    """A date-time's or time's Second in its source: CalculateSeconds' double (the seconds and their fraction, rounded
    to 7 places) as string.Format writes it, .NET's general format (#393 review)."""
    return "%.15G" % T.second_with_fraction(v)             # 7 places of 100 ns ticks (#407, measured cast407)


def value_source(v: Any) -> Optional[str]:
    """A scalar as a cast error writes it (its M source, invariant), or None for a value written by its kind."""
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        if isinstance(v, float) and math.isnan(v):
            return "#nan"
        if isinstance(v, float) and math.isinf(v):
            return "#infinity" if v > 0 else "-#infinity"
        return number_source(v)
    if isinstance(v, (T.MDateTime, T.MDateTimeZone)):
        parts = [v.year, v.month, v.day, v.hour, v.minute, _second_source(v)]
        if not isinstance(v, T.MDateTimeZone):
            return "#datetime({}, {}, {}, {}, {}, {})".format(*parts)
        minutes = v.offset_minutes
        hours, mins = (abs(minutes) // 60, abs(minutes) % 60)
        sign = -1 if minutes < 0 else 1
        return "#datetimezone({}, {}, {}, {}, {}, {}, {}, {})".format(*parts, sign * hours, sign * mins)
    if isinstance(v, dt.date):
        return f"#date({v.year}, {v.month}, {v.day})"
    if isinstance(v, T.MTime):
        return f"#time({v.hour}, {v.minute}, {_second_source(v)})"      # 24:00 is #time(0, 0, 0) (measured tk_p1)
    if isinstance(v, T.MDuration):
        return _duration_source(v)
    return None


def _quoted_source(text: str) -> str:
    """Escape.AsQuotedString (NewLineFormatting.None): per UTF-16 unit, LF #(lf), CR #(cr), tab #(tab), "#(" as
    #(#)(, a quote doubled, U+0085/2028/2029 and every other control or non-character unit (char.IsControl:
    U+0000-001F, U+007F-009F; IsNonCharacter: U+FDD0-FDEF, U+FFFE-FFFF) as #(XXXX); everything else as it is."""
    from .text import join_units, units
    u = units(text)
    out = []
    for i, c in enumerate(u):
        n = ord(c)
        if c == "\n":
            out.append("#(lf)")
        elif c == "\r":
            out.append("#(cr)")
        elif c == "\t":
            out.append("#(tab)")
        elif c == "#":
            out.append("#(#)" if i + 1 < len(u) and u[i + 1] == "(" else "#")
        elif c == '"':
            out.append('""')
        elif n in (0x85, 0x2028, 0x2029) or n <= 0x1F or 0x7F <= n <= 0x9F or 0xFDD0 <= n <= 0xFDEF or n >= 0xFFFE:
            out.append(f"#({n:04X})")
        else:
            out.append(c)
    return '"' + join_units("".join(out)) + '"'


def source_text(v: Any) -> str:
    """Value.ToSource (Desktop's per-kind overrides): a scalar's M source (``value_source``), text quoted as
    Escape.AsQuotedString writes it, and the fixed texts of the rest: ``{...}``, ``[...]``,
    ``Table.FromRecords({})``, ``(...) => ...``, ``Binary.FromText(...)``; a type its kind word (TypeValue.ToSource:
    ``any``/``anynonnull``, ``nullable `` before a nullable kind's but null's)."""
    v = bare(v)
    if isinstance(v, str):
        return _quoted_source(v)
    src = value_source(v)
    if src is not None:
        return src
    kind = kind_of(v)
    if kind == "type":
        if v.kind in ("any", "anynonnull"):
            return "any" if v.nullable else "anynonnull"
        return f"nullable {v.kind}" if v.nullable and v.kind != "null" else v.kind
    return {"list": "{...}", "record": "[...]", "table": "Table.FromRecords({})", "function": "(...) => ...",
            "binary": "Binary.FromText(...)"}[kind]


def cast_error(v: Any, type_name: str) -> MError:
    """A value of the wrong kind for a parameter: "We cannot convert the value … to type …." (text quoted and cut
    to 20 characters plus "..."), or "… a value of type … to type …." for a list, record, table, function."""
    if isinstance(v, str):
        units = v.encode("utf-16-le", "surrogatepass")  # Length and Substring(0, 20) count UTF-16 units (#393 review)
        shown = units[:40].decode("utf-16-le", "surrogatepass") + "..." if len(units) > 40 else v
        return _cast_mismatch(f'We cannot convert the value "{shown}" to type {type_name}.', v, type_name)
    shown = bare(v)                                      # a carrier is written as its plain value (#392)
    src = value_source(shown)
    if src is None:
        return _cast_mismatch(f"We cannot convert a value of type {_KIND_NAME[kind_of(shown)]} to type {type_name}.",
                              v, type_name)
    return _cast_mismatch(f"We cannot convert the value {src} to type {type_name}.", v, type_name)   # Detail: v


def _cast_mismatch(message: str, v: Any, type_name: str) -> MError:
    """The cast error with its Detail [Value = the value, Type = the type it was cast to] (measured 2026-12-01,
    #105d: every "We cannot convert" error Desktop raised carried this record)."""
    from .values import MType, Record
    return MError("Expression.Error", message, Record.of({"Value": v, "Type": MType(type_name.lower())}))


def _int32(v: Any) -> int:
    """A number as a whole 32-bit integer: 2.5, NaN and the infinities are out of range, never truncated."""
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise cast_error(v, "Number")
    if isinstance(v, float) and not (math.isfinite(v) and v.is_integer()):
        raise MError("Expression.Error", "The number is out of range of a 32 bit integer value.", v)  # detail: #105d
    n = int(v)
    if not -2 ** 31 <= n < 2 ** 31:
        raise MError("Expression.Error", "The number is out of range of a 32 bit integer value.", v)  # detail: #105d
    return n


def _culture_data(culture: Any, default: str) -> dtparse.DateCulture:
    from .library import _culture
    return dtparse.CULTURE_DATA[_culture(culture, default)]


def _first_day(first: Any, default: int) -> int:
    """An optional Day.Type argument: null is the culture's first day of week; else a whole number 0..6."""
    if first is None:
        return default
    n = _int32(first)
    if not 0 <= n <= 6:
        raise _error("The Day value provided is invalid.")
    return n


def _day_type(first: Any) -> None:
    """A Day.Type argument is a number or null (its range is checked where the function reads it)."""
    if first is not None and (isinstance(first, bool) or not isinstance(first, (int, float))):
        raise cast_error(first, "Number")


def _clr_day(d: dt.date) -> int:
    """.NET's DayOfWeek: 0 is Sunday."""
    return (d.weekday() + 1) % 7


def _date_part(v: Any) -> Optional[dt.date]:
    """The date of a date, datetime or datetimezone (a datetimezone's own clock date, not UTC's); None for null."""
    if v is None:
        return None
    if isinstance(v, (T.MDateTime, T.MDateTimeZone)):
        return v.date()
    if isinstance(v, dt.date):
        return v
    raise MError("Expression.Error", "The Date value must contain the Date component.", v)


# --- Date.Year, Date.Month, Date.Day, Date.QuarterOfYear --------------------------------------------------------
def _year(v: Any) -> Optional[int]:
    d = _date_part(v)
    return None if d is None else d.year


def _month(v: Any) -> Optional[int]:
    d = _date_part(v)
    return None if d is None else d.month


def _day(v: Any) -> Optional[int]:
    d = _date_part(v)
    return None if d is None else d.day


def _quarter(v: Any) -> Optional[int]:
    d = _date_part(v)
    return None if d is None else (d.month + 2) // 3


# --- weeks: Date.DayOfWeek, Date.WeekOfYear, Date.StartOfWeek, Date.EndOfWeek ------------------------------------
def week_of_year(d: dt.date, first: int) -> int:
    """.NET's GregorianCalendar.GetWeekOfYear with CalendarWeekRule.FirstDay: week 1 holds 1 January (a partial
    week counts; not ISO 8601), and a new week starts on each ``first`` day."""
    doy = d.timetuple().tm_yday - 1
    jan1 = _clr_day(d) - doy % 7
    offset = (jan1 - first + 14) % 7
    return (doy + offset) // 7 + 1


def _shift(v: Any, days: int, end: bool) -> Any:
    """``v`` moved by ``days`` to the start of its day (``end``: the last tick of it), keeping its kind and zone."""
    kind = kind_of(v)
    name = {"date": "Date", "datetime": "DateTime", "datetimezone": "DateTimeZone"}[kind]
    try:
        d = (v if kind == "date" else v.date()) + dt.timedelta(days=days)
    except OverflowError:
        d = None
    if d is None:
        raise _error(f"The {name} operation failed because the resulting value falls outside the range of allowed "
                     f"values.")
    if kind == "date":
        return d
    t = T.TICKS_PER_DAY - T.TICKS_PER_SECOND + T.MAX_SECOND_FRACTION_TICKS if end else 0    # 23:59:59.9999999 (TK6)
    clock = T.MDateTime.of(d, t)
    return T.MDateTimeZone(clock.ticks, v.offset_minutes) if kind == "datetimezone" else clock


def _week_functions(evaluator: Any) -> dict[str, Function]:
    """The week functions with the query's culture's first day of week as their default (fixed when built)."""
    default = dtparse.CULTURE_DATA[evaluator.culture].first_day if evaluator.culture in dtparse.CULTURE_DATA else None

    def first_of(first: Any) -> int:
        if first is None and default is None:
            from .library import _culture
            _culture(None, evaluator.culture)          # raises: the query's culture isn't one this library knows
        return _first_day(first, default)  # type: ignore[arg-type]

    def day_of_week(v: Any, first: Any = None) -> Optional[int]:
        _day_type(first)
        if v is None:
            return None
        day = first_of(first)                       # read before the kind is checked, as Desktop does
        if not isinstance(v, (dt.date, T.MDateTime, T.MDateTimeZone)):
            raise MError("Expression.Error", "We expected a Date value with a Days part.", v)
        d = v.date() if isinstance(v, (T.MDateTime, T.MDateTimeZone)) else v
        return (_clr_day(d) - day + 7) % 7

    def week(v: Any, first: Any = None) -> Optional[int]:
        _day_type(first)
        d = _date_part(v)
        if d is None:
            return None
        return week_of_year(d, first_of(first))

    def start(v: Any, first: Any = None) -> Any:
        _day_type(first)
        if v is None:
            return None
        day = first_of(first)                       # before the kind is checked, as Desktop does
        d = _date_part(v)
        return _shift(v, -((_clr_day(d) - day + 7) % 7), end=False)

    def end(v: Any, first: Any = None) -> Any:
        _day_type(first)
        if v is None:
            return None
        last = first_of(first) - 1
        d = _date_part(v)
        return _shift(v, (last - _clr_day(d) + 7) % 7, end=True)

    return {"Date.DayOfWeek": Function("Date.DayOfWeek", day_of_week, 1, 2),
            "Date.WeekOfYear": Function("Date.WeekOfYear", week, 1, 2),
            "Date.StartOfWeek": Function("Date.StartOfWeek", start, 1, 2),
            "Date.EndOfWeek": Function("Date.EndOfWeek", end, 1, 2)}


def _week_function(name: str):
    return lambda evaluator: _week_functions(evaluator)[name]


# --- Date.ToText: .NET's date format language ------------------------------------------------------------------
_ISO_ALIASES = {"YYYY-MM-DD": "yyyy-MM-dd", "YYYYMMDD": "yyyyMMdd", "M/d/yyyy": "M/d/yyyy"}
_INVARIANT_STANDARD = {      # culture-free patterns, written with the invariant culture
    "o": "yyyy'-'MM'-'dd'T'HH':'mm':'ss.fffffffK", "O": "yyyy'-'MM'-'dd'T'HH':'mm':'ss.fffffffK",
    "r": "ddd, dd MMM yyyy HH':'mm':'ss 'GMT'", "R": "ddd, dd MMM yyyy HH':'mm':'ss 'GMT'",
    "s": "yyyy'-'MM'-'dd'T'HH':'mm':'ss", "u": "yyyy'-'MM'-'dd HH':'mm':'ss'Z'",
}


def net_format(v: "T.MDateTime", fmt: str, c: dtparse.DateCulture, zone: Optional[Callable[[], Any]] = None) -> str:
    """.NET's DateTime.ToString(fmt, culture) for a DateTime of unspecified kind (DateTimeFormat.Format): a one-letter
    format is a standard one (ExpandPredefinedFormat: d D f F g G m M t T y Y from the culture, o O r R s u
    invariant; U is F of the time made universal as a local one, ToUniversalTime through the engine's zone, which
    ``zone`` gives); any other letter fails (_BadFormat); a longer format is custom."""
    if fmt == "":
        fmt = "G"                                 # .NET reads "" as "G"
    if len(fmt) != 1:
        return _custom(fmt, v, c)
    if fmt in _INVARIANT_STANDARD:
        return _custom(_INVARIANT_STANDARD[fmt], v, dtparse.CULTURE_DATA[""])
    if fmt == "U":
        if zone is None:
            raise _Unsupported("the standard format 'U' needs the engine's time zone.")
        from .helpers import wall_offset
        off = wall_offset(v.to_py(), zone())
        ticks = v.ticks - off // dt.timedelta(microseconds=1) * 10
        if not 0 <= ticks <= T.MAX_DATETIME_TICKS:
            raise _Unsupported("the standard format 'U' of a time past DateTime's range isn't supported yet.")
        return _custom(c.full_date_time, T.MDateTime(ticks), c)
    pattern = {"d": c.short_date, "D": c.long_date, "f": f"{c.long_date} {c.short_time}", "F": c.full_date_time,
               "g": f"{c.short_date} {c.short_time}", "G": f"{c.short_date} {c.long_time}", "m": c.month_day,
               "M": c.month_day, "t": c.short_time, "T": c.long_time, "y": c.year_month, "Y": c.year_month}.get(fmt)
    if pattern is None:
        raise _BadFormat
    return _custom(pattern, v, c)


class _BadFormat(Exception):
    """.NET's FormatException: the format can't be read."""


def _repeat(fmt: str, i: int) -> int:
    n = 1
    while i + n < len(fmt) and fmt[i + n] == fmt[i]:
        n += 1
    return n


def _quoted(fmt: str, i: int) -> tuple[str, int]:
    """The literal text of a quoted run starting at ``fmt[i]`` (a backslash escapes the next character), and its
    length with both quotes."""
    q, out, j = fmt[i], [], i + 1
    while j < len(fmt):
        c = fmt[j]
        if c == q:
            return "".join(out), j - i + 1
        if c == "\\":
            j += 1
            if j >= len(fmt):
                raise _BadFormat
            c = fmt[j]
        out.append(c)
        j += 1
    raise _BadFormat                      # no closing quote


def _custom(fmt: str, v: Any, c: dtparse.DateCulture) -> str:
    """.NET's DateTimeFormat.FormatCustomized for a value with no zone (a date is its midnight)."""
    out: list[str] = []
    i = 0
    while i < len(fmt):
        ch = fmt[i]
        n = 1
        if ch == "g":
            n = _repeat(fmt, i)
            out.append(c.eras[0])
        elif ch in "hHms":
            n = _repeat(fmt, i)
            value = {"h": v.hour % 12 or 12, "H": v.hour, "m": v.minute, "s": v.second}[ch]
            out.append(str(value).zfill(min(n, 2)))
        elif ch in "fF":
            n = _repeat(fmt, i)
            if n > 7:
                raise _BadFormat
            ticks = v.fraction                             # 100 ns ticks of the second (#407)
            digits = str(ticks // 10 ** (7 - n)).zfill(n)
            if ch == "F":
                digits = digits.rstrip("0")
                if not digits and out and out[-1].endswith("."):
                    out[-1] = out[-1][:-1]                 # .NET drops the point before an empty F
            out.append(digits)
        elif ch == "t":
            n = _repeat(fmt, i)
            mark = c.am if v.hour < 12 else c.pm
            out.append(mark[:1] if n == 1 else mark)
        elif ch == "d":
            n = _repeat(fmt, i)
            if n <= 2:
                out.append(str(v.day).zfill(n))
            else:
                names = c.abbr_days if n == 3 else c.days
                out.append(names[_clr_day(v.date())])
        elif ch == "M":
            n = _repeat(fmt, i)
            if n <= 2:
                out.append(str(v.month).zfill(n))
            else:
                out.append((c.abbr_months if n == 3 else c.months)[v.month - 1])
        elif ch == "y":
            n = _repeat(fmt, i)
            out.append(str(v.year % 100).zfill(n) if n <= 2 else str(v.year).zfill(n))
        elif ch == "z":
            n = _repeat(fmt, i)
            if not isinstance(v, T.MDateTimeZone):
                # A date or datetime has no zone, so .NET writes the machine's own offset: Desktop's, not the model's.
                raise _Unsupported("Date.ToText: a zone ('z') in a date's format isn't supported yet.")
            out.append(_offset_text(v, n))                 # a datetimezone's own offset (HL75)
        elif ch == "K":
            if isinstance(v, T.MDateTimeZone):
                out.append(_offset_text(v, 3))             # a DateTimeOffset's K is its offset, as zzz
        elif ch == ":":
            out.append(c.time_sep)
        elif ch == "/":
            out.append(c.date_sep)
        elif ch in "'\"":
            text, n = _quoted(fmt, i)
            out.append(text)
        elif ch == "%":
            if i + 1 >= len(fmt) or fmt[i + 1] == "%":
                raise _BadFormat
            out.append(_custom(fmt[i + 1], v, c))
            n = 2
        elif ch == "\\":
            if i + 1 >= len(fmt):
                raise _BadFormat
            out.append(fmt[i + 1])
            n = 2
        else:
            out.append(ch)
        i += n
    return "".join(out)


def _offset_text(v: "T.MDateTimeZone", n: int) -> str:
    """.NET's FormatCustomizedTimeZone for a DateTimeOffset: z the signed hours, zz two digits, zzz and more
    "hh:mm" (the colon literal, not the culture's time separator)."""
    total = v.offset_minutes
    sign = "-" if total < 0 else "+"
    hours, minutes = divmod(abs(total), 60)
    if n == 1:
        return f"{sign}{hours}"
    if n == 2:
        return f"{sign}{hours:02d}"
    return f"{sign}{hours:02d}:{minutes:02d}"


class _Unsupported(Exception):
    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


def format_date(d: dt.date, fmt: str, c: dtparse.DateCulture, zone: Optional[Callable[[], Any]] = None) -> str:
    """``DateTime.ToString(fmt, culture)`` for a date at midnight, after Power Query's ISO aliases."""
    fmt = _ISO_ALIASES.get(fmt, fmt)
    return net_format(T.MDateTime.of(d), fmt, c, zone)


def format_options(kind: str, options: Record, culture: Optional[str]) -> tuple[Optional[str], Optional[str], bool]:
    """FormatOptionsFunctionValue.ProcessOptions for a ``*.ToText`` of an M ``kind``: DateTimeFormat.
    UnpackFormatOptions (only Format and Culture, each read AsText; another key is Parameter.Error "We don't support
    the option '…'." with the record as detail), a Culture beside the culture argument is Parameter.Error
    CultureConflict, then (format, culture, given): no Format is the plain call with the record's culture, else
    DateTimeFormat.ValidateFormat (a Parameter.Error with [Format]) and the record's culture alone (null: the
    engine's; the argument isn't read)."""
    from .dtexact import format_problem
    fmt = rec_culture = None
    for key in options.fields:
        if key not in ("Format", "Culture"):
            raise MError("Parameter.Error", f"We don't support the option '{key}'.", options)
        value = force(options[key])
        if value is not None and not isinstance(value, str):
            raise cast_error(value, "Text")
        if key == "Format":
            fmt = value
        else:
            rec_culture = value
    if rec_culture is not None and culture is not None:
        raise MError("Parameter.Error", "Two cultures were passed to a function that only expects one. Please provide "
                     "a single culture value.", Record.of({"Culture1": rec_culture, "Culture2": culture}))
    if fmt is None:
        return None, rec_culture if rec_culture is not None else culture, False
    problem = format_problem(kind, fmt)
    if problem is not None:
        raise MError("Parameter.Error", problem, Record.of({"Format": fmt}))
    return fmt, rec_culture, True


def _date_to_text(evaluator: Any) -> Function:
    def call(date: Any, options: Any = None, culture: Any = None) -> Optional[str]:
        if date is not None and kind_of(date) != "date":
            raise cast_error(date, "Date")
        if culture is not None and not isinstance(culture, str):
            raise cast_error(culture, "Text")          # every parameter is converted before the body runs
        if date is None:
            return None
        if isinstance(options, Record):
            options, culture, _ = format_options("date", options, culture)
        elif options is not None and not isinstance(options, str):
            raise cast_error(options, "Text")
        c = _culture_data(culture, evaluator.culture)
        fmt = c.short_date if options is None else options
        try:
            return format_date(date, fmt, c, lambda: _engine_zone(evaluator))
        except _BadFormat:
            raise MError("Expression.Error", "The output DateTime format specified isn't supported.", fmt) from None
        except _Unsupported as e:
            raise refused(_error(e.message)) from None
    return Function("Date.ToText", call, 1, 3)


def _engine_zone(evaluator: Any) -> Any:
    from .helpers import engine_zone
    return engine_zone(evaluator)


# --- Duration.TotalDays, List.Dates -------------------------------------------------------------------------------
def _total_days(v: Any) -> Optional[float]:
    if v is None:
        return None
    if kind_of(v) != "duration":
        raise cast_error(v, "Duration")
    return v.total_days()                     # TimeSpan.TotalDays: the ticks times 1/864e9 (TK28, measured tk_p7)


_DAY_TICKS = 864_000_000_000


def _days(v: Any) -> Optional[int]:
    """Duration.Days (W30, W31): the whole days of a duration's 100 ns ticks, truncated toward zero, so the days part
    takes the duration's sign (-1 day -12 hours is -1, -12 hours is 0)."""
    if v is None:
        return None
    if kind_of(v) != "duration":
        raise cast_error(v, "Duration")
    return v.days


def _duration_part(name: str, part: Any) -> Function:
    """Duration.Hours … Duration.TotalSeconds: TimeSpan's own properties of the ticks (#407; TK28, measured tk_p7)."""
    def call(v: Any) -> Any:
        if v is None:
            return None
        if kind_of(v) != "duration":
            raise cast_error(v, "Duration")
        return part(v)
    return Function(name, call, 1, 1)


def _time_hour(v: Any) -> Optional[int]:
    """Time.Hour (Library.cs Time.HourFunctionValue): a time's, a datetime's or a datetimezone's own hour, so 24:00
    is hour 0 (#407, TK3, measured tk_p1); any other kind is an error naming the missing component."""
    if v is None:
        return None
    if kind_of(v) not in ("time", "datetime", "datetimezone"):
        raise MError("Expression.Error", "The Time value must contain the Time component.", v)
    return int(v.hour)


_DATETIME_ISO = {   # IsoFormats.DateTimeIsoToClrFormatMap
    "YYYY-MM-DDThh:mm:ss": "yyyy-MM-dd\\THH:mm:ss", "YYYYMMDDThh:mm:ss": "yyyyMMdd\\THH:mm:ss",
    "YYYY-MM-DDThh:mm:ss.nnn": "yyyy-MM-dd\\THH:mm:ss.fff", "YYYYMMDDThh:mm:ss.nnn": "yyyyMMdd\\THH:mm:ss.fff",
    "YYYY-MM-DDThh:mm:ss.nnnnnnn": "yyyy-MM-dd\\THH:mm:ss.fffffff",
    "YYYYMMDDThh:mm:ss.nnnnnnn": "yyyyMMdd\\THH:mm:ss.fffffff",
    "yyyy'-'MM'-'dd'T'HH':'mm':'ss": "yyyy'-'MM'-'dd'T'HH':'mm':'ss",
    "YYYY-MM-DDThh:mm": "yyyy-MM-dd\\THH:mm", "YYYYMMDDThh:mm": "yyyyMMdd\\THH:mm"}
_TIME_ISO = {"hh:mm:ss": "HH:mm:ss", "hh:mm:ss.nnn": "HH:mm:ss.fff", "hh:mm:ss.nnnnnnn": "HH:mm:ss.fffffff",
             "h:mm tt": "h:mm tt", "hh:mm": "HH:mm"}   # IsoFormats.TimeIsoToClrFormatMap


def _clock_to_text(name: str, kind: str, type_name: str) -> Any:
    """DateTime.ToText and Time.ToText with a custom format: DateTime.ToString(format, culture) of the value's ticks,
    a time's as the DateTime of its ticks, so 24:00 writes as 00:00 (#407, measured tk_p1). A standard format, no
    format and an options record aren't ported: refused."""
    def make(evaluator: Any) -> Function:
        def call(v: Any, options: Any = None, culture: Any = None) -> Optional[str]:
            if v is not None and kind_of(v) != kind:
                raise cast_error(v, type_name)
            if culture is not None and not isinstance(culture, str):
                raise cast_error(culture, "Text")
            if v is None:
                return None
            if isinstance(options, Record):
                options, culture, _ = format_options(kind, options, culture)
            elif options is not None and not isinstance(options, str):
                raise cast_error(options, "Text")
            if options is not None:            # IsoFormats' aliases (DateTimeValue, TimeValue .ToString)
                options = (_DATETIME_ISO if kind == "datetime" else _TIME_ISO).get(options, options)
            c = _culture_data(culture, evaluator.culture)
            if options is None:                # ConvertToText: DateTime.ToString(culture), a time's ShortTimePattern
                options = "G" if kind == "datetime" else c.short_time
            try:
                return net_format(T.MDateTime(v.ticks), options, c, lambda: _engine_zone(evaluator))
            except _BadFormat:
                raise MError("Expression.Error", "The output DateTime format specified isn't supported.", options) \
                    from None
            except _Unsupported as e:
                raise refused(_error(e.message)) from None
        return Function(name, call, 1, 3)
    return make


def _duration_to_text(v: Any, fmt: Any = None) -> Optional[str]:
    """Duration.ToText (Library.cs Duration.ToTextFunctionValue): TimeSpan's constant format (measured tk_p3, tk_p4);
    any format is an error."""
    if v is not None and kind_of(v) != "duration":
        raise cast_error(v, "Duration")
    if fmt is not None and not isinstance(fmt, str):
        raise cast_error(fmt, "Text")                 # the parameters are converted before the body runs
    if v is None:
        return None
    if fmt is not None:
        raise MError("Expression.Error", 'The "format" parameter of Duration.ToText has no effect and is no longer '
                     "supported.")
    return T.timespan_text(v.ticks)


def _date_from(evaluator: Any) -> Function:
    def call(value: Any, culture: Any = None) -> Any:
        from .library import resolve_culture, to_date
        if culture is not None and not isinstance(culture, str):
            raise cast_error(culture, "Text")             # W1
        # W2: the culture is resolved before the value's kind is looked at (C5's error for an unknown name);
        # W17: a neutral one resolves too, and fails only where text is parsed
        name = resolve_culture(culture, evaluator.culture)
        from .helpers import engine_clock
        # the engine's clock; its zone as given (None: the machine's, read only if a parse needs "now")
        return to_date(value, name, evaluator.time_zone, engine_clock(evaluator), evaluator.time_zone)
    return Function("Date.From", call, 1, 2)


def _list_dates(start: Any, count: Any, step: Any) -> list[Any]:
    """``count`` dates from ``start``, ``step`` apart: item i is start + step × i while i < count (so a fractional
    count (so a fractional
    count rounds up); a step's time of day is dropped from each date. A date past the calendar's range fails the
    list: Desktop raises it as the list is read, so a table made from it fails whole (#105's probe)."""
    if kind_of(start) != "date":
        raise cast_error(start, "Date")
    if kind_of(count) != "number":
        raise cast_error(count, "Number")
    if kind_of(step) != "duration":
        raise cast_error(step, "Duration")
    if count < 0:
        raise MError("Expression.Error", "The 'count' argument is out of range.", count)
    if math.isnan(count):
        return []
    n = math.ceil(count) if math.isfinite(count) else math.inf
    if n > _MAX_ITEMS:
        raise refused(_error("List.Dates: a list this long isn't supported yet."))
    out: list[Any] = []
    base = T.date_ticks(start)
    for i in range(int(n)):
        # Read in order, a date leaves the calendar before step × i can leave TimeSpan's range, so the Date error is
        # the one a reader meets.
        t = base + step.ticks * i
        if not 0 <= t <= T.MAX_DATETIME_TICKS:
            raise _error("The Date operation failed because the resulting value falls outside the range of allowed "
                         "values.")
        out.append(dt.date.fromordinal(t // T.TICKS_PER_DAY + 1))
    return out


# --- Text.From, Text.PadStart -----------------------------------------------------------------------------------
def _text_from(evaluator: Any) -> Function:
    def call(value: Any, culture: Any = None) -> Optional[str]:
        from .library import _culture, resolve_culture, to_text
        if culture is not None and not isinstance(culture, str):
            raise cast_error(culture, "Text")
        # D15: GetCultureInfo first, so a name .NET doesn't know is C5's error (CV60: Table.TransformColumnTypes'
        # text conversion is this function); a known culture whose data isn't held is refused
        name = _culture(resolve_culture(culture, evaluator.culture), evaluator.culture)
        if kind_of(value) in ("list", "record", "table", "function", "type"):
            raise cast_error(value, "Text")
        if isinstance(value, str):                   # a text: SubtractMetaValue, its type kept (L 4765-4766, MD37)
            from .metadata import subtract
            return subtract(value)
        return to_text(value, name)
    return Function("Text.From", call, 1, 2)


def _pad_start(text: Any, count: Any, character: Any = None, runes: bool = False) -> Optional[str]:
    """Pads on the left to ``count`` UTF-16 units (an emoji is two, audit K2); the padding character must be one
    unit even when the text is long enough."""
    from .text import join_units, units
    if text is not None and not isinstance(text, str):
        raise cast_error(text, "Text")
    if count is None or kind_of(count) != "number":
        raise cast_error(count, "Number")
    if character is not None and not isinstance(character, str):
        raise cast_error(character, "Text")
    if text is None:
        return None
    n = _int32(count)
    if n < 0:
        raise MError("Expression.Error", "The 'count' argument is out of range.", count)
    if runes:                   # rune mode (K2): count every rune; no padding needed returns before the character
        from .text import check_runes, one_rune
        check_runes(text, len(text))
        if len(text) >= n:
            return text
        return (" " if character is None else one_rune(character)) * (n - len(text)) + text
    pad = " " if character is None else character
    if len(units(pad)) != 1:          # checked even when nothing is padded (a Desktop refresh, #105's probe)
        # AsCharacter's error (Value.cs 121-131): the detail is [Value = the character]
        raise MError("Expression.Error", "The value isn't a single-character string.",
                     Record.of({"Value": character}))
    size = len(units(text))
    if size >= n:                     # LegacyUtf16Mode pads a new string even here: no metadata (MD37, measured)
        return str(text)
    return join_units(pad * (n - size) + text)        # PadLeft's UTF-16 units: a padding half meets the text's


DATES: dict[str, Any] = {
    "Date.Year": Function("Date.Year", _year, 1, 1),
    "Date.Month": Function("Date.Month", _month, 1, 1),
    "Date.Day": Function("Date.Day", _day, 1, 1),
    "Date.QuarterOfYear": Function("Date.QuarterOfYear", _quarter, 1, 1),
    "Date.DayOfWeek": _week_function("Date.DayOfWeek"),
    "Date.WeekOfYear": _week_function("Date.WeekOfYear"),
    "Date.StartOfWeek": _week_function("Date.StartOfWeek"),
    "Date.EndOfWeek": _week_function("Date.EndOfWeek"),
    "Date.ToText": _date_to_text,
    "Duration.TotalDays": Function("Duration.TotalDays", _total_days, 1, 1),
    "Duration.Days": Function("Duration.Days", _days, 1, 1),
    "Duration.Hours": _duration_part("Duration.Hours", lambda v: v.hours),
    "Duration.Minutes": _duration_part("Duration.Minutes", lambda v: v.minutes),
    "Duration.Seconds": _duration_part("Duration.Seconds", T.second_with_fraction),   # CalculateSeconds (TK29)
    "Duration.TotalHours": _duration_part("Duration.TotalHours", lambda v: v.total_hours()),
    "Duration.TotalMinutes": _duration_part("Duration.TotalMinutes", lambda v: v.total_minutes()),
    "Duration.TotalSeconds": _duration_part("Duration.TotalSeconds", lambda v: v.total_seconds()),
    "Duration.ToText": Function("Duration.ToText", _duration_to_text, 1, 2),
    "Time.Hour": Function("Time.Hour", _time_hour, 1, 1),
    "DateTime.ToText": _clock_to_text("DateTime.ToText", "datetime", "DateTime"),
    "Time.ToText": _clock_to_text("Time.ToText", "time", "Time"),
    "Date.From": _date_from,
    # W19-W23: the evaluator's clock, read in its time zone
    "DateTime.LocalNow": lambda ev: Function("DateTime.LocalNow", ev.local_now, 0, 0),
    "DateTime.FixedLocalNow": lambda ev: Function("DateTime.FixedLocalNow", ev.fixed_local_now, 0, 0),
    "List.Dates": Function("List.Dates", _list_dates, 3, 3),
    "Text.From": _text_from,
    "Text.PadStart": lambda ev: Function("Text.PadStart", lambda t, n, c=None: _pad_start(
        t, n, c, bool(getattr(ev, "count_runes", False))), 2, 3),
    "Int8.Type": INT8_TYPE,
    **{f"Day.{name}": i for i, name in enumerate(DAYS)},
}
