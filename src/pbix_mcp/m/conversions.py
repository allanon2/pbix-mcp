"""Power Query's type conversions: Number.From and the number family (Int64/Int32/Int16/Int8/Byte, Single/Double/
Decimal, Currency, Percentage), Logical.From, Binary.From, Duration.From, DateTime.From and Time.From, and the
choice of conversion Table.TransformColumnTypes makes per target type (pivot-studio #105, #383). The rule ids are
``audit-m-conversions.md``'s, CV1-CV64 (Desktop 2.157's engine, ``Library.cs``, ``NumberValue.cs``,
``FastIsoDateTimeParser.cs``, ``TransformTypesHelper.cs``).

One code path: ``Table.TransformColumnTypes`` converts each cell by invoking the very Function its target type's
``X.From`` name binds to (CV60), with the step's culture as the culture argument, and the column's type is that
function's declared return (CV62).

Cultures: number text is read with the culture's NumberFormatInfo for the cultures ``dtparse`` holds (en-US, en-AU,
en, invariant: Windows' data); date and time text with ``dtparse``. Another culture .NET knows is refused, never
guessed. Text the fork's parsers can't read as .NET would is refused with "… isn't supported yet.": a DateTime text
with a zone or offset (.NET converts it to the machine's local time, CV43), a Time text past the fast ISO form that
the lenient parse reads (it needs NoCurrentDateDefault, CV47), a Time.From number that rounds to 24:00 or is NaN
(CV46).
"""
from __future__ import annotations

import datetime as dt
import math
import struct
from dataclasses import dataclass
from decimal import ROUND_DOWN, Decimal, localcontext
from typing import Any, Callable, Optional

from . import dtexact, dtparse
from .dates import cast_error, value_source
from .values import (ANY, CellError, DoubleDecimal, Function, MError, MType, Record, Table, decimal_number, force,
                     keep_row, kind_of, net_decimal, number_from_whole, over_15_digits)
from .values import Refusal  # noqa: E402  (#399: refusals aren't M errors)

# --- the frame (CV1-CV6) ------------------------------------------------------------------------------------------

BYTE_TYPE = MType("number", facet="Byte.Type")
INT16_TYPE = MType("number", facet="Int16.Type")
SINGLE_TYPE = MType("number", facet="Single.Type")
DOUBLE_TYPE = MType("number", facet="Double.Type")
DECIMAL_TYPE = MType("number", facet="Decimal.Type")
ROUNDING_MODE_TYPE = MType("number", facet="RoundingMode.Type")     # an enum type of numbers (IntEnumTypeValue)

# RoundingMode's values (L 9169-9177): the number each name stands for, and the engine's tie rules
UP, DOWN, AWAY_FROM_ZERO, TOWARD_ZERO, TO_EVEN = range(5)
_ROUNDING_NAMES = "RoundingMode.Up, RoundingMode.Down, RoundingMode.AwayFromZero, RoundingMode.TowardZero, " \
                  "RoundingMode.ToEven"

# CV3: Number.FromText's trim set (Library.whitespaceChars, L 14180-14185), which is also .NET's char.IsWhiteSpace
NET_WHITE = ("                　"
             "  \t\n\v\f\r\u0085")

_NOT_NUMBER = "We couldn't convert to Number."
_DATE_RANGE = "The Date operation failed because the resulting value falls outside the range of allowed values."
_DECIMAL_RANGE = "The number is out of range of a decimal value."
_TICKS_PER_DAY = 864_000_000_000
_DAYS_PER_TICK = 1.0 / _TICKS_PER_DAY            # TimeSpan.TotalDays multiplies by this (.NET)
_OLE_EPOCH = dt.datetime(1899, 12, 30)
_MS_PER_DAY = 86_400_000
_LONG = (-(2 ** 63), 2 ** 63 - 1)


def _nullable_text(v: Any) -> Optional[str]:
    """C1 on a ``nullable text`` parameter, at the call."""
    if v is not None and not isinstance(v, str):
        raise cast_error(v, "Text")
    return v


def _nullable_number(v: Any) -> Any:
    """C1 on a parameter of a number enum type (RoundingMode.Type, BinaryEncoding.Type): any number passes. The type
    word for an enum parameter is "Number" (hyp, CV1)."""
    if v is not None and kind_of(v) != "number":
        raise cast_error(v, "Number")
    return v


def _null_text(s: str) -> bool:
    from .library import _null_text as w11
    return w11(s)


def _resolve(culture: Any, evaluator: Any) -> str:
    """C4/C5: the culture's name, or "The specified culture is not supported." for a name .NET doesn't know."""
    from .library import resolve_culture
    return resolve_culture(culture, evaluator.culture)


def _num(x: float) -> Any:
    """A double as the evaluator holds one: a whole one within 2^53 as an int (not -0.0)."""
    if math.isfinite(x) and x.is_integer() and abs(x) <= 2 ** 53 and not (x == 0 and math.copysign(1, x) < 0):
        return int(x)
    return x


def _as_decimal(n: Any) -> Decimal:
    """NumberValue.AsDecimal: an Int32 or a whole double within a long exactly, any other double through
    ``(decimal)double`` (15 significant digits), a decimal kind its decimal; NaN, the infinities and |x| ≥ 7.9e28 are
    Expression.Error "The number is out of range of a decimal value." with the number as detail (CV27, CV32)."""
    from .lists import _to_decimal
    return _to_decimal(n)


def _ticks(v: dt.timedelta) -> int:
    return (v.days * 86_400 + v.seconds) * 10_000_000 + v.microseconds * 10


def _from_ticks(ticks: int) -> dt.timedelta:
    """A duration of 100 ns ticks; the fork keeps microseconds, so a 7th fractional digit is dropped (W26)."""
    us = abs(ticks) // 10
    return dt.timedelta(microseconds=-us if ticks < 0 else us)


def _engine_wall(v: dt.datetime, evaluator: Any) -> dt.datetime:
    """``UtcDateTime.AdjustForTimeZone(TimeZone)`` (TZH 35-38): the UTC instant as the engine zone's wall time, the
    offset dropped; ConvertTimeFromUtc clamps to DateTime's range (W6). Before 2008 Windows' own zone rules apply,
    which aren't held here: refused (HL53)."""
    from .helpers import _windows_rules, engine_zone
    zone = engine_zone(evaluator)
    try:
        utc: Optional[dt.datetime] = v.astimezone(dt.timezone.utc).replace(tzinfo=None)
    except OverflowError:
        utc = None
    if utc is not None:
        _windows_rules(utc, zone)
    try:
        return v.astimezone(zone).replace(tzinfo=None)
    except OverflowError:
        return dt.datetime.max if v.year > 1 else dt.datetime.min


# --- Number.From (CV7-CV16) ---------------------------------------------------------------------------------------

def _to_oadate(wall: dt.datetime, original: Any) -> Any:
    """CV9-CV10: DateTime.ToOADate, after the engine's year check: ticks from 1899-12-30 truncated to whole
    milliseconds toward zero, a negative day count encoded with the time of day still added."""
    if wall.year < 100:
        raise MError("Expression.Error", _DATE_RANGE, original)
    delta = wall - _OLE_EPOCH
    us = (delta.days * 86_400 + delta.seconds) * 1_000_000 + delta.microseconds
    millis = abs(us) // 1000 * (-1 if us < 0 else 1)
    if millis < 0:
        frac = -((-millis) % _MS_PER_DAY)            # C#'s remainder takes the dividend's sign
        if frac != 0:
            millis -= (_MS_PER_DAY + frac) * 2
    return _num(millis / _MS_PER_DAY)


def number_from(value: Any, culture: Any, evaluator: Any) -> Any:
    """Number.From (L 2899-2913): the culture is read for text only, by Number.FromText (CV2)."""
    kind = kind_of(value)
    if kind == "number":
        return value                                                  # CV7
    if kind == "text":
        return number_from_text(value, culture, evaluator)            # CV16
    if kind == "logical":
        return 1 if value else 0                                      # CV8
    if kind == "datetime":
        return _to_oadate(value, value)                               # CV9
    if kind == "date":
        return _to_oadate(dt.datetime(value.year, value.month, value.day), value)
    if kind == "time":                                                # CV12: TimeSpan.TotalDays
        return _num(float(_ticks(dt.timedelta(hours=value.hour, minutes=value.minute, seconds=value.second,
                                              microseconds=value.microsecond))) * _DAYS_PER_TICK)
    if kind == "duration":                                            # CV13
        return _num(float(_ticks(value)) * _DAYS_PER_TICK)
    if kind == "datetimezone":                                        # CV11
        return _to_oadate(_engine_wall(value, evaluator), value)
    if kind == "null":
        return None                                                   # CV14
    raise MError("DataFormat.Error", _NOT_NUMBER, value)              # CV15


