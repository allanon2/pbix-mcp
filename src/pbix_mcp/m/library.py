"""The part of M's standard library the evaluator runs: what a table typed in
with Desktop's "Enter data", written with ``#table`` or appended with
``Table.Combine`` needs, and the type conversions ``Table.TransformColumnTypes``
makes. Behaviour follows Microsoft's published function reference
(learn.microsoft.com/powerquery-m); where it is silent, the rule is the one
Desktop's own saved refreshes show, and each such rule says so.

``LIBRARY_NAMES`` is what a caller may count on: any other library name raises
``Expression.Error`` when evaluated.

Text to number, date and time conversions know the en-US and en-AU cultures
(and the invariant ISO forms) only; another culture is an error, not a guess.
"""
from __future__ import annotations

import base64
import binascii
import datetime as dt
import gzip
import json
import math
import re
import zlib
from decimal import ROUND_HALF_EVEN, Decimal, InvalidOperation
from typing import Any, Callable, Optional, TypeVar

from . import dtparse
from .covid_lists import COVID_LISTS
from .values import (ANY, CellError, DoubleDecimal, Function, MError, MType, Record, Table, decimal_text, force,
                     keep_row, kind_of)

# The cultures conversions know (#104's probes for en-US; en-AU's from the same probes with an explicit "en-AU"
# culture, #189). en-AU's numbers read as en-US's do; its dates are day first.
CULTURES = frozenset(dtparse.CULTURE_DATA)
_DAY_FIRST = {name: c.short_date.startswith("d") for name, c in dtparse.CULTURE_DATA.items()}

INT64_TYPE = MType("number", facet="Int64.Type")
CURRENCY_TYPE = MType("number", facet="Currency.Type")
PERCENTAGE_TYPE = MType("number", facet="Percentage.Type")
_INT64 = (-(2 ** 63), 2 ** 63 - 1)
_CURRENCY = (Decimal("-922337203685477.5808"), Decimal("922337203685477.5807"))


def _error(message: str, reason: str = "Expression.Error") -> MError:
    return MError(reason, message)


def _need(value: Any, kind: str, what: str) -> None:
    if kind_of(value) != kind:
        raise _error(f"{what} needs a {kind} value, not {kind_of(value)}.")


def _culture(culture: Any, default: str) -> str:
    name = default if culture is None else culture
    if not isinstance(name, str):
        raise _error(f"A culture must be text, not {kind_of(name)}.")
    if name not in CULTURES:
        raise _error(f"The culture '{name}' isn't supported yet.")
    return name


# --- text to number and date (en-US, en-AU) ------------------------------------

_NUMBER = re.compile(r"""^(?P<open>\()?
                         (?P<sign>[+-])?\$?(?P<sign2>[+-])?
                         (?P<int>[0-9]+(?:,[0-9]+)*|)
                         (?:\.(?P<frac>[0-9]*))?
                         (?:[eE](?P<exp>[+-]?[0-9]+))?
                         (?P<pct>%)?
                         (?P<close>\))?$""", re.X)
_EXACT_DIGITS = 28            # a whole number up to this many digits stays exact, as M's decimals do


def number_from_text(text: str, culture: str) -> int | float | None:
    """en-US (and en-AU) number text, as a Desktop refresh reads it (#104's probes): ASCII digits with "," between any of
    them ("1,23" is 123), ".", an exponent, a sign before or after a leading "$" ("-$5", "$-5"), a trailing "%"
    (a hundredth), and an accounting negative in parentheses ("(1,000)", "($5)", "(1e3)"; not "(5%)"). Empty text
    is null. A whole number keeps its digits ("9007199254740993"); a number beyond a double's range is infinite
    ("1e99999") and one below it 0."""
    if text == "":
        return None
    s = text.strip()
    m = _NUMBER.match(s)
    if (not m or not (m.group("int") or m.group("frac")) or bool(m.group("open")) != bool(m.group("close"))
            or m.group("sign") and m.group("sign2") or m.group("open") and (m.group("sign") or m.group("sign2"))
            or m.group("open") and m.group("pct")):
        raise _error("We couldn't convert to Number.", "DataFormat.Error")
    negative = "-" in (m.group("sign"), m.group("sign2")) or bool(m.group("open"))
    digits = (m.group("int") or "0").replace(",", "") + ("." + m.group("frac") if m.group("frac") else "")
    value = Decimal(digits)
    if m.group("exp"):
        exp = m.group("exp")
        if len(exp.lstrip("+-")) > 6:                     # far beyond a double either way
            if value == 0 or exp.startswith("-"):
                return 0
            return float("-inf") if negative else float("inf")
        value = value.scaleb(int(exp))
    if m.group("pct"):
        value = value / 100
    if negative:
        value = -value
    whole = not (m.group("frac") or m.group("exp") or m.group("pct"))
    if whole and len(digits.lstrip("0")) <= _EXACT_DIGITS:
        return int(value)
    try:
        return float(value)
    except OverflowError:
        return float("-inf") if negative else float("inf")


