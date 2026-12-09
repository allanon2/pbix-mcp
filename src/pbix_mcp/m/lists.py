"""Tier 1 of the library, continued: List.Sum (with Precision.*), List.Numbers and Text.ToBinary, as Power Query
evaluates them.

List.Sum works as Power Query's accumulator does, not by ``+``: null items are skipped, and the first non-null item
picks the accumulator. A number starts a double accumulator (each next item converted to a number, added as doubles
left to right), or with Precision.Decimal a decimal one (each item converted as .NET converts a double to decimal, an
overflow giving the doubles' sum's infinity; the result is held as the nearest double, refused past 15 significant digits); any other value starts from
``first - first`` and adds each item with the operator (durations sum; a date, datetime, datetimezone or time is
moved by the zero duration; text and other values fail at once on ``-``).

List.Numbers gives ``start + increment * i`` for each i below ``count`` (a fractional count rounds up; NaN, below
every number, is out of range).

Text.ToBinary encodes as .NET Framework's encodings do: the text read as UTF-16 (a lone surrogate becomes U+FFFD), a
byte order mark only for UTF-8 and UTF-16 when asked, ASCII's "?" per UTF-16 code unit (two for a character past
U+FFFF), code page 0 as the machine's ANSI page (1252 assumed, as on Desktop's oracle).

Known differences, refused rather than guessed: an endless or very long List.Numbers (Power Query streams it; lists
here are built whole); code pages other than 0, 65001, 1200, 1201, 20127, 1252 and 28591 (an unknown one is "The text
encoding is invalid." in Power Query, but which exist is the runtime's table), and a 1252 or 28591 character outside
the page (Windows' best-fit table, e.g. "ā" to "a", isn't ported); a Precision.Decimal sum past 28 digits.
"""
from __future__ import annotations

import math
from decimal import ROUND_HALF_EVEN, Decimal, localcontext
from typing import Any

from .values import (
    DoubleDecimal,
    MError,
    Record,
    decimal_number,
    force,
    kind_of,
    refused,  # noqa: E402  (#399: refusals aren't M errors)
)

PRECISION_DOUBLE, PRECISION_DECIMAL = 0, 1        # Precision.Type
MAX_NUMBERS = 10_000_000                          # the longest List.Numbers built whole

_DATELIKE = ("date", "datetime", "datetimezone")


def _error(message: str, detail: Any = None, reason: str = "Expression.Error") -> MError:
    return MError(reason, message, detail)


def _cast(value: Any, type_name: str) -> MError:
    from .dates import cast_error
    return cast_error(value, type_name)


def _kind_name(kind: str) -> str:
    from .dates import _KIND_NAME
    return _KIND_NAME[kind]