# --- Number.FromText (CV17-CV24) ----------------------------------------------------------------------------------

@dataclass(frozen=True)
class NumberFormat:
    """What NumberValue.TryParse reads of a culture's NumberFormatInfo (Windows' data, as .NET Framework gives it;
    the infinity symbols are Windows 10's, as ``shorthand``'s)."""
    neg: str = "-"
    pos: str = "+"
    dec: str = "."
    group: str = ","
    currency: str = "$"
    percent: str = "%"
    nan: str = "NaN"
    pinf: str = "∞"
    ninf: str = "-∞"
    negative_pattern: int = 1
    neutral: bool = False


NUMBER_FORMATS: dict[str, NumberFormat] = {
    "en-US": NumberFormat(), "en-AU": NumberFormat(), "en": NumberFormat(neutral=True),
    "": NumberFormat(currency="¤", pinf="Infinity", ninf="-Infinity"),
}


def number_format(name: str) -> NumberFormat:
    if name not in NUMBER_FORMATS:
        raise Refusal("Expression.Error", f"Parsing a number in the culture '{name}' isn't supported yet.")
    return NUMBER_FORMATS[name]


_FAIL = object()


def number_from_text(text: Any, culture: Any, evaluator: Any) -> Any:
    """Number.FromText (L 2832-2852, CV17): null; the 25-character trim; empty is null before the culture is read;
    the culture (C5); NumberValue.TryParse; a failure is null when the original text passes W11's test, else
    DataFormat.Error with the text as detail."""
    if text is None:
        return None
    trimmed = text.strip(NET_WHITE)
    if trimmed == "":
        return None
    nf = number_format(_resolve(culture, evaluator))
    value = try_parse_number(trimmed, nf)
    if value is not _FAIL:
        return value
    if _null_text(text):
        return None
    raise MError("DataFormat.Error", _NOT_NUMBER, text)


def try_parse_number(s: str, nf: NumberFormat) -> Any:
    """NumberValue.TryParse(s, NumberStyles.Any, culture) (NV 709-726): the small decimal, the percent, the hard
    parse, in that order; ``_FAIL`` when none reads it."""
    v = _small_decimal(s, nf)
    if v is not _FAIL:
        return v
    v = _percent(s, nf)
    if v is not _FAIL:
        return v
    return _hard(s, nf)


def _ascii_digits(s: str, i: int, n: int) -> int:
    """SmallDecimalParser.ParseDigits: the value of ``n`` ASCII digits, -1 when any isn't one."""
    out = 0
    for k in range(i, i + n):
        ch = s[k] if k < len(s) else "\0"
        if not "0" <= ch <= "9":
            return -1
        out = out * 10 + ord(ch) - 48
    return out


def _small_decimal(s: str, nf: NumberFormat, i: int = 0, n: Optional[int] = None) -> Any:
    """CV19, SmallDecimalParser (SDP 9-117): a one-character sign, then at most 9 characters of ASCII digits around
    one decimal separator, at most 5 after it; an Int32, or numerator / 10^n as a double. Never a neutral culture."""
    n = len(s) - i if n is None else n
    if n < 1:
        return _FAIL
    c = s[i]
    if "0" <= c <= "9":
        got = _unsigned(s, i, n, nf)
    elif len(nf.neg) == 1 and c == nf.neg:
        got = _unsigned(s, i + 1, n - 1, nf)
        got = _FAIL if got is _FAIL else (-got[0], got[1])
    elif len(nf.pos) == 1 and c == nf.pos:
        got = _unsigned(s, i + 1, n - 1, nf)
    else:
        return _FAIL
    if got is _FAIL:
        return _FAIL
    num, den = got
    return num if den == 1 else float(num) / float(den)


def _unsigned(s: str, i: int, n: int, nf: NumberFormat) -> Any:
    if not 1 <= n <= 9 or nf.neutral:
        return _FAIL
    whole = _ascii_digits(s, i, n)
    if whole != -1:
        return whole, 1
    if n == 1 or len(nf.dec) != 1:
        return _FAIL
    k = s.find(nf.dec, i, i + n)
    if k == -1:
        return _FAIL
    a = k - i
    b = n - (a + 1)
    whole = 0
    if a > 0:
        whole = _ascii_digits(s, i, a)
        if whole == -1:
            return _FAIL
    if b == 0:
        return whole, 1
    if b <= 5:
        frac = _ascii_digits(s, k + 1, b)
        if frac != -1:
            den = 10 ** b
            return whole * den + frac, den
    return _FAIL


def _compare_partial(s: str, index: int, target: str, reverse: bool) -> bool:
    """NumberValue.ComparePartialString (NV 612-632), its bounds check after every character included: a symbol
    ending at the text's last character (forward) or starting at its first (reverse) doesn't match."""
    k, step = (len(target) - 1, -1) if reverse else (0, 1)
    for _ in range(len(target)):
        if s[index] != target[k]:
            return False
        index += step
        k += step
        if index >= len(s) or index < 0:
            return False
    return True


def _scan(s: str, nf: NumberFormat, start: int, end: int, reverse: bool, counts: list[int]) -> int:
    """NumberValue.SearchNumberText (NV 634-660): negative signs and percent symbols counted inward, white space
    (char.IsWhiteSpace) skipped."""
    k = start
    while (k >= end) if reverse else (k <= end):
        if _compare_partial(s, k, nf.neg, reverse):
            counts[1] += 1
            k += -len(nf.neg) if reverse else len(nf.neg)
            continue
        if _compare_partial(s, k, nf.percent, reverse):
            counts[0] += 1
            k += -len(nf.percent) if reverse else len(nf.percent)
            continue
        if s[k] not in NET_WHITE:
            break
        k += -1 if reverse else 1
    return k


def _percent(s: str, nf: NumberFormat) -> Any:
    """CV20 (NV 662-707): exactly one percent symbol and at most one negative sign at the ends, around a number read
    by the small decimal then the hard parse; its AsDecimal / 100, a decimal kind. AsDecimal's own error (NaN, ±∞,
    past a decimal) is not caught."""
    counts = [0, 0]
    i = _scan(s, nf, 0, len(s) - 1, False, counts)
    j = _scan(s, nf, len(s) - 1, i, True, counts)
    if not (j >= i and counts[0] == 1 and counts[1] <= 1):
        return _FAIL
    inner = _small_decimal(s, nf, i, j - i + 1)
    if inner is _FAIL:
        inner = _hard(s[i:j + 1], nf)
    if inner is _FAIL:
        return _FAIL
    d = _as_decimal(inner)
    with localcontext() as ctx:
        ctx.prec = 60
        exact = d / 100                                  # review 2026-12-03: .NET's division keeps an exact
    sign, digits, exp = exact.as_tuple()                 # quotient that fits 96 bits at scale <= 28
    if int("".join(map(str, digits)) or "0") < 2 ** 96 and -exp <= 28:
        d = exact
    else:
        with localcontext() as ctx:
            ctx.prec = 28
            d = d / 100
    if counts[1] == 1:
        d = d.copy_negate()
    return decimal_number(d)


def _white(ch: str) -> bool:
    return ch == " " or "\t" <= ch <= "\r"


def _match(s: str, i: int, sym: str) -> Optional[int]:
    """Number.MatchChars: ``sym`` at ``i`` (a U+00A0 in it matches a space too); the index after it, else None."""
    if not sym:
        return None
    j = i
    for ch in sym:
        c = s[j] if j < len(s) else "\0"
        if c != ch and not (ch == " " and c == " "):
            return None
        j += 1
    return j


_SIGN, _PARENS, _DIGITS, _NONZERO, _DECIMAL, _CURRENCY = 1, 2, 4, 8, 16, 32