# M's own ISO forms, read before the culture's (#104's probes).
_ISO_FORMATS = ("%Y-%m-%dT%H:%M:%S.%f", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M:%S.%f",
                "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d")


def _parse_datetime(text: str, culture: str) -> tuple[dt.datetime, bool]:
    """(the value, whether the text gives a time of day): an ISO form, else as .NET's DateTime.TryParse reads the
    text in the culture (``dtparse``; #189's probes). A date with a time is one whose hour or minute isn't 0, or
    whose text holds the culture's time separator, AM or PM, as a Desktop refresh's Date.From tells them."""
    s = " ".join(text.split())
    if len(s) > 26 and "." in s:   # Python keeps 6 fractional digits; M keeps 7
        head, _, frac = s.rpartition(".")
        s = head + "." + frac[:6]
    for fmt in _ISO_FORMATS:
        try:
            return dt.datetime.strptime(s, fmt), "%H" in fmt
        except ValueError:
            continue
    try:
        value = dtparse.try_parse(text, culture)
    except dtparse.Unsupported as e:
        raise _error(str(e)) from None
    if value is None:
        raise _error("We couldn't parse the input provided as a DateTime value.", "DataFormat.Error")
    return value, bool(value.hour or value.minute) or _time_marks(text, culture)


def _time_marks(text: str, culture: str) -> bool:
    """Whether the text holds the culture's time separator, AM or PM designator (an empty designator never counts)."""
    c, low = dtparse.CULTURE_DATA[culture], text.lower()
    return any(mark and mark.lower() in low for mark in (c.time_sep, c.am, c.pm))


def datetime_from_text(text: str, culture: str) -> dt.datetime | None:
    """ISO 8601 forms, else the culture's: en-US month/day/year, en-AU day/month/year, with "/", "-" or "." between,
    month and day names, two-digit years (1950-2049), a 12- or 24-hour time with fractional seconds; a missing day
    is the 1st, a missing year this year and a time alone is today's (#104's and #189's probes). Empty text is
    null."""
    if text == "":
        return None
    return _parse_datetime(text, culture)[0]


_OLE_EPOCH = dt.datetime(1899, 12, 30)
_OLE_RANGE = (-657435.0, 2958466.0)   # OLE Automation dates: 0100-01-01 to 9999-12-31


def ole_to_datetime(days: float) -> dt.datetime:
    """An OLE Automation date (DateTime.From of a number, in Microsoft's reference): whole days from
    1899-12-30, and the fraction is the time of day even below zero (-1.25 is 1899-12-29 06:00)."""
    if not (math.isfinite(days) and _OLE_RANGE[0] <= days < _OLE_RANGE[1] + 1):
        raise _error("The number is out of range of an OLE Automation date.")
    whole = math.trunc(days)
    return _OLE_EPOCH + dt.timedelta(days=whole) + dt.timedelta(days=abs(days - whole))


def datetime_to_ole(v: dt.datetime) -> float:
    """The inverse of ``ole_to_datetime``."""
    whole = (v.date() - _OLE_EPOCH.date()).days
    frac = (v - dt.datetime(v.year, v.month, v.day)).total_seconds() / 86400
    return whole + frac if whole >= 0 else whole - frac


def _finite_decimal(n: Any) -> Decimal:
    if isinstance(n, float) and not math.isfinite(n):
        raise _error("The number is out of range.")
    return Decimal(str(n))


def _round(value: Decimal, places: int) -> Decimal:
    return value.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_EVEN)


# --- conversions (the .From functions TransformColumnTypes uses) --------------

def to_number(v: Any, culture: str) -> Any:
    if v is None or isinstance(v, (int, float)) and not isinstance(v, bool):
        return v
    if isinstance(v, bool):
        return 1 if v else 0
    if isinstance(v, str):
        return number_from_text(v, culture)
    if isinstance(v, dt.datetime) and not v.tzinfo:
        return datetime_to_ole(v)
    if isinstance(v, dt.date) and not isinstance(v, dt.datetime):
        return (v - dt.date(1899, 12, 30)).days
    raise MError("DataFormat.Error", "We couldn't convert to Number.", v)   # Number.From's default case


def _number_or_text(v: Any, culture: str, what: str) -> Any:
    """Int64.From and Currency.From take a number, or text read as Number.From reads it: a Desktop refresh
    gives Int64.From("10%") 0 and Currency.From("10%") 0.1 (#104's D1 probes). No logicals."""
    if v is None or isinstance(v, (int, float)) and not isinstance(v, bool):
        return v
    if isinstance(v, str):
        return number_from_text(v, culture)
    raise MError("DataFormat.Error", "We couldn't convert to Number.", v)   # through Number.From


