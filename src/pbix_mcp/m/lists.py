"""Tier 1 of the library, continued: List.Sum (with Precision.*), List.Numbers and Text.ToBinary, as Power Query
evaluates them.

List.Sum works as Power Query's accumulator does, not by ``+``: null items are skipped, and the first non-null item
picks the accumulator. A number starts a double accumulator (each next item converted to a number, added as doubles
left to right); any other value starts from ``first - first`` and adds each item with the operator (durations sum; a
date, datetime or datetimezone is added to the zero duration; text and other values fail at once on ``-``).

List.Numbers gives ``start + increment * i`` for each i below ``count`` (so a fractional count rounds up).

Text.ToBinary encodes as .NET's encodings do: the text read as UTF-16 (a lone surrogate becomes U+FFFD), a byte order
mark only for UTF-8 and UTF-16 when asked, ASCII's unknown characters as ``?``.

Known differences, refused rather than guessed: Precision.Decimal; a sum over time values; an endless or very long
List.Numbers (Power Query streams it; lists here are built whole); code pages other than 65001, 1200, 1201, 20127 and
1252, and a 1252 character outside the code page (Power Query's fallback there depends on its runtime).
"""
from __future__ import annotations

import datetime as dt
import math
from typing import Any

from .values import MError, Record, force, kind_of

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
    """``first - first``: the default accumulator's start."""
    kind = kind_of(first)
    if kind == "duration" or kind in _DATELIKE:
        return dt.timedelta(0)
    if kind == "time":
        raise _error("List.Sum over time values isn't supported yet.")
    raise _operator_error("-", first, first)


def _add(total: Any, item: Any) -> Any:
    kt, ki = kind_of(total), kind_of(item)
    if kt == "duration" and ki == "duration":
        return total + item
    if kt == "duration" and ki in _DATELIKE:       # duration + date is that date moved
        return item + total
    if kt in _DATELIKE and ki == "duration":
        return total + item
    if "time" in (kt, ki) and "duration" in (kt, ki):
        raise _error("List.Sum over time values isn't supported yet.")
    raise _operator_error("+", total, item)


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
        if precision == PRECISION_DECIMAL:
            raise _error("List.Sum: Precision.Decimal isn't supported yet.")
    started, doubles, total = False, False, None
    for item in items:
        v = force(item)                            # an error item fails the sum when reached
        if v is None:
            continue
        if not started:
            started, doubles = True, _is_number(v)
            total = 0.0 if doubles else _zero(v)
        if doubles:
            if not _is_number(v):
                raise _cast(v, "Number")
            total += _as_double(v)
        else:
            total = _add(total, v)
    if not started:
        return None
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
    if c < 0:
        raise _error("The 'count' argument is out of range.", count)
    if math.isnan(c):                              # 0 < NaN is false: no items
        return []
    if c > MAX_NUMBERS:
        raise _error(f"List.Numbers: a list of more than {MAX_NUMBERS} items isn't supported yet.")
    n = math.ceil(c)                               # items while i < count
    s, step = _as_double(start), 1.0 if increment is None else _as_double(increment)
    return [_number(s + step * float(i)) for i in range(n)]


# --- Text.ToBinary ----------------------------------------------------------------------------------------------------

_CODECS = {65001: ("utf-8", b"\xef\xbb\xbf"), 1200: ("utf-16-le", b"\xff\xfe"), 1201: ("utf-16-be", b"\xfe\xff"),
           20127: ("ascii", b""), 1252: ("cp1252", b"")}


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
    if page < 0 or page > 65535:
        raise _error("The text encoding is invalid.", encoding)
    if page not in _CODECS:
        raise _error(f"Text.ToBinary: code page {page} isn't supported yet.")
    codec, preamble = _CODECS[page]
    s = _utf16_view(text)
    if page == 20127:
        return s.encode("ascii", "replace")
    try:
        body = s.encode(codec)
    except UnicodeEncodeError as e:                # 1252 only: the runtime's fallback isn't known
        raise _error(f"Text.ToBinary: the character {s[e.start]!r} isn't in code page {page}; "
                     "its replacement isn't supported yet.") from None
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