def parse_number(s: str, nf: NumberFormat) -> Optional[tuple[bool, str, int, bool]]:
    """.NET Framework's Number.ParseNumber under NumberStyles.Any with the currency symbol allowed, then its
    trailing-NUL check: (negative, significant digits, scale, whether a decimal point was read) or None. The value is
    0.<digits> × 10^scale. White space is U+0009-U+000D and U+0020; after a sign with no currency symbol yet, white
    space ends the leading part (NumberNegativePattern 1); "," between the integer digits once one is read."""
    n = len(s)

    def at(k: int) -> str:
        return s[k] if k < n else "\0"
    state, neg, cur, i = 0, False, nf.currency, 0
    while True:
        ch = at(i)
        if not _white(ch) or (state & _SIGN and not state & _CURRENCY and nf.negative_pattern != 2):
            nxt = None if state & _SIGN else _match(s, i, nf.pos)
            if nxt is not None:
                state |= _SIGN
                i = nxt
                continue
            nxt = None if state & _SIGN else _match(s, i, nf.neg)
            if nxt is not None:
                state |= _SIGN
                neg = True
                i = nxt
                continue
            if ch == "(" and not state & _SIGN:
                state |= _SIGN | _PARENS
                neg = True
                i += 1
                continue
            nxt = None if cur is None else _match(s, i, cur)
            if nxt is not None:
                state |= _CURRENCY
                cur = None
                i = nxt
                continue
            break
        i += 1
    digits: list[str] = []
    scale = 0
    while True:
        ch = at(i)
        if "0" <= ch <= "9":
            state |= _DIGITS
            if ch != "0" or state & _NONZERO:
                digits.append(ch)
                if not state & _DECIMAL:
                    scale += 1
                state |= _NONZERO
            elif state & _DECIMAL:
                scale -= 1
            i += 1
            continue
        nxt = None if state & _DECIMAL else _match(s, i, nf.dec)
        if nxt is not None:
            state |= _DECIMAL
            i = nxt
            continue
        nxt = _match(s, i, nf.group) if state & _DIGITS and not state & _DECIMAL else None
        if nxt is not None:
            i = nxt
            continue
        break
    if not state & _DIGITS:
        return None
    if at(i) in "eE":
        temp = i
        i += 1
        negexp = False
        nxt = _match(s, i, nf.pos)
        if nxt is not None:
            i = nxt
        else:
            nxt = _match(s, i, nf.neg)
            if nxt is not None:
                i, negexp = nxt, True
        if "0" <= at(i) <= "9":
            exp = 0
            while "0" <= at(i) <= "9":
                exp = exp * 10 + ord(at(i)) - 48
                i += 1
                if exp > 1000:
                    exp = 9999
                    while "0" <= at(i) <= "9":
                        i += 1
            scale += -exp if negexp else exp
        else:
            i = temp
    while True:
        ch = at(i)
        if not _white(ch):
            nxt = None if state & _SIGN else _match(s, i, nf.pos)
            if nxt is not None:
                state |= _SIGN
                i = nxt
                continue
            nxt = None if state & _SIGN else _match(s, i, nf.neg)
            if nxt is not None:
                state |= _SIGN
                neg = True
                i = nxt
                continue
            if ch == ")" and state & _PARENS:
                state &= ~_PARENS
                i += 1
                continue
            nxt = None if cur is None else _match(s, i, cur)
            if nxt is not None:
                cur = None
                i = nxt
                continue
            break
        i += 1
    if state & _PARENS:
        return None
    if not state & _NONZERO and not state & _DECIMAL:
        neg = False
    if any(c != "\0" for c in s[i:]):                                  # TrailingZeros
        return None
    return neg, "".join(digits), scale, bool(state & _DECIMAL)


def _hard(s: str, nf: NumberFormat) -> Any:
    """CV21 (NV 749-883): .NET's double.TryParse and decimal.TryParse; both → the double, or a DoubleDecimal past 15
    significant digits (N4); only the double → it; only the decimal → a decimal kind; neither → TryParseInfinity.
    When the text isn't a number, double.TryParse still reads the culture's NaN and infinity symbols (Trim()ed)."""
    parsed = parse_number(s, nf)
    if parsed is None:
        t = s.strip(NET_WHITE)
        if t == nf.pinf:
            return math.inf
        if t == nf.ninf:
            return -math.inf
        if t == nf.nan:
            return math.nan
        return _FAIL
    neg, digits, scale, _ = parsed
    sign = "-" if neg else ""
    if digits:
        x = float(f"{sign}0.{digits[:50]}e{scale}")                    # the number buffer keeps 50 digits
        d = net_decimal(f"0.{digits}e{scale}")
    else:
        x, d = (-0.0 if neg else 0.0), Decimal(0)
    if d is not None and neg:
        d = d.copy_negate()                              # review 2026-12-03: unary minus rounds to 28 digits
    double_ok, decimal_ok = math.isfinite(x), d is not None             # .NET Framework: an overflow is false
    if double_ok and decimal_ok:
        return DoubleDecimal(x, d) if over_15_digits(d) else _num(x)
    if double_ok:
        return _num(x)
    if decimal_ok:
        return decimal_number(d)
    for ch in s:                                                       # TryParseInfinity
        if ch == "-":
            return -math.inf
        if "0" <= ch <= "9" or ch in "eE":
            break
    return math.inf


# --- Number.Round as the From functions call it (CV26-CV28) -------------------------------------------------------

def rounding_mode(mode: Any) -> int:
    """RoundingMode.Type.GetValue (IE 156-169): null is ToEven; a number naming a mode by value (4.0 too); any
    other number is the enum error with the number as detail."""
    if mode is None:
        return TO_EVEN
    if not (isinstance(mode, float) and math.isnan(mode)) and mode in (0, 1, 2, 3, 4):
        return int(mode)
    raise MError("Expression.Error", f"The value for a 'RoundingMode.Type' enumeration was not one of the allowed "
                                     f"values: '{_ROUNDING_NAMES}'.", mode)


def round_core(number: Decimal, digits: int, mode: int) -> Decimal:
    """NumberValue.RoundCore (NV 571-607) in decimal arithmetic: scaled by 10^digits, +0.5 toward the sign,
    truncated; only an exact tie takes the mode. The decimal's scale follows .NET's (a tie at 4 places keeps 5)."""
    with localcontext() as ctx:
        ctx.prec = 60
        factor = Decimal(10) ** digits if digits >= 0 else Decimal(1).scaleb(digits)
        num = number * factor
        if abs(num) > Decimal("79228162514264337593543950335"):      # ScaleNumber's overflow: unscaled
            factor, num = Decimal(1), number
        if num == number and digits != 0:
            return Decimal(0) if digits <= 0 else number
        num2 = num + (Decimal("0.5") if number > 0 else Decimal("-0.5"))
        num3 = num2.to_integral_value(rounding=ROUND_DOWN)
        if num2 == num3:
            if mode == TO_EVEN:
                if abs(num2 % 2) == 1:
                    num2 += Decimal("-1.0") if number > 0 else Decimal("1.0")
                return num2 / factor
            if mode == TOWARD_ZERO:
                return num.to_integral_value(rounding=ROUND_DOWN) / factor
            if mode == AWAY_FROM_ZERO:
                return num2 / factor
            if mode == UP:
                return (num2 if number > 0 else num2 + Decimal("1.0")) / factor
            return (num2 - Decimal("1.0") if number > 0 else num2) / factor
        return num3 / factor


def net_round(n: Any, digits: int, mode: int) -> Any:
    """NumberValue.Round (NV 514-524): the decimal result as a decimal kind; when AsDecimal fails the number itself
    (CV28)."""
    try:
        d = _as_decimal(n)
    except MError:
        return n
    return decimal_number(round_core(d, digits, mode))


def _whole64(n: Any) -> Optional[int]:
    """NumberValue.TryGetInt64: a whole value within a long."""
    if isinstance(n, DoubleDecimal):
        d = n.decimal
        if d == d.to_integral_value() and _LONG[0] <= d <= _LONG[1]:
            return int(d)
        return None
    if isinstance(n, int):
        return n if _LONG[0] <= n <= _LONG[1] else None
    if math.isfinite(n) and n.is_integer() and -2.0 ** 63 <= n < 2.0 ** 63:
        return int(n)
    return None