def to_int64(v: Any, culture: str) -> Any:
    """Int64.From: a fractional part rounds half to even (Microsoft's reference)."""
    n = _number_or_text(v, culture, "Int64")
    if n is None:
        return None
    try:
        r = int(_round(_finite_decimal(n), 0))
    except InvalidOperation:
        raise _error("The number is out of range of a 64 bit integer value.") from None
    if not _INT64[0] <= r <= _INT64[1]:
        raise _error("The number is out of range of a 64 bit integer value.")
    return r


def to_currency(v: Any, culture: str) -> Any:
    """Currency.From: rounded half to even to 4 decimal places, within the currency range (Microsoft's reference)."""
    n = _number_or_text(v, culture, "Currency")
    if n is None:
        return None
    try:
        d = _round(_finite_decimal(n), 4)
    except InvalidOperation:
        raise _error("The number is out of range of a currency value.") from None
    if not _CURRENCY[0] <= d <= _CURRENCY[1]:
        raise _error("The number is out of range of a currency value.")
    return int(d) if d == d.to_integral_value() else float(d)


def to_text(v: Any, culture: str) -> Any:
    """Text.From, as a Desktop refresh writes it (#104's D1 probes): a whole number in full digits
    (1e21 is "1000000000000000000000"), any other number in 15 significant digits, or 17 when 15 don't give the
    number back ("0.33333333333333331"), with an exponent below 1e-4 ("1E-05"); "true"/"false"; a date as
    "11/20/2015" and a datetime as "11/20/2015 10:59:00 AM", the year in four digits. en-AU writes numbers alike
    and dates day first with a two-digit month: "5/01/2015", "5/01/2015 1:05:09 PM" (#189)."""
    if v is None or isinstance(v, str):
        return v
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, int):
        return str(v)
    if isinstance(v, DoubleDecimal):               # N9: a decimal kind writes its decimal
        return decimal_text(v.decimal)
    if isinstance(v, float) and math.isfinite(v):
        if v.is_integer():
            # N9: past 999999999999999, ToDecimal's "G": exact within a long, else (decimal)double's 15 digits
            # (measured, review 2026-12-01: 1.2345678901234567E+28 is "12345678901234600000000000000"); past a
            # decimal, "R"
            if abs(v) <= 999999999999999 or -2 ** 63 <= v < 2 ** 63:
                return str(int(v))
            if abs(v) < 7.9228162514264337593543950335e28:
                return str(int(Decimal(format(v, ".14e"))))
        text = "%.15G" % v
        return text if float(text) == v else "%.17G" % v
    if isinstance(v, dt.datetime) and culture == "":
        raise _error("Converting a datetime value to text in the invariant culture isn't supported yet.")
    if isinstance(v, dt.datetime) and v.tzinfo:
        from .helpers import format_dtz                  # D15: DateTimeZone.ToText's default (measured, #105h)
        return format_dtz(v, None, dtparse.CULTURE_DATA[culture])
    if isinstance(v, dt.datetime) and not v.tzinfo and not v.microsecond:
        hour = v.hour % 12 or 12
        return f"{_date_text(v, culture)} {hour}:{v.minute:02d}:{v.second:02d} {'AM' if v.hour < 12 else 'PM'}"
    if isinstance(v, dt.date) and not isinstance(v, dt.datetime):
        return _date_text(v, culture)                       # #date(5, 1, 1) is "1/1/0005" (en-AU "1/01/0005")
    # Infinities, fractional seconds, zones, times and durations aren't settled by a Desktop refresh yet.
    raise _error(f"Converting a {kind_of(v)} value to text isn't supported yet.")


def _date_text(v: dt.date, culture: str) -> str:
    if culture == "":
        return f"{v.month:02d}/{v.day:02d}/{v.year:04d}"   # the invariant culture: "01/05/2015" (#189)
    if _DAY_FIRST[culture]:
        return f"{v.day}/{v.month:02d}/{v.year:04d}"
    return f"{v.month}/{v.day}/{v.year:04d}"


def to_datetime(v: Any, culture: str) -> Any:
    if v is None or isinstance(v, dt.datetime) and not v.tzinfo:
        return v
    if isinstance(v, dt.date) and not isinstance(v, dt.datetime):
        return dt.datetime(v.year, v.month, v.day)
    if isinstance(v, str):
        return datetime_from_text(v, culture)
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return ole_to_datetime(v)
    raise MError("DataFormat.Error", "We couldn't convert to DateTime.", v)   # DateTime.From's default case


_NOT_DATE = "We couldn't convert to Date."
_MS_PER_DAY = 86_400_000
_ASCII_DIGITS = frozenset("0123456789")


def ole_date(n: Any) -> dt.date:
    """A number as Date.From reads it, an OLE Automation date (W7-W9): only inside the open range -657435 to 2958466
    (NaN and the infinities fail too), the day count rounded to the nearest millisecond half away from zero, then
    the fraction below zero still the time of day; the date part kept."""
    x = float(n)
    if not -657435.0 < x < 2958466.0:
        raise MError("DataFormat.Error", _NOT_DATE, n)
    ms = int(x * _MS_PER_DAY + (0.5 if x >= 0 else -0.5))
    if ms < 0:
        ms += 2 * ((-ms) % _MS_PER_DAY)
    try:
        return (_OLE_EPOCH + dt.timedelta(milliseconds=ms)).date()
    except OverflowError:
        raise MError("DataFormat.Error", _NOT_DATE, n) from None


