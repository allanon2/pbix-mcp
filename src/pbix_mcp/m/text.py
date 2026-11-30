"""Tier 1 of the library, continued: ``Text.Combine``, ``Text.Start``, ``Text.Trim``, ``Text.Contains``,
``Text.Replace`` (and ``Replacer.ReplaceText``, the same function value) and the ``Comparer.*`` values
``Text.Contains`` accepts, as Power Query evaluates them (pivot-studio #105, audit K).

Text is counted and indexed in UTF-16 code units, Power Query's default text mode (K2): an emoji is two units, and
``Text.Start`` can cut one in half, leaving a lone surrogate. Python holds text as code points, so a function that
counts or searches works on ``units(text)`` (one character per UTF-16 unit) and joins the result back with
``join_units``, which pairs surrogates again where they meet.

A typed parameter is converted before the body runs (K4): a null in a non-nullable parameter is an error even when
the text is null. ``Text.Contains`` alone converts nothing until it needs to (K24-K28).
"""
from __future__ import annotations

from typing import Any, Optional

from .dates import _int32, cast_error
from .values import Function, MError, Record, Thunk, force, kind_of


def units(text: str) -> str:
    """``text`` with each character outside the BMP split into its two surrogates: one character per UTF-16 unit."""
    if text.isascii():
        return text
    out = []
    for c in text:
        n = ord(c)
        if n > 0xFFFF:
            n -= 0x10000
            out.append(chr(0xD800 + (n >> 10)))
            out.append(chr(0xDC00 + (n & 0x3FF)))
        else:
            out.append(c)
    return "".join(out)


def join_units(u: str) -> str:
    """UTF-16 units back to text: a high surrogate followed by a low one is one character again; a lone one stays."""
    if u.isascii():
        return u
    return u.encode("utf-16-le", "surrogatepass").decode("utf-16-le", "surrogatepass")


def _text(v: Any) -> str:
    """A text parameter, not nullable (K5)."""
    if not isinstance(v, str):
        raise cast_error(v, "Text")
    return v


def _nullable_text(v: Any) -> Optional[str]:
    if v is not None and not isinstance(v, str):
        raise cast_error(v, "Text")
    return v


def _one_unit(v: Any) -> str:
    """A text of exactly one UTF-16 unit (K20; an emoji is two)."""
    s = units(_text(v))
    if len(s) != 1:
        raise MError("Expression.Error", "The value isn't a single-character string.", Record({"Value": Thunk.of(v)}))
    return s


# --- Text.Combine (K6-K11; K12's folding rewrite is not ported) -------------------------------------------------
def _combine(texts: Any, separator: Any = None) -> str:
    if kind_of(texts) != "list":
        raise cast_error(texts, "List")
    separator = _nullable_text(separator)
    parts: list[str] = []
    for item in texts:
        item = force(item)          # an error item raises its own error, where it is read
        if item is None:
            continue                # a null item adds neither text nor separator (K7)
        parts.append(_text(item))   # no implicit Text.From (K10)
    return (separator or "").join(parts)


# --- Text.Start (K13-K16) ---------------------------------------------------------------------------------------
def _start(text: Any, count: Any) -> Optional[str]:
    text = _nullable_text(text)
    if isinstance(count, bool) or not isinstance(count, (int, float)):
        raise cast_error(count, "Number")
    if text is None:
        return None                 # before the count's range is checked (K14)
    n = _int32(count)
    if n < 0:
        raise MError("Expression.Error", "The 'count' argument is out of range.", count)
    u = units(text)
    if n >= len(u):
        return text
    return join_units(u[:n])        # may split a surrogate pair (K16)


# --- Text.Trim (K18-K22) ----------------------------------------------------------------------------------------
# K19: the 25 characters trimmed by default (U+200B, U+FEFF, U+180E and U+001C-U+001F are not among them).
WHITESPACE = ("\u0020\u00a0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a"
              "\u202f\u205f\u3000\u2028\u2029\t\n\u000b\u000c\r\u0085")


def _trim(text: Any, trim: Any = None) -> Optional[str]:
    text = _nullable_text(text)
    if text is None:
        return None                 # before trim is looked at (K18)
    if trim is None:
        chars = WHITESPACE
    elif isinstance(trim, str):
        chars = _one_unit(trim)     # one character, never a set given as one string (K20)
    elif kind_of(trim) == "list":
        chars = "".join(_one_unit(force(item)) for item in trim) or WHITESPACE   # an empty list: whitespace (K21)
    else:
        raise MError("Expression.Error", "The argument value isn't valid.", trim)      # K22
    return join_units(units(text).strip(chars))