_INT_RANGES = {  # TypeCode: (lo, hi, message, past a long first?)
    "Int64": (_LONG[0], _LONG[1], "The number is out of range of a 64 bit integer value."),
    "Int32": (-(2 ** 31), 2 ** 31 - 1, "The number is out of range of a 32 bit integer value."),
    "Int16": (-32768, 32767, "The number is out of range of a 16 bit integer value."),
    "Int8": (-128, 127, "The number is out of range of an 8 bit integer value."),
    "Byte": (0, 255, "The number is out of range of a byte value."),
}


def from_int_type(value: Any, culture: Any, mode: Any, type_code: str, evaluator: Any) -> Any:
    """FromIntType (L 3851-3871, CV25-CV31): Number.From; null before the mode is looked at; Number.Round to 0
    places; ToInt64 (Int16, Int8, Byte: its 64-bit error past a long first), ToInt32, then the type's range; the
    detail is the rounded number."""
    n = number_from(value, culture, evaluator)
    if n is None:
        return None
    rounded = net_round(n, 0, rounding_mode(mode))
    lo, hi, message = _INT_RANGES[type_code]
    whole = _whole64(rounded)
    if type_code == "Int32":
        if whole is None or not lo <= whole <= hi:
            raise MError("Expression.Error", message, rounded)
        return number_from_whole(whole)
    if whole is None:
        raise MError("Expression.Error", _INT_RANGES["Int64"][2], rounded)
    if not lo <= whole <= hi:
        raise MError("Expression.Error", message, rounded)
    return number_from_whole(whole)


def from_non_int_type(value: Any, culture: Any, type_code: str, evaluator: Any) -> Any:
    """FromNonIntType (L 3918-3932, CV32): Single narrows the double to a float (an overflow is ±∞); Double is the
    double; Decimal the decimal through AsDecimal's conversion."""
    n = number_from(value, culture, evaluator)
    if n is None:
        return None
    if type_code == "Double":
        return _num(float(n))
    if type_code == "Single":
        x = float(n)
        try:
            return _num(struct.unpack("f", struct.pack("f", x))[0])
        except OverflowError:
            return math.inf if x > 0 else -math.inf
    return decimal_number(_as_decimal(n))


_CURRENCY_RANGE = (Decimal("-922337203685477.5808"), Decimal("922337203685477.5807"))


def currency_from(value: Any, culture: Any, mode: Any, evaluator: Any, this: Any) -> Any:
    """Currency.From (L 3686-3699, CV33): Number.From; Number.Round to 4 places; AsDecimal (its own error for NaN,
    ±∞, past a decimal); the range, whose error's detail is the function value; the decimal kept with its scale."""
    n = number_from(value, culture, evaluator)
    if n is None:
        return None
    d = _as_decimal(net_round(n, 4, rounding_mode(mode)))
    if not _CURRENCY_RANGE[0] <= d <= _CURRENCY_RANGE[1]:
        raise MError("Expression.Error", f"The number is out of range of a currency value. Valid values are from "
                                         f"{_CURRENCY_RANGE[0]} to {_CURRENCY_RANGE[1]}. ", this)
    return decimal_number(d)


def percentage_from(value: Any, culture: Any, evaluator: Any) -> Any:
    """Percentage.From (L 3720-3728, CV34): a decimal kind as is, anything else its decimal."""
    n = number_from(value, culture, evaluator)
    if n is None or isinstance(n, DoubleDecimal):
        return n
    return decimal_number(_as_decimal(n))


# --- Logical.From (CV35-CV36) -------------------------------------------------------------------------------------

_NOT_LOGICAL = "We couldn't convert to Logical."


def _upper_invariant(s: str) -> str:
    from ._culture_casing_data import INVARIANT_UPPER
    return "".join(chr(INVARIANT_UPPER.get(ord(c), ord(c))) for c in s)


def _bool_try_parse(s: str) -> Optional[bool]:
    """.NET Framework's bool.TryParse: "True"/"False" ordinal ignoring case, then again with char.IsWhiteSpace and
    NUL trimmed from both ends."""
    for t in (s, s.strip(NET_WHITE + "\0")):
        u = _upper_invariant(t)
        if u == "TRUE":
            return True
        if u == "FALSE":
            return False
    return None


def logical_from_text(text: Any) -> Optional[bool]:
    """Logical.FromText (L 1499-1505, 1573-1580): W11 → null; bool.TryParse; else Expression.Error."""
    text = _nullable_text(text)
    if text is None or _null_text(text):
        return None
    got = _bool_try_parse(text)
    if got is None:
        raise MError("Expression.Error", _NOT_LOGICAL, text)
    return got


def logical_from(value: Any) -> Optional[bool]:
    """Logical.From (L 1518-1539): a number is true unless it equals 0 (NaN is true, -0 false)."""
    kind = kind_of(value)
    if kind == "logical":
        return value
    if kind == "text":
        return logical_from_text(value)
    if kind == "number":
        return not (value == 0)
    if kind == "null":
        return None
    raise MError("DataFormat.Error", _NOT_LOGICAL, value)


# --- Binary.From (CV37-CV38) --------------------------------------------------------------------------------------

_B64 = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/")


def _from_base64(s: str) -> Optional[bytes]:
    """Convert.FromBase64String (.NET Framework): U+0020, TAB, CR and LF ignored anywhere; whole 4-character groups,
    up to two "=" pads at the end; None when it throws."""
    import base64
    t = "".join(c for c in s if c not in " \t\r\n")
    if len(t) % 4:
        return None
    body = t.rstrip("=")
    if len(t) - len(body) > 2 or any(c not in _B64 for c in body):
        return None
    try:
        return base64.b64decode(t, validate=True)
    except ValueError:
        return None


def _from_hex(s: str) -> bytes:
    """Bytes.FromHexString (BYT 7-50)."""
    if len(s) % 2:
        raise MError("DataFormat.Error", "Hex string must contain an even number of characters.", s)
    out = bytearray()
    for k in range(0, len(s), 2):
        pair = []
        for ch in s[k:k + 2]:
            if not ("0" <= ch <= "9" or "a" <= ch <= "f" or "A" <= ch <= "F"):
                raise MError("DataFormat.Error", "Invalid hex digit.", ch)
            pair.append(int(ch, 16))
        out.append(pair[0] << 4 | pair[1])
    return bytes(out)


def binary_from(value: Any, encoding: Any = None) -> Any:
    """Binary.From (L 4108-4117, 4600-4618): the encoding is read only for text, by number value."""
    _nullable_number(encoding)
    kind = kind_of(value)
    if kind in ("binary", "null"):
        return value
    if kind != "text":
        raise MError("DataFormat.Error", "We couldn't convert to Binary.", value)
    if encoding is None or encoding == 0:
        got = _from_base64(value)
        if got is None:
            raise MError("Expression.Error", "Invalid binary encoding.", value)
        return got
    if encoding == 1:
        return _from_hex(value)
    raise MError("Expression.Error", "Invalid binary encoding.", encoding)


# --- Duration.From (CV39-CV41) ------------------------------------------------------------------------------------

_NOT_DURATION = "We couldn't convert to Duration."
_DURATION_LITERAL = "We couldn't parse the Duration literal."
_MAX_DAYS = 10_675_199
_XML_WHITE = " \t\n\r"


def _xsd_duration(s: str) -> Optional[int]:
    """XmlConvert.ToTimeSpan (xsd:duration) as ticks; None when it throws (the parse goes on). Years and months
    convert by a rule the code doesn't settle (CV40): refused when either isn't 0."""
    import re
    m = re.fullmatch(r"(-)?P(?:(\d+)Y)?(?:(\d+)M)?(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)(?:\.(\d+))?S)?)?",
                     s.strip(_XML_WHITE), re.ASCII)               # XmlConvert reads 0-9 only (review 2026-12-03)
    if not m or not any(m.group(k) for k in range(2, 8)):
        return None
    if "T" in m.group(0) and not any(m.group(k) for k in (5, 6, 7)):
        return None
    parts = [int(m.group(k) or 0) for k in range(2, 8)]
    if any(p > 2 ** 31 - 1 for p in parts):
        return None
    years, months, days, hours, minutes, seconds = parts
    days += years * 365 + months * 30                    # CV40: XsdDuration's year and month (measured 2026-12-03)
    ns = int(((m.group(8) or "") + "000000000")[:9])
    ticks = (((days * 24 + hours) * 60 + minutes) * 60 + seconds) * 10_000_000 + ns // 100
    if ticks > (2 ** 63 if m.group(1) else 2 ** 63 - 1):
        return None
    return -ticks if m.group(1) else ticks