def _null_text(s: str) -> bool:
    """W11: empty, U+0020 spaces only, or the word null in any case padded by U+0020 spaces alone."""
    t = s.strip(" ")
    return t == "" or len(t) == 4 and t.lower() == "null"


def _fast_iso_date(s: str) -> Optional[dt.date]:
    """W12: the whole text by its length: yyyy-MM-dd, yyyyMMdd, yyyy-MM (day 1), yyyy (1 January), ASCII digits
    only; None for any other text and for an impossible date (which goes on to the culture's parse)."""
    n = len(s)
    if n == 10 and s[4] == "-" and s[7] == "-":
        parts = (s[:4], s[5:7], s[8:])
    elif n == 8:
        parts = (s[:4], s[4:6], s[6:])
    elif n == 7 and s[4] == "-":
        parts = (s[:4], s[5:], "01")
    elif n == 4:
        parts = (s, "01", "01")
    else:
        return None
    if not all(ch in _ASCII_DIGITS for p in parts for ch in p):
        return None
    try:
        return dt.date(*(int(p) for p in parts))
    except ValueError:
        return None


def resolve_culture(culture: Any, default: str) -> str:
    """A culture argument as Power Query's GetCulture resolves it (W2, C5): null is ``default``; a name .NET doesn't
    know is C5's error; any name it knows resolves, neutral ones too, in .NET's own spelling where it has one."""
    from . import cultures
    name = default if culture is None else culture
    if not cultures.known(name):
        raise cultures.unsupported(name)
    return cultures.canonical(name)


def _exact_tokens(pattern: str) -> list[tuple[str, str]]:
    """A .NET custom date pattern as (kind, text) runs: a repeated letter is a field, quoted text and any other
    character a literal."""
    out, i = [], 0
    while i < len(pattern):
        ch = pattern[i]
        if ch in "'\"":
            j = pattern.index(ch, i + 1)
            out.append(("lit", pattern[i + 1:j]))
            i = j + 1
        elif ch in "dMy":
            j = i
            while j < len(pattern) and pattern[j] == ch:
                j += 1
            out.append(("field", pattern[i:j]))
            i = j
        else:
            out.append(("lit", ch))
            i += 1
    return out


def _try_parse_exact(text: str, culture: str) -> Optional[dt.date]:
    """W13: DateTime.TryParseExact(text, {LongDatePattern, ShortDatePattern}, culture): the whole text must follow one
    pattern with no extra white space; d and M take one or two digits, dd and MM two, yyyy four, a month or day name
    is matched without case, and a day name must be the date's own weekday (measured against .NET Framework 4 on
    15,558 texts, tests/test_m_covid_w_netfx.py)."""
    c = dtparse.CULTURE_DATA[culture]
    for pattern in (c.long_date, c.short_date):
        got = _match_exact(text, _exact_tokens(pattern), c)
        if got is not None:
            return got
    return None


def _match_exact(text: str, tokens: list[tuple[str, str]], c: Any) -> Optional[dt.date]:
    pos, year, month, day, weekday = 0, None, None, None, None
    for kind, tok in tokens:
        if kind == "lit":
            if not text.startswith(tok, pos):
                return None
            pos += len(tok)
            continue
        letter, n = tok[0], len(tok)
        if letter in "dM" and n >= 3:
            names = {("d", 3): c.abbr_days, ("d", 4): c.days, ("M", 3): c.abbr_months, ("M", 4): c.months}[letter, min(n, 4)]
            low = text[pos:].lower()
            best = max((i for i, name in enumerate(names) if name and low.startswith(name.lower())),
                       key=lambda i: len(names[i]), default=None)
            if best is None:
                return None
            pos += len(names[best])
            if letter == "d":
                weekday = best
            else:
                month = best + 1
            continue
        lo, hi = (1, 2) if n == 1 and letter in "dM" else (n, n) if letter in "dM" else (4, 4) if n >= 3 else (2, 2)
        j = pos
        while j < len(text) and j - pos < hi and text[j] in _ASCII_DIGITS:
            j += 1
        if j - pos < lo:
            return None
        value, pos = int(text[pos:j]), j
        if letter == "d":
            day = value
        elif letter == "M":
            month = value
        elif n >= 3:
            year = value
        else:
            if c.two_digit_year_max is None:
                return None
            year = c.two_digit_year_max // 100 * 100 + value
            if year > c.two_digit_year_max:
                year -= 100
    if pos != len(text) or None in (year, month, day):
        return None
    try:
        d = dt.date(year, month, day)
    except ValueError:
        return None
    if weekday is not None and (d.weekday() + 1) % 7 != weekday:   # .NET's DayOfWeek: 0 is Sunday
        return None
    return d


