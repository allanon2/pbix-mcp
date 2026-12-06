"""Number.IsNaN, Number.ToText, Table.ColumnCount and the ``#binary`` literal, as Power Query evaluates them
(pivot-studio #384, the leftovers of #105's sixth batch; rule ids are the audit's TB1-TB12 in pivot-studio's
``audit-m-helpers3`` notes, read from Desktop 2.157's M engine).

Number.ToText's formats are .NET Framework's numeric formatting (``numfmt``, pivot-studio #388), dispatched by the
number's kind as Desktop's Number.ConvertToText does (TB4-TB8).
"""
from __future__ import annotations

from decimal import Decimal
import math
from typing import Any, Optional

from . import numfmt
from .dates import cast_error
from .helpers2 import _int64
from .values import DoubleDecimal, Function, LazyBinary, MError, MType, force, kind_of
from .values import Refusal  # noqa: E402  (#399: refusals aren't M errors)

_NOT_BINARY = "We couldn't convert to Binary."            # Strings.Binary_NotConvertibleToBinary
_BYTE_RANGE = "The number is out of range of a byte value."  # Strings.NumberOutOfRangeByte
_EXPECTED_INTEGER = "We expected an integer value."        # Strings.Number_FormatFunction_ExpectedIntegerValue


# --- Number.IsNaN (TB1) -----------------------------------------------------------------------------------------

def _is_nan(number: Any) -> bool:
    number = force(number)
    if kind_of(number) != "number":
        raise cast_error(number, "Number")                 # `number as number`: null is refused too
    return isinstance(number, float) and math.isnan(number)


# --- Number.ToText (TB2-TB8) ------------------------------------------------------------------------------------

def _number_to_text(evaluator: Any) -> Function:
    def call(number: Any, fmt: Any = None, culture: Any = None) -> Any:
        from .library import _culture, resolve_culture
        number, fmt, culture = force(number), force(fmt), force(culture)
        if number is not None and kind_of(number) != "number":
            raise cast_error(number, "Number")             # TB2: the declared parameter types, at the call
        if fmt is not None and not isinstance(fmt, str):
            raise cast_error(fmt, "Text")
        if culture is not None and not isinstance(culture, str):
            raise cast_error(culture, "Text")
        if number is None:
            return None                                    # TB3: before the culture is resolved
        name = _culture(resolve_culture(culture, evaluator.culture), evaluator.culture)
        return number_text(number, "R" if fmt is None else fmt, name, fmt)   # TB4
    return Function("Number.ToText", call, 1, 3)


def number_text(number: Any, text: str, culture: str, fmt: Any = None) -> str:
    """Number.ConvertToText (Library.cs 3630; Text.From's number too, with no format): an ``x``/``X``/``d``/``D``
    format formats the number's Int64 once its double is whole (#388), any other is the kind's ToString (TB5-TB7):
    .NET Framework's formatting (``numfmt``). A FormatException is an Expression.Error with the format as detail."""
    nfi = numfmt.NUMBER_FORMAT_INFO.get(culture)
    if nfi is None:
        raise Refusal("Expression.Error", f"Formatting a number in the culture '{culture}' isn't supported yet.")
    try:
        if text[:1] in ("x", "X", "d", "D"):
            scientific = float(number)                     # AsScientific64; (long) of it must give it back
            if not (math.isfinite(scientific) and scientific.is_integer() and -2 ** 63 <= scientific < 2 ** 63):
                raise MError("Expression.Error", _EXPECTED_INTEGER, number)
            return numfmt.format_int(_int64(number), text, nfi, numfmt.INT64_PRECISION)
        if isinstance(number, DoubleDecimal):              # DecimalNumberValue: "R" in any case is "G"
            return numfmt.format_decimal(number.decimal, "G" if text in ("R", "r") else text, nfi)
        return _double_or_int32_text(float(number), text, nfi)
    except numfmt.NetFormatError as e:
        raise MError("Expression.Error", str(e), fmt) from None


def _double_or_int32_text(value: float, text: str, nfi: numfmt.NumberFormatInfo) -> str:
    """Int32NumberValue / DoubleNumberValue.ToString. The evaluator holds a whole double within 2^53 as an int, so a
    whole number within Int32 may be either kind; .NET writes the same text for both in every format but "R" with a
    precision (an Int32 raises "Format specifier was invalid.", a Double ignores the precision): refused (the
    differential's section D)."""
    if math.isfinite(value) and value.is_integer() and -2 ** 31 <= value < 2 ** 31:
        ch, digits = numfmt.parse_format_specifier(numfmt._c_string(text))
        # an exact "R" only is Int32's "G" (Equals, OrdinalIgnoreCase); "R5" or "R" and a NUL raise on an Int32
        if ch in ("R", "r") and (digits >= 0 or text not in ("R", "r")):
            raise Refusal("Expression.Error", f"Number.ToText with the format '{text}' isn't supported yet for a "
                                             "whole number: its kind (Int32 or Double) isn't held.", text)
        if text in ("R", "r"):
            text = "G"                                     # Int32NumberValue: "R" is "G" (the same text as R's)
    if (value > 999999999999999.0 or value < -999999999999999.0) and (math.isinf(value) or value.is_integer()):
        whole = _try_get_decimal(value)                    # TB6: ToDecimal().ToString("G"), the format ignored
        if whole is not None:
            return numfmt.format_decimal(whole, "G", nfi)
    return numfmt.format_double(value, text, nfi)


def _try_get_decimal(value: float) -> Optional[Decimal]:
    """DoubleNumberValue.TryGetDecimal of a whole double: exact within a long, else (decimal)double, .NET's
    VarDecFromR8 (``numfmt.decimal_from_double``, measured on 20,000 doubles, #388's review); None past a decimal
    (and for the infinities)."""
    if -2 ** 63 <= value < 2 ** 63:
        return Decimal(int(value))
    if math.isinf(value):
        return None
    return numfmt.decimal_from_double(value)


# --- Table.ColumnCount (TB9) ------------------------------------------------------------------------------------

def _column_count(table: Any) -> int:
    table = force(table)
    if kind_of(table) != "table":
        raise cast_error(table, "Table")                   # `table as table`
    return len(table.columns)                              # List.Count(Table.ColumnNames(table))


# --- #binary (TB10-TB12) ----------------------------------------------------------------------------------------

def _binary_literal(value: Any) -> Any:
    from .conversions import binary_from
    value = force(value)
    kind = kind_of(value)
    if kind == "list":
        items = value

        def load() -> bytes:                               # TB11: lazy; each item read as a number, then a byte
            out = bytearray()
            for item in items:
                item = force(item)
                if kind_of(item) != "number":
                    raise cast_error(item, "Number")
                n = _int64(item)
                if not 0 <= n <= 255:
                    raise MError("Expression.Error", _BYTE_RANGE, item)
                out.append(n)
            return bytes(out)
        return LazyBinary(load)
    if kind == "text":
        return binary_from(value)                          # TB12: Binary.FromText's base64
    raise MError("DataFormat.Error", _NOT_BINARY, value)   # TB10: null too


HELPERS3: dict[str, Any] = {
    "Number.IsNaN": Function("Number.IsNaN", _is_nan, 1, 1),
    "Number.ToText": _number_to_text,
    "Table.ColumnCount": Function("Table.ColumnCount", _column_count, 1, 1),
    "#binary": Function("#binary", _binary_literal, 1, 1),
}

DECLARED3: dict[str, MType] = {
    "Number.IsNaN": MType("logical"), "Number.ToText": MType("text", True), "Table.ColumnCount": MType("number"),
    "#binary": MType("any", True),
}
