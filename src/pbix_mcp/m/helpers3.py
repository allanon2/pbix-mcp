"""Number.IsNaN, Number.ToText, Table.ColumnCount and the ``#binary`` literal, as Power Query evaluates them
(pivot-studio #384, the leftovers of #105's sixth batch; rule ids are the audit's TB1-TB12 in pivot-studio's
``audit-m-helpers3`` notes, read from Desktop 2.157's M engine).

Number.ToText ports the formats a refresh meets by default: none (``"R"``) and ``"R"``/``"r"`` (TB5-TB7). Any other
format is .NET Framework's numeric formatting, refused by name rather than guessed (pivot-studio #388).
"""
from __future__ import annotations

import math
from typing import Any

from .dates import cast_error
from .helpers2 import _int64
from .values import DoubleDecimal, Function, LazyBinary, MError, MType, force, kind_of
from .values import Refusal  # noqa: E402  (#399: refusals aren't M errors)

_NOT_BINARY = "We couldn't convert to Binary."            # Strings.Binary_NotConvertibleToBinary
_BYTE_RANGE = "The number is out of range of a byte value."  # Strings.NumberOutOfRangeByte


# --- Number.IsNaN (TB1) -----------------------------------------------------------------------------------------

def _is_nan(number: Any) -> bool:
    number = force(number)
    if kind_of(number) != "number":
        raise cast_error(number, "Number")                 # `number as number`: null is refused too
    return isinstance(number, float) and math.isnan(number)


# --- Number.ToText (TB2-TB8) ------------------------------------------------------------------------------------

def _number_to_text(evaluator: Any) -> Function:
    def call(number: Any, fmt: Any = None, culture: Any = None) -> Any:
        from .library import _culture, resolve_culture, to_text
        from .shorthand import _DEFAULT_INFINITY, _INFINITY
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
        text = "R" if fmt is None else fmt                 # TB4
        if text[:1] in ("x", "X", "d", "D") or text not in ("R", "r"):
            raise Refusal("Expression.Error", f"Number.ToText with the format '{text}' isn't supported yet: only "
                                             "the default (\"R\") is ported.", fmt)
        # TB5-TB7: an Int32 or Decimal kind takes "R" as "G" (its digits, its decimal); a Double kind writes "R",
        # a whole value past 999999999999999 as its decimal's "G": what Text.From writes for the finite ones
        if isinstance(number, float) and not isinstance(number, DoubleDecimal) and not math.isfinite(number):
            if math.isnan(number):
                return "NaN"                               # TB8: NumberFormatInfo.NaNSymbol
            pos, neg = _INFINITY.get(name, _DEFAULT_INFINITY)
            return pos if number > 0 else neg
        return to_text(number, name)
    return Function("Number.ToText", call, 1, 3)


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