def to_date(v: Any, culture: str, zone: Optional[dt.tzinfo] = None) -> Any:
    """Date.From of a value, in a resolved culture; Table.TransformColumnTypes' date conversion is the same function
    (W1-W18). A datetimezone is read in ``zone``, the engine's time zone (None: the machine's)."""
    if v is None:
        return None
    kind = kind_of(v)
    if kind == "date":
        return v                                          # W3
    if kind == "datetime":
        return v.date()                                   # W5: truncated
    if kind == "datetimezone":
        try:                                              # W6: the offset isn't kept
            return (v.astimezone(zone) if zone is not None else v.astimezone()).date()
        except OverflowError:                             # ConvertTimeFromUtc clamps to DateTime's range (measured,
            return dt.date.max if v.year > 1 else dt.date.min   # .NET Framework 4.8, review 2026-12-01)
    if kind == "number":
        return ole_date(v)                                # W7-W9
    if kind != "text":
        raise MError("DataFormat.Error", _NOT_DATE, v)    # W10
    if _null_text(v):
        return None                                       # W11
    fast = _fast_iso_date(v)
    if fast is not None:
        return fast                                       # W12
    from . import cultures
    # W17 (measured 2026-12-01, #105d): a neutral culture parses; its patterns aren't held here, so the refusal below
    if culture not in dtparse.CULTURE_DATA:               # a culture .NET knows whose patterns aren't held here
        raise _error(f"Parsing a date in the culture '{culture}' isn't supported yet.")
    exact = _try_parse_exact(v, culture)
    if exact is not None:
        return exact                                      # W13
    try:
        d, timed = _parse_datetime(v, culture)            # W13, W14
    except MError as e:
        if e.reason != "DataFormat.Error" and not _time_marks(v, culture):
            raise                     # a refusal keeps its reason
        timed = True                  # unread, or rejected for its time marks whatever it reads as (W15)
    if timed:
        raise MError("DataFormat.Error", "We couldn't parse the input provided as a Date value.", v)   # W16
    return d.date()


def to_logical(v: Any, culture: str) -> Any:
    """Logical.From: "true" or "false" in any case (Microsoft's reference); a number is true unless 0."""
    if v is None or isinstance(v, bool):
        return v
    if isinstance(v, str):
        if v == "":
            return None           # a Desktop refresh: Logical.From("") is null (#104)
        low = v.lower()
        if low in ("true", "false"):
            return low == "true"
        raise _error("Could not convert to a logical.")
    if isinstance(v, (int, float)):
        return v != 0
    raise MError("DataFormat.Error", "We couldn't convert to Logical.", v)   # Logical.From's default case


def _converter(t: MType) -> Optional[Callable[[Any, str], Any]]:
    """The conversion a column typed ``t`` gets; None for ``any`` (no conversion)."""
    if t.kind == "number":
        return {None: to_number, "Int64.Type": to_int64, "Currency.Type": to_currency,
                "Percentage.Type": to_number}.get(t.facet)
    return {"text": to_text, "datetime": to_datetime, "date": to_date, "logical": to_logical}.get(t.kind)


# --- the functions -----------------------------------------------------------

def _binary_from_text(text: Any, encoding: Any = 0) -> Any:
    if text is None:
        return None
    _need(text, "text", "Binary.FromText")
    try:
        if encoding is None or type(encoding) is int and encoding == 0:
            return base64.b64decode("".join(text.split()), validate=True)
        if type(encoding) is int and encoding == 1:
            return bytes.fromhex(text)
    except (binascii.Error, ValueError):
        raise _error("The text isn't valid for its binary encoding.", "DataFormat.Error") from None
    raise _error(f"The binary encoding {encoding!r} isn't supported.")


def _binary_decompress(data: Any, compression: Any) -> Any:
    if data is None:
        return None
    _need(data, "binary", "Binary.Decompress")
    from .values import binary_bytes
    data = binary_bytes(data)
    try:
        if type(compression) is int and compression == 1:   # Deflate: raw, as Desktop's "Enter data" stores rows
            return zlib.decompress(data, -zlib.MAX_WBITS)
        if type(compression) is int and compression == 0:   # Compression.GZip
            return gzip.decompress(data)
    except (zlib.error, OSError, EOFError):
        raise _error("The data couldn't be decompressed.", "DataFormat.Error") from None
    raise _error(f"The compression type {compression!r} isn't supported.")


def _json_value(v: Any) -> Any:
    if isinstance(v, list):
        return [_json_value(x) for x in v]
    if isinstance(v, dict):
        return Record.of({k: _json_value(x) for k, x in v.items()})
    return v


def _no_constant(name: str) -> Any:
    raise _error(f"We found an error in the JSON ({name} isn't JSON).", "DataFormat.Error")