# --- Comparer.Ordinal, Comparer.OrdinalIgnoreCase, Comparer.FromCulture ----------------------------------------
def _upper_unit(c: str) -> str:
    """One UTF-16 unit upper-cased by a simple (one-to-one) mapping: never a multi-character fold, so ß stays ß
    (K31). Python's full mapping gives several characters for some; then its titlecase is tried, else the unit
    itself. Which singles Windows maps is its NLS table's: unsettled."""
    u = c.upper()
    if len(u) == 1:
        return u
    t = c.title()
    return t if len(t) == 1 else c


def _upper_units(u: str) -> str:
    return u.upper() if u.isascii() else "".join(_upper_unit(c) for c in u)


class Comparer(Function):
    """A library comparer: it knows its culture (None for the ordinal two) and whether it ignores case (K29)."""
    culture: Optional[str] = None
    ignore_case: bool = False


def _ordinal_compare(ignore_case: bool) -> Any:
    def compare(x: Any, y: Any) -> int:
        # What Text.Contains and the ordinal sort of texts need; other kinds are refused, never guessed.
        if isinstance(x, str) and isinstance(y, str):
            a, b = units(x), units(y)
            if ignore_case:
                a, b = _upper_units(a), _upper_units(b)
            return (a > b) - (a < b)
        raise MError("Expression.Error", f"A comparer over {kind_of(x)} and {kind_of(y)} values isn't supported yet.")
    return compare


def _comparer(name: str, culture: Optional[str], ignore_case: bool, call: Any) -> Comparer:
    c = Comparer(name, call, 2, 2)
    c.culture, c.ignore_case = culture, ignore_case
    return c


ORDINAL = _comparer("Comparer.Ordinal", None, False, _ordinal_compare(False))
ORDINAL_IGNORE_CASE = _comparer("Comparer.OrdinalIgnoreCase", None, True, _ordinal_compare(True))


def _culture_unsupported(*_: Any) -> Any:
    raise MError("Expression.Error", "Comparer.FromCulture's culture-sensitive comparison isn't supported yet: it "
                                     "needs Windows' collation tables.")


def _from_culture(culture: Any, ignore_case: Any = None) -> Comparer:
    culture = _text(culture)
    if ignore_case is not None and not isinstance(ignore_case, bool):
        raise cast_error(ignore_case, "Logical")
    return _comparer("Comparer.FromCulture", culture, bool(ignore_case), _culture_unsupported)


# --- Text.Contains (K24-K34) ------------------------------------------------------------------------------------
def _contains(text: Any, substring: Any, comparer: Any = None) -> Optional[bool]:
    if text is None:
        return None                 # before anything else, no conversion (K25)
    if comparer is None:            # ordinal, case-sensitive (K26)
        text = _text(text)          # text first, then the substring
        return units(_text(substring)) in units(text)
    text, substring = _text(text), _text(substring)        # the inner Text.PositionOf converts (K28)
    if kind_of(comparer) != "function":
        raise cast_error(comparer, "Function")
    if not isinstance(comparer, Comparer):                 # K29
        raise MError("Expression.Error", "The specified comparer does not support culture sensitive comparisons.",
                     comparer)
    if comparer.culture is not None:                       # K32: linguistic matching, not ported
        raise MError("Expression.Error", "Text.Contains with Comparer.FromCulture isn't supported yet: "
                                         "culture-sensitive matching needs Windows' collation tables.", comparer)
    a, b = units(text), units(substring)                   # always UTF-16 units, lone surrogates as is (K33)
    if comparer.ignore_case:                               # per-unit simple upper-casing (K31)
        a, b = _upper_units(a), _upper_units(b)
    return b in a


# --- Text.Replace = Replacer.ReplaceText (K35-K38) --------------------------------------------------------------
def _replace(text: Any, old: Any, new: Any) -> Optional[str]:
    text, old, new = _nullable_text(text), _text(old), _text(new)     # converted first (K36)
    if text is None:
        return None
    if old == "":
        return text                 # unchanged, never an insertion between characters (K37)
    return join_units(units(text).replace(units(old), units(new)))   # ordinal, left to right, no rescan (K38)


TEXT_REPLACE = Function("Text.Replace", _replace, 3, 3)

TEXT: dict[str, Any] = {
    "Text.Combine": Function("Text.Combine", _combine, 1, 2),
    "Text.Start": Function("Text.Start", _start, 2, 2),
    "Text.Trim": Function("Text.Trim", _trim, 1, 2),
    "Text.Contains": Function("Text.Contains", _contains, 2, 3),
    "Text.Replace": TEXT_REPLACE,
    "Replacer.ReplaceText": TEXT_REPLACE,                  # the same function value (K35)
    "Comparer.Ordinal": ORDINAL,
    "Comparer.OrdinalIgnoreCase": ORDINAL_IGNORE_CASE,
    "Comparer.FromCulture": Function("Comparer.FromCulture", _from_culture, 1, 2),
}