def _wrap64(n: int) -> int:
    return (n + 2 ** 63) % 2 ** 64 - 2 ** 63


def _timespan_exact(s: str, positive: bool = True) -> Optional[int]:
    """TimeSpan.TryParseExact with the formats "%d", "d\\.h\\:m", "d\\.h\\:m\\:s", "d\\.h\\:m\\:s\\.FFFFFFF",
    "h\\:m", "h\\:m\\:s", "h\\:m\\:s\\.FFFFFFF" (DUV 10-13): days 1-8 digits, hours, minutes and seconds 1-2 digits
    within 23, 59, 59; 1-7 fraction digits; days ≤ 10 675 199. TryTimeToTicks (.NET Framework): whole milliseconds
    within TimeSpan's, then milliseconds × 10 000 plus the fraction in Int64, which wraps; a positive parse fails on a
    negative sum. With AssumeNegative (``positive`` False) the wrapped sum is returned for the caller to negate, so
    TimeSpan.MinValue's text parses (Desktop, v_duration_min)."""
    import re
    m = re.fullmatch(r"(?:(\d{1,8})\.)?(\d{1,2}):(\d{1,2})(?::(\d{1,2})(?:\.(\d{0,7}))?)?|(\d{1,8})", s, re.ASCII)   # .NET reads 0-9 only
    if not m:
        return None
    if m.group(5) == "":
        raise Refusal("Expression.Error", "Duration.From: a duration text ending in its fraction's separator isn't "
                                         "supported yet.")
    if m.group(6) is not None:
        days, hours, minutes, seconds, frac = int(m.group(6)), 0, 0, 0, ""
    else:
        days = int(m.group(1) or 0)
        hours, minutes, seconds = int(m.group(2)), int(m.group(3)), int(m.group(4) or 0)
        frac = m.group(5) or ""
        if hours > 23 or minutes > 59 or seconds > 59:
            return None
    if days > _MAX_DAYS:
        return None
    ms = (((days * 24 + hours) * 60 + minutes) * 60 + seconds) * 1000
    if ms > _LONG[1] // 10_000:                  # TimeSpan.MaxMilliSeconds
        return None
    ticks = _wrap64(ms * 10_000 + int((frac + "0000000")[:7]))
    return None if positive and ticks < 0 else ticks


def duration_try_parse(text: str) -> Optional[int]:
    """DurationValue.TryParse (DUV 134-159): an xsd:duration when the untrimmed text starts with "P" or "-P"; else
    Trim(), a leading "-" as AssumeNegative, and TimeSpan's exact formats."""
    if text.startswith(("P", "-P")):
        got = _xsd_duration(text)
        if got is not None:
            return got
    s = text.strip(NET_WHITE)
    negative = s.startswith("-")
    if negative:
        s = s[1:]
    ticks = _timespan_exact(s, positive=not negative)
    if ticks is None:
        return None
    if negative:
        ticks = _wrap64(-ticks)                  # TryParseByFormat: ticks = -ticks, in Int64
        if ticks > 0:
            return None
    return ticks


def duration_from_text(text: Any) -> Optional[dt.timedelta]:
    """Duration.FromText (L 8619-8626): W11 → null; else the parse, failing with Expression.Error."""
    text = _nullable_text(text)
    if text is None or _null_text(text):
        return None
    ticks = duration_try_parse(text)
    if ticks is None:
        raise MError("Expression.Error", _DURATION_LITERAL, text)
    return _from_ticks(ticks)


def duration_from(value: Any) -> Optional[dt.timedelta]:
    """Duration.From (L 8634-8661): a number is days, Math.Round(x × 864e9) ticks (half to even) by a checked cast."""
    kind = kind_of(value)
    if kind == "duration":
        return value
    if kind == "text":
        return duration_from_text(value)
    if kind == "number":
        try:
            ticks = round(float(value) * 864_000_000_000.0)
        except (ValueError, OverflowError):
            raise MError("DataFormat.Error", _NOT_DURATION, value) from None
        if not _LONG[0] <= ticks <= _LONG[1]:
            raise MError("DataFormat.Error", _NOT_DURATION, value)
        return _from_ticks(ticks)
    if kind == "null":
        return None
    raise MError("DataFormat.Error", _NOT_DURATION, value)


# --- the fast ISO parser (FIP 51-273) ------------------------------------------------------------------------------

def _fip_date(s: str, i: int, n: int) -> Optional[tuple[int, int, int]]:
    if n == 10 and s[i + 4] == "-" and s[i + 7] == "-":
        y, m, d = _ascii_digits(s, i, 4), _ascii_digits(s, i + 5, 2), _ascii_digits(s, i + 8, 2)
    elif n == 8:
        y, m, d = _ascii_digits(s, i, 4), _ascii_digits(s, i + 4, 2), _ascii_digits(s, i + 6, 2)
    elif n == 7 and s[i + 4] == "-":
        y, m, d = _ascii_digits(s, i, 4), _ascii_digits(s, i + 5, 2), 1
    elif n == 4:
        y, m, d = _ascii_digits(s, i, 4), 1, 1
    else:
        return None
    return (y, m, d) if min(y, m, d) >= 0 else None


def _is_decimal_point(ch: str) -> bool:
    return ch in ".,"


def _parse_ticks(s: str, i: int, n: int) -> int:
    num = _ascii_digits(s, i, n)
    if num == -1:
        return -1
    return int(float(num) * 10000000.0 / float(10 ** n))


def _fip_time(s: str, i: int, n: int) -> Optional[tuple[int, int, int, int]]:
    """FastIsoDateTimeParser.TryParseTime (FIP 160-211): HH, HH:mm, HH:mm:ss[.f], HHmm, HHmmss[.f]; a fraction of 1-7
    digits after "." or "," only after the seconds."""
    hour = minute = second = ticks = 0
    if n < 2:
        return None
    hour = _ascii_digits(s, i, 2)
    i, n = i + 2, n - 2
    if n >= 3 and s[i] == ":":
        minute = _ascii_digits(s, i + 1, 2)
        i, n = i + 3, n - 3
        if n >= 3 and s[i] == ":":
            second = _ascii_digits(s, i + 1, 2)
            i, n = i + 3, n - 3
            if 2 <= n <= 8 and _is_decimal_point(s[i]):
                ticks = _parse_ticks(s, i + 1, n - 1)
                n = 0
    elif n >= 2:
        minute = _ascii_digits(s, i, 2)
        i, n = i + 2, n - 2
        if n >= 2:
            second = _ascii_digits(s, i, 2)
            i, n = i + 2, n - 2
            if 2 <= n <= 8 and _is_decimal_point(s[i]):
                ticks = _parse_ticks(s, i + 1, n - 1)
                n = 0
    if n == 0 and min(hour, minute, second, ticks) >= 0:
        return hour, minute, second, ticks
    return None