def _json_document(source: Any, encoding: Any = None) -> Any:
    from .values import LazyBinary, binary_bytes
    if isinstance(source, LazyBinary):
        source = binary_bytes(source)
    if isinstance(source, bytes):
        if encoding not in (None, 65001):
            raise _error(f"The text encoding {encoding!r} isn't supported.")
        try:
            source = source.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise _error("The JSON isn't valid UTF-8.", "DataFormat.Error") from None
    _need(source, "text", "Json.Document")
    try:
        return _json_value(json.loads(source, parse_float=float, parse_constant=_no_constant))
    except json.JSONDecodeError as e:
        raise _error(f"We found an error in the JSON ({e.msg}).", "DataFormat.Error") from None


def _columns(spec: Any, width: int, what: str) -> tuple[list[str], list[MType]]:
    """A Table.FromRows / #table columns argument: null, a count, a list of names or a table type."""
    if spec is None:
        return [f"Column{i + 1}" for i in range(width)], [ANY] * width
    if isinstance(spec, (int, float)) and not isinstance(spec, bool) and what != "Table.Combine":
        if not float(spec).is_integer() or spec < 0:
            raise _error(f"{what} needs a whole number of columns.")
        n = int(spec)
        return [f"Column{i + 1}" for i in range(n)], [ANY] * n
    if isinstance(spec, list):
        for name in spec:
            _need(name, "text", what)
        return list(spec), [ANY] * len(spec)
    if isinstance(spec, MType) and spec.kind == "table" and spec.fields is not None:
        return [n for n, _ in spec.fields], [t for _, t in spec.fields]
    raise _error(f"{what} needs column names, a column count or a table type.")


def _rows_table(rows: Any, columns: Any, what: str) -> Table:
    if not isinstance(rows, list):
        raise _error(f"{what} needs a list of rows, not {kind_of(rows)}.")
    for r in rows:
        if not isinstance(r, list):
            raise _error(f"{what} needs each row to be a list, not {kind_of(r)}.")   # a failed row raises its error
    width = max((len(r) for r in rows), default=0)
    names, types = _columns(columns, width, what)
    if len(set(names)) != len(names):
        raise _error(f"{what}: a column name is repeated.")
    for i, r in enumerate(rows):
        if len(r) != len(names):
            raise _error(f"{what}: row {i} has {len(r)} values and the table {len(names)} columns.")
    return Table(names, [list(r) for r in rows], types)


def _transform_column_types(evaluator: Any) -> Function:
    def call(table: Any, transforms: Any, culture: Any = None) -> Table:
        _need(table, "table", "Table.TransformColumnTypes")
        if isinstance(culture, Record):
            if any(k != "Culture" for k in culture.fields):
                raise _error("Table.TransformColumnTypes: only a culture record's Culture field is supported.")
            culture = force(culture["Culture"]) if "Culture" in culture else None
            if culture is not None and not isinstance(culture, str):      # the option is nullable text
                from .dates import value_source
                src = value_source(culture)
                if src is None:
                    raise _error(f"Table.TransformColumnTypes: a {kind_of(culture)} Culture option isn't supported "
                                 "yet.")
                raise MError("Expression.Error",
                             f"This function doesn't support the query option 'Culture' with value '{src}'.")
        elif culture is not None and not isinstance(culture, str):
            raise MError("Expression.Error", "The value for option 'Culture' is invalid.")
        # GetCulture never fails: a name .NET doesn't know is C5's error where a converter reads the CultureInfo
        unknown: Optional[MError] = None
        name = evaluator.culture
        if culture is not None:
            try:
                name = resolve_culture(culture, evaluator.culture)
            except MError as e:
                unknown, name = e, culture
        if not isinstance(transforms, list):
            raise _error("Table.TransformColumnTypes needs a list of {column, type} pairs.")
        transforms = [force(x) for x in transforms]
        pairs = [transforms] if len(transforms) == 2 and isinstance(transforms[0], str) else transforms
        rows = [keep_row(r, list(r)) for r in table.rows]     # an error row stays one (#370)
        types = list(table.types)
        changed: set[int] = set()
        for pair in pairs:
            pair = [force(x) for x in pair] if isinstance(pair, list) else pair
            if not (isinstance(pair, list) and len(pair) == 2 and isinstance(pair[0], str) and isinstance(pair[1], MType)):
                raise _error("Table.TransformColumnTypes needs {column, type} pairs.")
            col, t = pair
            i = table.index(col)
            if t.kind in ("list", "record", "table", "function"):
                raise _error(f"A column can't be converted to type {t.kind}.")
            conv = _converter(t)
            if conv is None and t.kind != "any":
                raise _error(f"Converting a column to {t.facet or t.kind} isn't supported yet.")
            # Which cells read the culture: Date.From, DateTime.From and Text.From for every value (GetCultureInfo
            # before their switch); the Number.From family only for text; Logical.From never
            reads = "every" if t.kind in ("date", "datetime", "text") else "text" if t.kind == "number" else "none"
            if conv is not None:
                for r in rows:
                    cell = r[i]
                    if isinstance(cell, CellError):
                        continue
                    needs = reads == "every" or reads == "text" and isinstance(cell, str)
                    try:
                        if unknown is not None and needs:
                            raise unknown
                        if conv is to_date:
                            r[i] = to_date(cell, name, evaluator.time_zone)
                        elif needs and cell is not None and name not in CULTURES:
                            raise _error(f"The culture '{name}' isn't supported yet.")
                        else:
                            r[i] = conv(cell, name)
                    except MError as e:
                        r[i] = CellError(e)
            types[i] = t.with_nullable()      # HL24: the From function's declared return, always nullable
            changed.add(i)
        from .table_ops import carry_keys, derived  # J26: a key using a converted column is dropped
        colmap = [None if i in changed else i for i in range(len(table.columns))]
        # ReplaceColumns (add, reorder, remove, rename): unordered through it, a sort on a converted column lost (J14)
        return derived(carry_keys(Table(list(table.columns), rows, types), table, colmap), table,
                       lambda u: call(u, transforms, culture), colmap)
    return Function("Table.TransformColumnTypes", call, 2, 3)