def _is_number(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _as_double(v: Any) -> float:
    try:
        return float(v)
    except OverflowError:                          # an int past a double's range is that double's infinity
        return math.inf if v > 0 else -math.inf


def _number(x: float) -> Any:
    """A double as the evaluator holds numbers: a whole one within 2^53 as an int."""
    if x.is_integer() and abs(x) <= 2 ** 53:
        return int(x)
    return x


def _operator_error(op: str, left: Any, right: Any) -> MError:
    kl, kr = kind_of(left), kind_of(right)
    text = f"We cannot apply operator {op} to types {_kind_name(kl)} and {_kind_name(kr)}."
    if op == "+" and kl == kr and kl in ("list", "record", "table"):
        text = text[:-1] + " - consider using operator &."
    return _error(text, Record.of({"Operator": op, "Left": left, "Right": right}))


# --- List.Sum ---------------------------------------------------------------------------------------------------------

def _zero(first: Any) -> Any:
    """``first - first``: the default accumulator's start (a duration, time or a date kind subtracts to a duration)."""
    if kind_of(first) in ("duration", "time") + _DATELIKE:
        from .ticks import MDuration
        return MDuration(0)
    raise _operator_error("-", first, first)


def _add(total: Any, item: Any) -> Any:
    """``total + item`` as the values add: a duration to a duration, a date kind or a time (either side)."""
    from .evaluate import add_duration
    kt, ki = kind_of(total), kind_of(item)
    if ki == "duration" and kt in ("duration", "time") + _DATELIKE:
        return add_duration(total, item)
    if kt == "duration" and ki in ("time",) + _DATELIKE:
        return add_duration(item, total)
    raise _operator_error("+", total, item)


# .NET's decimal: 96-bit coefficient, scale to 28.
_DEC_MAX = Decimal(2 ** 96 - 1)


def _to_decimal(v: Any) -> Decimal:
    """A number as .NET converts it to decimal: a whole double within a long exactly; otherwise rounded to 15
    significant digits ((decimal)double); NaN, the infinities and values past decimal's range fail."""
    if isinstance(v, Decimal):
        return v
    if isinstance(v, DoubleDecimal):               # N10: a decimal kind's own decimal
        return v.decimal
    x = _as_double(v)
    if math.isfinite(x) and x.is_integer() and -2 ** 63 <= x < 2 ** 63:
        return Decimal(int(x))
    if not math.isfinite(x) or abs(x) >= 7.9228162514264337593543950335e28:
        raise _error("The number is out of range of a decimal value.", v)
    d = Decimal(format(x, ".14e"))
    if d.as_tuple().exponent < -28:                # decimal's scale stops at 28 places
        d = d.quantize(Decimal("1e-28"))
    return d.normalize()        # (decimal)double drops trailing zeros (measured, .NET Framework 4: 1.5 is "1.5")


def _decimal_add(total: Any, item: Any) -> Any:
    """Precision.Decimal's add: as decimals, or on overflow the doubles' sum's sign as an infinity (or 0, NaN)."""
    if not _is_number(item) and not isinstance(item, Decimal):
        raise _operator_error("+", _number(float(total)) if isinstance(total, Decimal) else total, item)
    a, b = _to_decimal(total), _to_decimal(item)
    out = _net_decimal_sum(a, b)
    if out is None:
        f = float(a) + float(b)
        return math.nan if math.isnan(f) else math.copysign(math.inf, f) if f else 0
    return out


def _net_decimal_sum(a: Decimal, b: Decimal) -> Optional[Decimal]:
    """.NET's decimal ``a + b`` (N10), or None where it overflows: the exact sum at the larger scale while its
    coefficient fits 96 bits, else rounded once, half to even, to the largest scale whose ROUNDED coefficient fits
    (measured, .NET Framework 4.8, review 2026-12-01: 1E28 + 0.5 is 1E28, 1E27 + 0.25 is 1E27 + 0.2, MaxValue + 0.5
    overflows; R10-S1/N1: 7922816251426433759354395033.5 + 0.04 keeps scale 1, its rounded coefficient fitting)."""
    with localcontext() as ctx:
        ctx.prec = 120                             # exact: no 28-digit context rounding
        exact = a + b
        exp = exact.as_tuple().exponent
        while True:
            out = exact if exp == exact.as_tuple().exponent else \
                exact.quantize(Decimal(1).scaleb(exp), rounding=ROUND_HALF_EVEN)
            if abs(out.scaleb(-min(exp, 0))) <= _DEC_MAX:
                return out
            if exp >= 0:
                return None
            exp += 1


def _list_sum(items: Any, precision: Any = None) -> Any:
    items, precision = force(items), force(precision)
    if not isinstance(items, list):
        raise _cast(items, "List")
    if precision is not None:
        if not _is_number(precision):
            raise _cast(precision, "Number")
        if precision not in (PRECISION_DOUBLE, PRECISION_DECIMAL):
            raise _error("The value for a 'Precision.Type' enumeration was not one of the allowed values: "
                         "'Precision.Double, Precision.Decimal'.", precision)
    acc = SumAccumulator(precision)
    for item in items:
        acc.add(force(item))                       # an error item fails the sum when reached
    return acc.value()


class SumAccumulator:
    """List.Sum's accumulator: values added one by one as they arrive (Table.Group's rewrite pushes them, MR9)."""

    def __init__(self, precision: Any = None):
        self.decimal = precision == PRECISION_DECIMAL
        self.started, self.doubles, self.total = False, False, None

    def add(self, v: Any) -> None:
        if v is None:
            return
        decimal, started, doubles, total = self.decimal, self.started, self.doubles, self.total
        if not started:
            started, doubles = True, _is_number(v)
            total = (Decimal(0) if decimal else 0.0) if doubles else _zero(v)
        if doubles and decimal:                    # Decimal's number accumulator adds through the operator
            total = _decimal_add(total, v)
        elif doubles:
            if not _is_number(v):
                raise _cast(v, "Number")
            total += _as_double(v)
        else:
            total = _add(total, v)
        self.started, self.doubles, self.total = started, doubles, total

    def value(self) -> Any:
        started, doubles, total = self.started, self.doubles, self.total
        if not started:
            return None
        if isinstance(total, Decimal):             # N10: DecimalPrecision.Add's New(decimal), a decimal kind
            if total.as_tuple().exponent == 0 and len(total.as_tuple().digits) <= 15:
                return _number(float(total))       # a whole sum: the same value and text as the decimal's
            return decimal_number(total)           # its scale kept: Text.From writes every digit ("3.0")
        return _number(total) if doubles else total


# --- List.Numbers -----------------------------------------------------------------------------------------------------

def _list_numbers(start: Any, count: Any, increment: Any = None) -> list:
    start, count, increment = force(start), force(count), force(increment)
    for v in (start, count):
        if not _is_number(v):
            raise _cast(v, "Number")
    if increment is not None and not _is_number(increment):
        raise _cast(increment, "Number")
    c = _as_double(count)
    if c < 0 or math.isnan(c):                     # the comparison puts NaN below every number
        raise _error("The 'count' argument is out of range.", count)
    if c > MAX_NUMBERS:
        raise refused(_error(f"List.Numbers: a list of more than {MAX_NUMBERS} items isn't supported yet."))
    n = math.ceil(c)                               # items while i < count
    s, step = _as_double(start), 1.0 if increment is None else _as_double(increment)
    return [_number(s + step * float(i)) for i in range(n)]


# --- Text.ToBinary ----------------------------------------------------------------------------------------------------

_CODECS = {65001: ("utf-8", b"\xef\xbb\xbf"), 1200: ("utf-16-le", b"\xff\xfe"), 1201: ("utf-16-be", b"\xfe\xff"),
           20127: ("ascii", b""), 1252: ("cp1252", b""), 28591: ("latin-1", b"")}
ANSI_PAGE = 1252                                  # code page 0: .NET Framework's Encoding.Default, the machine's ANSI page


def _ascii(s: str) -> bytes:
    """.NET's ASCII replacement fallback: "?" per UTF-16 code unit, so a character past U+FFFF gives two."""
    return b"".join(c.encode("ascii") if ord(c) < 128 else b"??" if ord(c) > 0xFFFF else b"?" for c in s)


def _utf16_view(text: str) -> str:
    """The text as .NET holds it: surrogate pairs joined, a lone surrogate replaced by U+FFFD."""
    return text.encode("utf-16-le", "surrogatepass").decode("utf-16-le", "replace")


def _text_to_binary(text: Any, encoding: Any = None, bom: Any = None) -> Any:
    from .dates import _int32
    text, encoding, bom = force(text), force(encoding), force(bom)
    if text is not None and not isinstance(text, str):
        raise _cast(text, "Text")
    if encoding is not None and not _is_number(encoding):
        raise _cast(encoding, "Number")
    if bom is not None and not isinstance(bom, bool):
        raise _cast(bom, "Logical")
    if text is None:
        return None
    page = 65001 if encoding is None else _int32(encoding)
    if page == 0:
        page = ANSI_PAGE
    if page < 0 or page > 65535:
        raise _error("The text encoding is invalid.", encoding)
    if page not in _CODECS:
        raise refused(_error(f"Text.ToBinary: code page {page} isn't supported yet."))
    codec, preamble = _CODECS[page]
    s = _utf16_view(text)
    if page == 20127:
        return _ascii(s)
    try:
        body = s.encode(codec)
    except UnicodeEncodeError as e:                # 1252 and 28591: Windows' best-fit table isn't ported
        raise refused(_error(f"Text.ToBinary: the character {s[e.start]!r} isn't in code page {page}; "
                     "its replacement isn't supported yet.")) from None
    return (preamble if bom else b"") + body           # 1252 has no preamble


def _fn(name: str, call: Any, lo: int, hi: int) -> Any:
    from .values import Function
    return Function(name, call, lo, hi)


LISTS: dict[str, Any] = {
    "List.Sum": _fn("List.Sum", _list_sum, 1, 2),
    "List.Numbers": _fn("List.Numbers", _list_numbers, 2, 3),
    "Text.ToBinary": _fn("Text.ToBinary", _text_to_binary, 1, 3),
    "Precision.Double": PRECISION_DOUBLE,
    "Precision.Decimal": PRECISION_DECIMAL,
}