def fast_iso_datetime(s: str) -> Optional[dt.datetime]:
    """FastIsoDateTimeParser.TryParseDateTime (FIP 71-89, 257-273) on the untrimmed text: a 10-character yyyy-MM-dd
    or 8-character yyyyMMdd date, "T", a time; an impossible value (hour 24, 30 February) is None."""
    n = len(s)
    date = time = None
    if n >= 11 and s[10] == "T":
        date, time = _fip_date(s, 0, 10), _fip_time(s, 11, n - 11)
    elif n >= 9 and s[8] == "T":
        date = _fip_date(s, 0, 8)
        time = _fip_time(s, 9, n - 9) if date is not None else None
    if date is None or time is None:
        return None
    try:
        return dt.datetime(*date, *time[:3]) + dt.timedelta(microseconds=time[3] // 10)
    except (ValueError, OverflowError):
        return None


def fast_iso_time(s: str) -> Optional[dt.time]:
    """FastIsoDateTimeParser.TryParseTime (FIP 51-69): the whole text a time; hour 24 is None."""
    t = _fip_time(s, 0, len(s))
    if t is None:
        return None
    try:
        return (dt.datetime(1, 1, 1, *t[:3]) + dt.timedelta(microseconds=t[3] // 10)).time()
    except (ValueError, OverflowError):
        return None


# --- DateTime.From (CV42-CV44) ------------------------------------------------------------------------------------

_NOT_DATETIME = "We couldn't convert to DateTime."
_CANT_PARSE_DATETIME = "We couldn't parse the input provided as a DateTime value."


def _held_dates(name: str, what: str) -> dtparse.DateCulture:
    if name not in dtparse.CULTURE_DATA:
        raise Refusal("Expression.Error", f"Parsing a {what} in the culture '{name}' isn't supported yet.")
    return dtparse.CULTURE_DATA[name]


def datetime_from_text(text: str, name: str, evaluator: Any) -> dt.datetime:
    """InstantParser.TryParseDateTime (IP 130-161): the fast ISO date-time; then (step 2, the culture's full and
    sortable patterns: every text they read, the lenient parse reads to the same wall time: hyp) .NET's lenient
    DateTime.TryParse, kept (IP 149) when the text has no zone, or when DateTimeOffset.TryParse(text, AssumeUniversal)
    reads it with offset zero ("Z", "+00:00"): that one is the machine's local time (CV43, #385: the engine zone's
    wall time, as .NET Framework's AdjustTimeZoneToLocal); any other offset fails the parse."""
    from .helpers import engine_clock, engine_zone
    fast = fast_iso_datetime(text)
    if fast is not None:
        return fast
    _held_dates(name, "datetime")
    try:
        got = dtparse.try_parse_zoned(text, name, clock=engine_clock(evaluator), zone=engine_zone(evaluator))
    except dtparse.Unsupported as e:
        raise Refusal("Expression.Error", str(e)) from None
    if got is None:
        raise MError("DataFormat.Error", _CANT_PARSE_DATETIME, text)
    wall, offset, time_only = got
    if offset is None:
        return wall
    dto = dtparse.try_parse_offset(text, name, engine_clock(evaluator), engine_zone(evaluator))   # AssumeUniversal: the text's own offset, as it has one
    if dto is None or dto[1] != 0:
        raise MError("DataFormat.Error", _CANT_PARSE_DATETIME, text)
    local = _to_local(wall, offset, evaluator, time_only)
    if local is None:
        raise MError("DataFormat.Error", _CANT_PARSE_DATETIME, text)
    return local


_TICKS_PER_DAY = 864_000_000_000
_MAX_TICKS = 3_155_378_975_999_999_999


def _to_local(wall: dt.datetime, offset: int, evaluator: Any, time_only: bool = False) -> Optional[dt.datetime]:
    """DetermineTimeZoneAdjustments for a DateTime read with an offset (.NET Framework: no ±14:00 check), which is
    AdjustTimeZoneToLocal: a wall time on 0001-01-01 less the offset plus the engine zone's offset of now (bTimeOnly)
    or of that wall time, wrapped by a day when negative; else the UTC instant (wall less offset) as the engine
    zone's wall time, or, when that UTC time is outside DateTime's range, plus the zone's offset of the wall time.
    A result outside the range fails (None). Before 2008 Windows' own zone rules apply, not held: refused (HL53)."""
    from .helpers import _wall_ticks, _windows_rules, engine_zone, wall_offset
    zone = engine_zone(evaluator)

    def offset_of(w: dt.datetime) -> int:        # tz.GetUtcOffset(w), w unspecified: read as the zone's wall time
        return int(wall_offset(w, zone).total_seconds()) * 10_000_000

    ticks = _wall_ticks(wall)
    if ticks < _TICKS_PER_DAY:
        when = evaluator.now_utc.astimezone(zone).replace(tzinfo=None) if time_only else wall
        local = ticks - offset + offset_of(when)
        if local < 0:
            local += _TICKS_PER_DAY
    else:
        utc = ticks - offset
        if not 0 <= utc <= _MAX_TICKS:
            local = utc + offset_of(wall)
        else:
            when = dt.datetime.min + dt.timedelta(microseconds=utc // 10)
            _windows_rules(when, zone)
            # GetUtcOffsetFromUtc, added in ticks (the sum may pass DateTime's range, which fails below); within two
            # days of either end of the range the offset is read two days inside it (no zone changes offset there)
            edge = dt.timedelta(days=2)
            near = when - edge if when > dt.datetime.max - edge else when + edge if when < dt.datetime.min + edge \
                else when
            off = near.replace(tzinfo=dt.timezone.utc).astimezone(zone).utcoffset()
            assert off is not None
            local = utc + int(off.total_seconds()) * 10_000_000
    if not 0 <= local <= _MAX_TICKS:
        return None                                  # Format_DateOutOfRange
    return dt.datetime.min + dt.timedelta(microseconds=local // 10)


def datetime_from(value: Any, culture: Any, evaluator: Any) -> Optional[dt.datetime]:
    """DateTime.From (L 7566-7587): the culture first, for every kind (CV2)."""
    name = _resolve(culture, evaluator)
    kind = kind_of(value)
    if kind == "datetime":
        return value
    if kind == "text":
        return None if _null_text(value) else datetime_from_text(value, name, evaluator)
    if kind == "date":
        return dt.datetime(value.year, value.month, value.day)
    if kind == "time":
        return dt.datetime.combine(_OLE_EPOCH.date(), value)          # FromCommon.BaseDate
    if kind == "datetimezone":
        return _engine_wall(value, evaluator)
    if kind == "number":
        from .helpers import _ole_datetime                           # W7-W9: FromOADate
        try:
            return _ole_datetime(value)
        except MError:
            raise MError("DataFormat.Error", _NOT_DATETIME, value) from None
    if kind == "null":
        return None
    raise MError("DataFormat.Error", _NOT_DATETIME, value)


# --- Time.From (CV45-CV48) ----------------------------------------------------------------------------------------

_NOT_TIME = "We couldn't convert to Time."
_CANT_PARSE_TIME = "We couldn't parse the input provided as a Time value."


def time_from_text(text: str, name: str, evaluator: Any) -> dt.time:
    """InstantParser.TryParseTime (IP 51-88): the fast ISO time; then DateTime.TryParseExact with the culture's long
    and short time patterns (NoCurrentDateDefault, AssumeLocal); then the lenient DateTime.TryParse
    (NoCurrentDateDefault), kept only when its date is 0001-01-01 and the lower-cased text holds no date separator,
    no "t" and starts with no sign (CV47, #385). Each keeps the time of day."""
    from .helpers import engine_clock, engine_zone
    fast = fast_iso_time(text)
    if fast is not None:
        return fast
    c = _held_dates(name, "time")
    for fmt in (c.long_time, c.short_time):
        got = dtexact.try_parse_exact(text, fmt, name, _local_now_ticks(evaluator), datetime=True,
                                      no_current_date_default=True)
        if got is not None:                      # these patterns read no offset: AssumeLocal leaves the ticks
            return (dt.datetime.min + dt.timedelta(microseconds=got.ticks // 10)).time()
    failed = MError("Expression.Error", _CANT_PARSE_TIME, text)
    low = text.lower()
    if c.date_sep in low or "t" in low or low.startswith(("-", "+")):
        raise failed                             # IP 75 refuses whatever the parse gives
    try:
        zoned = dtparse.try_parse_zoned(text, name, no_current_date_default=True, clock=engine_clock(evaluator),
                                        zone=engine_zone(evaluator))
    except dtparse.Unsupported as e:
        raise Refusal("Expression.Error", f"Time.From: {e}") from None
    if zoned is None:
        raise failed
    wall, offset, time_only = zoned
    if offset is not None:
        local = _to_local(wall, offset, evaluator, time_only)
        if local is None:
            raise failed
        wall = local
    if (wall.year, wall.month, wall.day) != (1, 1, 1):
        raise failed
    return wall.time()


def _local_now_ticks(evaluator: Any) -> Callable[[Optional[int]], int]:
    """GetDateTimeNow for a DateTime parse: the machine's local now (the engine zone's wall time of the clock)."""
    from .helpers import _wall_ticks, engine_clock, engine_zone

    def now_ticks(_offset: Optional[int]) -> int:
        utc = engine_clock(evaluator)()
        return _wall_ticks(utc.astimezone(engine_zone(evaluator)).replace(tzinfo=None))
    return now_ticks


def time_from(value: Any, culture: Any, evaluator: Any) -> Optional[dt.time]:
    """Time.From (L 8300-8325): the culture first, for every kind (CV2); a date is an error (no date case)."""
    name = _resolve(culture, evaluator)
    kind = kind_of(value)
    if kind == "time":
        return value
    if kind == "text":
        return None if _null_text(value) else time_from_text(value, name, evaluator)
    if kind == "datetime":
        return value.time()
    if kind == "datetimezone":
        return _engine_wall(value, evaluator).time()
    if kind == "number":
        x = float(value)
        if x >= 1.0 or x < 0.0:
            raise MError("DataFormat.Error", _NOT_TIME, value)
        if math.isnan(x):
            raise Refusal("Expression.Error", "Time.From of NaN (an unchecked cast of NaN to ticks) isn't supported "
                                             "yet.")
        ticks = round(x * 864_000_000_000.0)
        if ticks >= _TICKS_PER_DAY:
            raise Refusal("Expression.Error", "Time.From of a number that rounds to 24:00 (a time the engine builds "
                                             "unchecked) isn't supported yet.")
        return (dt.datetime(1, 1, 1) + dt.timedelta(microseconds=ticks // 10)).time()
    if kind == "null":
        return None
    raise MError("DataFormat.Error", _NOT_TIME, value)


# --- the functions (CV1, CV4) -------------------------------------------------------------------------------------

def _culture_fn(name: str, body: Callable[..., Any], extra: int = 0) -> Callable[[Any], Function]:
    """A CultureSpecificFunctionValue2/3: (value, optional culture as nullable text[, optional roundingMode]);
    the culture and roundingMode are converted at the call (C1)."""
    def make(evaluator: Any) -> Function:
        fn: Function

        def call(value: Any, culture: Any = None, mode: Any = None) -> Any:
            _nullable_text(culture)
            _nullable_number(mode)
            return body(value, culture, mode, evaluator, fn)
        fn = Function(name, call, 1, 2 + extra)
        return fn
    return make


def _number_from_text_fn(evaluator: Any) -> Function:
    def call(text: Any, culture: Any = None) -> Any:
        _nullable_text(text)
        _nullable_text(culture)
        return number_from_text(text, culture, evaluator)
    return Function("Number.FromText", call, 1, 2)


def _int_fn(code: str) -> Callable[[Any], Function]:
    return _culture_fn(f"{code}.From", lambda v, c, m, ev, fn: from_int_type(v, c, m, code, ev), 1)


def _non_int_fn(code: str) -> Callable[[Any], Function]:
    return _culture_fn(f"{code}.From", lambda v, c, m, ev, fn: from_non_int_type(v, c, code, ev))


# --- Date.FromText, DateTime.FromText, Time.FromText (#381) ------------------------------------------------------

_CANT_PARSE_DATE = "We couldn't parse the input provided as a Date value."


def _from_text_with_format(kind: str, text: str, fmt: str, culture: Optional[str], evaluator: Any) -> Any:
    """FormatOptionsFunctionValue.ProcessOptions with a Format (FO 39-51), then the type's Convert (L 6554, 7511,
    8248): the format checked for the type's components; null or white-space text is null; DateTime.TryParseExact
    (AssumeLocal) with ResolveCulture(...).Value. Time's Convert ignores the format: the parse is Time.From's."""
    from . import cultures
    problem = dtexact.format_problem(kind, fmt)
    if problem is not None:
        raise MError("Parameter.Error", problem, Record.of({"Format": fmt}))
    if _null_text(text):
        return None
    name = evaluator.culture if culture is None else culture
    if not cultures.known(name) and kind == "time":
        fast = fast_iso_time(text)               # IP 55: the ISO time reads no culture, so a null provider passes
        if fast is not None:
            return fast
        raise Refusal("Expression.Error", f"Time.FromText with a Format in an unknown culture ('{name}'): .NET reads "
                                         "the null culture's time patterns and throws, which isn't supported.")
    if not cultures.known(name):
        # .Value with no GetCultureInfo check: an unknown name is a null provider, so .NET parses in Desktop's
        # process culture (v_dtz_format_16), not held (#382)
        what = {"date": "Date", "datetime": "DateTime", "time": "Time"}[kind]
        raise Refusal("Expression.Error", f"{what}.FromText with a Format in an unknown culture ('{name}') parses in "
                                         "Desktop's process culture, which isn't supported yet.")
    name = cultures.canonical(name)
    if kind == "time":
        try:
            return time_from_text(text, name, evaluator)
        except MError as e:
            if e.message == _CANT_PARSE_TIME:
                raise MError("DataFormat.Error", _CANT_PARSE_TIME,
                             Record.of({"Input": text, "Format": fmt, "Culture": culture})) from None
            raise
    _held_dates(name, kind)
    if kind == "date":
        failed = MError("DataFormat.Error", _CANT_PARSE_DATE, Record.of({"Input": text, "Format": fmt, "Culture": culture}))
    else:
        failed = MError("DataFormat.Error", _CANT_PARSE_DATETIME, Record.of({"Format": fmt, "Culture": culture}))
    try:
        got = dtexact.try_parse_exact(text, fmt, name, _local_now_ticks(evaluator), datetime=True)
    except dtexact.FormatError:
        raise Refusal("Expression.Error", f"{kind}.FromText with the format '{fmt}': .NET throws a FormatException "
                                         "that Desktop's refresh doesn't catch, so the refresh fails; not supported."
                     ) from None
    if got is None:
        raise failed
    wall = dt.datetime.min + dt.timedelta(microseconds=got.ticks // 10)
    if got.offset is not None:                   # "K" or "U": DetermineTimeZoneAdjustments, to the local time
        local = _to_local(wall, got.offset, evaluator, got.time_only)
        if local is None:
            raise failed
        wall = local
    return wall.date() if kind == "date" else wall   # DateValue keeps dateTime.Date


def _from_text_fn(kind: str, fn_name: str) -> Callable[[Any], Function]:
    """FormatOptionsFunctionValue.TypedInvoke (FO 21-37): null is null; options a record with a Format go to Convert,
    else (a record without one, or the legacy culture) TypedInvokeNoOptions: white-space text is null before the
    culture is resolved (GetCultureInfo: C5), then the type's ConvertFromText, which is X.From's text parse."""
    def factory(evaluator: Any) -> Function:
        from .helpers import _nullable_text as text_arg, _unpack
        from .library import resolve_culture, to_date

        def call(text: Any, options: Any = None) -> Any:
            s = text_arg(text)
            if s is None:
                return None
            if isinstance(options, Record):
                fmt, culture = _unpack(options)
                if fmt is not None:
                    return _from_text_with_format(kind, s, fmt, culture, evaluator)
            else:
                culture = text_arg(options)
            if _null_text(s):
                return None
            name = resolve_culture(culture, evaluator.culture)
            if kind == "date":
                from .helpers import engine_clock
                return to_date(s, name, evaluator.time_zone, engine_clock(evaluator), evaluator.time_zone)
            if kind == "datetime":
                return datetime_from_text(s, name, evaluator)
            return time_from_text(s, name, evaluator)
        return Function(fn_name, call, 1, 2)
    return factory


CONVERSIONS: dict[str, Any] = {
    "Number.From": _culture_fn("Number.From", lambda v, c, m, ev, fn: number_from(v, c, ev)),
    "Number.FromText": _number_from_text_fn,
    **{f"{code}.From": _int_fn(code) for code in ("Int64", "Int32", "Int16", "Int8", "Byte")},
    **{f"{code}.From": _non_int_fn(code) for code in ("Single", "Double", "Decimal")},
    "Currency.From": _culture_fn("Currency.From", lambda v, c, m, ev, fn: currency_from(v, c, m, ev, fn), 1),
    "Percentage.From": _culture_fn("Percentage.From", lambda v, c, m, ev, fn: percentage_from(v, c, ev)),
    "Logical.From": Function("Logical.From", logical_from, 1, 1, keeps=True),   # a logical as given (MD37)
    "Logical.FromText": Function("Logical.FromText", logical_from_text, 1, 1),
    "Binary.From": Function("Binary.From", binary_from, 1, 2),
    "Duration.From": Function("Duration.From", duration_from, 1, 1),
    "Duration.FromText": Function("Duration.FromText", duration_from_text, 1, 1),
    "DateTime.From": _culture_fn("DateTime.From", lambda v, c, m, ev, fn: datetime_from(v, c, ev)),
    "Time.From": _culture_fn("Time.From", lambda v, c, m, ev, fn: time_from(v, c, ev)),
    "Date.FromText": _from_text_fn("date", "Date.FromText"),
    "DateTime.FromText": _from_text_fn("datetime", "DateTime.FromText"),
    "Time.FromText": _from_text_fn("time", "Time.FromText"),
    "RoundingMode.Up": UP, "RoundingMode.Down": DOWN, "RoundingMode.AwayFromZero": AWAY_FROM_ZERO,
    "RoundingMode.TowardZero": TOWARD_ZERO, "RoundingMode.ToEven": TO_EVEN,
    "RoundingMode.Type": ROUNDING_MODE_TYPE,
    "Byte.Type": BYTE_TYPE, "Int16.Type": INT16_TYPE, "Single.Type": SINGLE_TYPE, "Double.Type": DOUBLE_TYPE,
    "Decimal.Type": DECIMAL_TYPE,
}

_N = lambda facet=None: MType("number", True, facet=facet)  # noqa: E731
# CV4: each function's declared return type (M28; the column type Table.TransformColumnTypes gives, CV62)
DECLARED_CONVERSIONS: dict[str, MType] = {
    "Number.From": _N(), "Number.FromText": _N(),
    **{f"{code}.From": _N(f"{code}.Type") for code in ("Int64", "Int32", "Int16", "Int8", "Byte", "Single", "Double",
                                                       "Decimal", "Currency", "Percentage")},
    "Logical.From": MType("logical", True), "Logical.FromText": MType("logical", True),
    "Binary.From": MType("binary", True),
    "Duration.From": MType("duration", True), "Duration.FromText": MType("duration", True),
    "DateTime.From": MType("datetime", True), "Time.From": MType("time", True),
    "Date.FromText": MType("date", True), "DateTime.FromText": MType("datetime", True),
    "Time.FromText": MType("time", True),
}


# --- Table.TransformColumnTypes (CV58-CV64, #383) -----------------------------------------------------------------

_UNRECOGNIZED = "The type specified wasn't recognized."
_NUMBER_ALIASES = {f"{c}.Type": f"{c}.From" for c in ("Byte", "Int8", "Int16", "Int32", "Int64", "Single", "Decimal",
                                                      "Double", "Currency", "Percentage")}
_NO_CULTURE = frozenset({"Duration.From", "Logical.From", "Binary.From"})   # built without one (TTH 160-165)
_BY_KIND = {"date": "Date.From", "datetime": "DateTime.From", "datetimezone": "DateTimeZone.From",
            "time": "Time.From", "duration": "Duration.From", "logical": "Logical.From", "binary": "Binary.From"}


def function_for_type(t: MType) -> Optional[str]:
    """TransformTypesHelper.GetFunctionValueFromType (TTH 82-174, CV60): the library name of the conversion a target
    type picks by its kind, None for the identity (any, anynonnull); a number type by its facet, any other number
    type (number, Day.Type, an enum) Number.From; any other text type Text.From; every other kind the error "The
    type specified wasn't recognized." with the kind's name. Guid.From isn't ported: refused."""
    kind = t.kind
    if kind in ("any", "anynonnull"):
        return None
    if kind == "number":
        return _NUMBER_ALIASES.get(t.facet or "", "Number.From")
    if kind == "text":
        if t.facet == "Guid.Type":
            raise Refusal("Expression.Error", "Converting a column to Guid.Type (Guid.From) isn't supported yet.")
        return "Text.From"
    if kind in _BY_KIND:
        return _BY_KIND[kind]
    from .helpers import _KIND_NAMES
    raise MError("Expression.Error", _UNRECOGNIZED, _KIND_NAMES.get(kind, kind.capitalize()))


def _options(options: Record) -> tuple[Any, Any]:
    """OptionRecordDefinition.CreateOptionsForFunction (ORD 120-150): Culture (nullable text) and MissingField
    (nullable MissingField.Type); another key, or a value that doesn't convert, is "This function doesn't support
    the query option '{0}' with value '{1}'." with the value's M source."""
    culture = missing = None
    for key in options.fields:
        value = force(options[key])
        ok = (key == "Culture" and (value is None or isinstance(value, str))
              or key == "MissingField" and (value is None or kind_of(value) == "number"))
        if not ok:
            src = value_source(value)
            if isinstance(value, str) and all(" " <= ch != "\x7f" for ch in value):
                src = '"' + value.replace('"', '""') + '"'                  # a text literal's source
            if src is None:
                raise Refusal("Expression.Error", f"Table.TransformColumnTypes: a {kind_of(value)} value for the "
                                                 f"option '{key}' isn't supported yet.")
            raise MError("Expression.Error", f"This function doesn't support the query option '{key}' with value "
                                             f"'{src}'.")
        if key == "Culture":
            culture = value
        else:
            missing = value
    return culture, missing


def transform_column_types(evaluator: Any) -> Function:
    def call(table: Any, transforms: Any, options: Any = None) -> Table:
        from .covid_lists import MISSING_ERROR, MISSING_USE_NULL, NULL_TYPE, _missing_field, DECLARED_RETURNS
        from .library import LIBRARY
        if not isinstance(table, Table):
            raise cast_error(table, "Table")
        if not isinstance(transforms, list):
            raise cast_error(transforms, "List")
        culture = missing = None
        if isinstance(options, Record):                                     # CV58
            culture, missing = _options(options)
        elif isinstance(options, str):
            culture = options
        elif options is not None:
            raise MError("Expression.Error", "The value for option 'Culture' is invalid.")
        items = [force(x) for x in transforms]
        pairs = [items] if items and isinstance(items[0], str) else items   # CV59: the first item text: one pair
        plan: list[tuple[str, Optional[Function]]] = []
        for pair in pairs:
            pair = force(pair)
            if not isinstance(pair, list):
                raise cast_error(pair, "List")
            if len(pair) < 2:
                raise MError("Expression.Error", "Table.TransformColumnTypes needs {column, type} pairs.")
            name, t = force(pair[0]), force(pair[1])
            if not isinstance(name, str):
                raise cast_error(name, "Text")
            if not isinstance(t, MType):
                raise cast_error(t, "Type")
            fname = function_for_type(t)                                    # CV60, at invocation
            fn = None
            if fname is not None:
                fn = LIBRARY[fname]
                fn = fn if isinstance(fn, Function) else fn(evaluator)
            plan.append((name, fn))
        seen: set[str] = set()
        for name, _ in plan:                                                # M29
            if name in seen:
                raise MError("Expression.Error", f"The field '{name}' already exists in the record.",
                             Record.of({"Name": name, "Value": None}))
            seen.add(name)
        mode = _missing_field(missing)
        columns = list(table.columns)
        by_column: dict[int, Optional[Function]] = {}
        appended: list[str] = []
        for name, fn in plan:
            if name in columns:
                by_column[columns.index(name)] = fn
            elif mode == MISSING_ERROR:                                     # M32
                raise MError("Expression.Error", f"The column '{name}' of the table wasn't found.", name)
            elif mode == MISSING_USE_NULL:
                appended.append(name)
        rows = []
        for r in table.rows:
            row = keep_row(r, list(r) + [None] * len(appended))             # an error row stays one (#370)
            for i, fn in by_column.items():
                cell = row[i]
                if fn is None or isinstance(cell, CellError):
                    continue
                try:                                                        # the step's culture, bound
                    row[i] = fn.invoke([cell] if culture is None or fn.name in _NO_CULTURE else [cell, culture])
                except MError as e:
                    row[i] = CellError(e)
            rows.append(row)
        types = list(table.types)
        for i, fn in by_column.items():                                     # CV62: the function's declared return
            types[i] = ANY if fn is None else DECLARED_RETURNS[fn.name]
        types += [NULL_TYPE] * len(appended)
        from .table_ops import carry_keys, derived                         # J26: a key using a converted column
        colmap = [None if i in by_column else i for i in range(len(columns))]   # is dropped
        out = Table(columns + appended, rows, types)
        return derived(carry_keys(out, table, colmap), table, lambda u: call(u, transforms, options), colmap)
    return Function("Table.TransformColumnTypes", call, 2, 3)