def _table_combine(tables: Any, columns: Any = None) -> Table:
    if not isinstance(tables, list):
        raise _error("Table.Combine needs a list of tables.")
    for t in tables:
        _need(t, "table", "Table.Combine")
    given: Optional[list[MType]] = None
    if columns is None:
        names: list[str] = []
        for t in tables:
            names += [c for c in t.columns if c not in names]
    else:
        names, given = _columns(columns, 0, "Table.Combine")
        if not (isinstance(columns, MType)):
            given = None
    types = []
    for k, n in enumerate(names):
        if given is not None:
            types.append(given[k])
            continue
        seen = {t.types[t.columns.index(n)] for t in tables if n in t.columns}
        types.append(seen.pop() if len(seen) == 1 and all(n in t.columns for t in tables) else ANY)
    rows = [[r[t.columns.index(n)] if n in t.columns else None for n in names] for t in tables for r in t.rows]
    return Table(names, rows, types)


def _fn(name: str, call: Callable[..., Any], lo: int, hi: int) -> Function:
    return Function(name, call, lo, hi)


# --- #date, #datetime, #datetimezone, #time, #duration (the M specification's constructors) ----------------

def _whole(v: Any, what: str) -> int:
    if not (isinstance(v, (int, float)) and not isinstance(v, bool) and float(v).is_integer()):
        raise _error(f"{what} needs whole numbers.")
    return int(v)


def _seconds(v: Any, what: str) -> tuple[int, int]:
    """Whole seconds and microseconds of a seconds argument (fractions to 7 places in M; 6 kept here)."""
    if not (isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)):
        raise _error(f"{what} needs a number of seconds.")
    whole = math.floor(v)
    return whole, int((Decimal(str(v)) - whole) * 1_000_000)     # M keeps 100 ns; the 7th digit is dropped


_V = TypeVar("_V")


def _make(what: str, build: Callable[[], _V]) -> _V:
    try:
        return build()
    except (ValueError, OverflowError):
        raise _error(f"The arguments of {what} don't make a valid value.") from None


def _date(y: Any, m: Any, d: Any) -> dt.date:
    return _make("#date", lambda: dt.date(_whole(y, "#date"), _whole(m, "#date"), _whole(d, "#date")))


def _time_parts(h: Any, mi: Any, s: Any, what: str) -> tuple[int, int, int, int]:
    sec, micro = _seconds(s, what)
    if not 0 <= sec < 60 or micro >= 1_000_000:
        raise _error(f"The arguments of {what} don't make a valid value.")
    return _whole(h, what), _whole(mi, what), sec, micro


def _datetime(y: Any, m: Any, d: Any, h: Any, mi: Any, s: Any) -> dt.datetime:
    hh, mm, ss, us = _time_parts(h, mi, s, "#datetime")
    return _make("#datetime", lambda: dt.datetime(_whole(y, "#datetime"), _whole(m, "#datetime"),
                                                  _whole(d, "#datetime"), hh, mm, ss, us))


def _datetimezone(y: Any, m: Any, d: Any, h: Any, mi: Any, s: Any, oh: Any, om: Any) -> dt.datetime:
    base = _datetime(y, m, d, h, mi, s)
    # DTZV 153-165: the hours a number, the minutes an Int32, the offset (int)(hours * 60 + minutes) minutes, of either
    # signs; DateTimeOffset refuses one past 14 hours (measured: 841 minutes), as its out-of-range error
    if not (isinstance(oh, (int, float)) and not isinstance(oh, bool)):
        raise _error("#datetimezone needs whole numbers.")
    total = oh * 60 + _whole(om, "#datetimezone")
    if not math.isfinite(total) or abs(math.trunc(total)) > 14 * 60:
        raise _error("The DateTimeZone operation failed because the resulting value falls outside the range of "
                     "allowed values.")
    out = base.replace(tzinfo=dt.timezone(dt.timedelta(minutes=math.trunc(total))))
    try:                                       # DateTimeOffset's UTC must be in 0001-9999 too (DTZV 153-165;
        out.astimezone(dt.timezone.utc)        # measured, .NET Framework 4.8, review 2026-12-01)
    except OverflowError:
        raise _error("The DateTimeZone operation failed because the resulting value falls outside the range of "
                     "allowed values.") from None
    return out


def _time(h: Any, mi: Any, s: Any) -> dt.time:
    hh, mm, ss, us = _time_parts(h, mi, s, "#time")
    if (hh, mm, ss, us) == (24, 0, 0, 0):
        return dt.time(0)          # the specification allows 24:00:00; a Desktop refresh gives 00:00:00 (#104)
    return _make("#time", lambda: dt.time(hh, mm, ss, us))


def _duration(d: Any, h: Any, mi: Any, s: Any) -> dt.timedelta:
    for v in (d, h, mi, s):
        if not (isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)):
            raise _error("#duration needs numbers.")
    return _make("#duration", lambda: dt.timedelta(days=d, hours=h, minutes=mi, seconds=s))


# A value, or a callable that takes the evaluator (for functions that read its culture).
LIBRARY: dict[str, Any] = {
    "Binary.FromText": _fn("Binary.FromText", _binary_from_text, 1, 2),
    "BinaryEncoding.Base64": 0,
    "BinaryEncoding.Hex": 1,
    "Binary.Decompress": _fn("Binary.Decompress", _binary_decompress, 2, 2),
    "Compression.GZip": 0,
    "Compression.Deflate": 1,
    "Json.Document": _fn("Json.Document", _json_document, 1, 2),
    "Table.FromRows": _fn("Table.FromRows", lambda rows, columns=None: _rows_table(rows, columns, "Table.FromRows"), 1, 2),
    "#table": _fn("#table", lambda columns, rows: _rows_table(rows, columns, "#table"), 2, 2),
    "Table.TransformColumnTypes": _transform_column_types,
    "Table.Combine": _fn("Table.Combine", _table_combine, 1, 2),
    "#date": _fn("#date", _date, 3, 3),
    "#datetime": _fn("#datetime", _datetime, 6, 6),
    "#datetimezone": _fn("#datetimezone", _datetimezone, 8, 8),
    "#time": _fn("#time", _time, 3, 3),
    "#duration": _fn("#duration", _duration, 4, 4),
    "#infinity": float("inf"),
    "#nan": float("nan"),
    "Int64.Type": INT64_TYPE,
    "Currency.Type": CURRENCY_TYPE,
    "Percentage.Type": PERCENTAGE_TYPE,
}

# Tier 1 above; tier 2, the table functions a query's steps use; tier 3, local files; tier 5, Python scripts
# (pivot-studio ADR-0020); tier 4, the web (Web.Contents, ADR-0013 amendment 4).
from .dates import DATES  # noqa: E402  (tier 1 too: dates, durations, List.Dates, Text.From, Text.PadStart)
from .lists import LISTS  # noqa: E402  (tier 1 too: List.Sum, List.Numbers, Text.ToBinary)
from .python import PYTHON  # noqa: E402
from .sources import SOURCES  # noqa: E402  (they import this module's conversions lazily)
from .tables import TABLES  # noqa: E402
from .web import WEB  # noqa: E402
from .table_ops import TABLE_OPS  # noqa: E402  (tier 2 too: sort, distinct, buffer, index, count, expand)

TABLES = {**TABLES, **TABLE_OPS}
from .joins import JOINS; TABLES.update(JOINS)  # noqa: E402,E702  (tier 2: Table.NestedJoin, Table.Join, ExpandTableColumn)

LIBRARY.update(DATES)
LIBRARY.update(LISTS)
LIBRARY.update(COVID_LISTS)
from .text import TEXT; LIBRARY.update(TEXT)  # noqa: E402,E702  (tier 1: Text.Combine … Comparer.*)
from .helpers import DECLARED, HELPERS  # noqa: E402  (tier 1: types, List.Count … DateTimeZone.*)
LIBRARY.update(HELPERS)
from .covid_lists import DECLARED_RETURNS; DECLARED_RETURNS.update(DECLARED)  # noqa: E402,E702  (HL84)
TIERS: dict[str, int] = {**{k: 1 for k in LIBRARY}, **{k: 2 for k in TABLES}, **{k: 3 for k in SOURCES},
                         **{k: 4 for k in WEB}, **{k: 5 for k in PYTHON}}
LIBRARY.update(TABLES)
LIBRARY.update(SOURCES)
LIBRARY.update(WEB)
LIBRARY.update(PYTHON)
LIBRARY_NAMES = frozenset(LIBRARY)
