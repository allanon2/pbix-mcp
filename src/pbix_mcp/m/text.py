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

from dataclasses import replace

from typing import Any, Optional

from . import cultures
from ._casing_data import UPPER
from .dates import _int32, cast_error
from .values import ANY, CellError, Function, MError, MType, Record, Table, Thunk, force, kind_of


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


def join_text(*parts: str) -> str:
    """Texts put end to end as Power Query does it, in UTF-16 units: a high surrogate ending one and a low one starting
    the next become one character (StringBuilder.Append, String + String)."""
    return join_units("".join(parts))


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


def count_runes(evaluator: Any) -> bool:
    """Whether the document asked for rune mode (``[CountSupplementaryCodePoints = true]`` on its section, K2)."""
    return bool(getattr(evaluator, "count_runes", False))


def check_runes(text: str, upto: int, argument: str = "text") -> None:
    """Rune mode walks the first ``upto`` runes and fails at an invalid code point (a lone surrogate) among them
    (K17): the rune at ``upto`` itself is reached but not checked."""
    for c in text[:upto]:
        if "\ud800" <= c <= "\udfff":
            raise MError("Expression.Error", f"The processed text in argument '{argument}' contains an invalid unicode "
                                             "code point.", text)


def one_rune(v: Any) -> str:
    """A text of exactly one Unicode scalar value (rune mode's AsRune; an emoji is one; a lone surrogate is refused:
    whether Power Query takes one here is unsettled)."""
    s = _text(v)
    if len(s) != 1 or "\ud800" <= s <= "\udfff":
        raise MError("Expression.Error", "The value isn't a single-character string.", Record({"Value": Thunk.of(v)}))
    return s


# --- Text.Combine (K6-K11; K12's rewrite never runs in a local evaluation, audit K12) -------------------------------------------------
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
    return join_units((separator or "").join(parts))     # a StringBuilder's UTF-16 units (L 6044-6061)


# --- Text.Start (K13-K16) ---------------------------------------------------------------------------------------
def _start(text: Any, count: Any, runes: bool = False) -> Optional[str]:
    text = _nullable_text(text)
    if isinstance(count, bool) or not isinstance(count, (int, float)):
        raise cast_error(count, "Number")
    if text is None:
        return None                 # before the count's range is checked (K14)
    n = _int32(count)
    if n < 0:
        raise MError("Expression.Error", "The 'count' argument is out of range.", count)
    if runes:                       # K17: count runes; an invalid one among them fails
        check_runes(text, n)
        return text if n >= len(text) else text[:n]
    u = units(text)
    if n >= len(u):
        return text
    return join_units(u[:n])        # may split a surrogate pair (K16)


# --- Text.Trim (K18-K22) ----------------------------------------------------------------------------------------
# K19: the 25 characters trimmed by default (U+200B, U+FEFF, U+180E and U+001C-U+001F are not among them).
WHITESPACE = ("\u0020\u00a0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a"
              "\u202f\u205f\u3000\u2028\u2029\t\n\u000b\u000c\r\u0085")


def _trim(text: Any, trim: Any = None, runes: bool = False) -> Optional[str]:
    text = _nullable_text(text)
    if text is None:
        return None                 # before trim is looked at (K18)
    one = one_rune if runes else _one_unit             # K23: runes are trimmed whole in rune mode
    if trim is None:
        chars = WHITESPACE
    elif isinstance(trim, str):
        chars = one(trim)     # one character, never a set given as one string (K20)
    elif kind_of(trim) == "list":
        chars = "".join(one(force(item)) for item in trim) or WHITESPACE   # an empty list: whitespace (K21)
    else:
        raise MError("Expression.Error", "The argument value isn't valid.", trim)      # K22
    if runes:
        return text.strip(chars)
    return join_units(units(text).strip(chars))


# --- Comparer.Ordinal, Comparer.OrdinalIgnoreCase, Comparer.FromCulture ----------------------------------------
def _upper_units(u: str) -> str:
    """UTF-16 units upper-cased as .NET Framework's ordinal ignore-case comparison does it on Windows: one unit to
    one unit, by Windows' own table (``_casing_data``, measured from .NET Framework), never Unicode's as Python ships
    it: ß, µ, ı, ſ, ς and the titlecase digraphs (ǅ) stay themselves; Georgian and Cherokee lower case too (K31)."""
    return u.upper() if u.isascii() else u.translate(UPPER)


_CULTURE_TEXT = ("Comparer.FromCulture's culture-sensitive comparison isn't supported yet: it needs Windows' "
                 "collation tables.")


def _culture_text(fn: Any, *args: Any) -> Any:
    """A culture-sensitive text operation by Windows' NLS weights (K32, culture_match); only the invariant culture,
    en-US and en-AU are checked against .NET Framework, so other cultures are refused rather than guessed."""
    from . import culture_match
    try:
        return fn(*args)
    except ValueError:
        raise MError("Expression.Error", _CULTURE_TEXT) from None


def _mismatch(x: Any, y: Any) -> MError:
    from .table_ops import _kind_name
    return MError("Expression.Error", f"We cannot apply operator < to types {_kind_name(kind_of(x))} and "
                                      f"{_kind_name(kind_of(y))}.", Record.of({"Operator": "<", "Left": x, "Right": y}))


def value_compare(x: Any, y: Any, strict: bool, ignore_case: bool, culture: Optional[str]) -> int:
    """-1, 0 or 1 by the strict (Comparer.Ordinal*) or lax (Comparer.FromCulture) comparer (V1-V4): a structured
    value on the left always fails; two kinds fail under the strict one (null and a number too) and order by kind
    under the lax one; text by UTF-16 units, upper-cased per unit when ignoring case; binary byte by byte."""
    from .table_ops import _KIND_RANK, _STRUCTURED, lax_compare
    kx, ky = kind_of(x), kind_of(y)
    if kx in _STRUCTURED or (strict and kx != ky):
        raise _mismatch(x, y)
    if kx != ky:
        return -1 if _KIND_RANK[kx] < _KIND_RANK[ky] else 1
    if kx == "text":
        a, b = units(x), units(y)
        if culture is not None:                      # CompareInfo.Compare's order (K32)
            from .culture_match import compare
            return _culture_text(compare, a, b, culture, ignore_case)
        if ignore_case:
            a, b = _upper_units(a), _upper_units(b)
        return (a > b) - (a < b)
    if kx == "binary":
        return (x > y) - (x < y)
    return lax_compare(x, y)


def value_equals(x: Any, y: Any, ignore_case: bool, culture: Optional[str]) -> bool:
    """The comparer's equality side (V5, V7): two kinds are never equal; text by the comparer's text rule; lists
    item by item, records field by field (by name), tables row by row as records, all under the same comparer (the
    comparer is passed down, audit V7)."""
    from .evaluate import _equal
    kx, ky = kind_of(x), kind_of(y)
    if kx != ky:
        return False
    if kx == "text":
        a, b = units(x), units(y)
        if culture is not None:                      # linguistic equality (K32)
            from .culture_match import equals
            return _culture_text(equals, a, b, culture, ignore_case)
        return (_upper_units(a) == _upper_units(b)) if ignore_case else a == b
    if kx == "list":
        return len(x) == len(y) and all(value_equals(force(i), force(j), ignore_case, culture) for i, j in zip(x, y))
    if kx == "record":
        return set(x.fields) == set(y.fields) and all(value_equals(force(x[k]), force(y[k]), ignore_case, culture)
                                                      for k in x.fields)
    if kx == "table":                                # row by row, each row a record (an empty table equals any)
        from .tables import row_record
        xs, ys = x.rows, y.rows
        return len(xs) == len(ys) and all(value_equals(row_record(x, a), row_record(y, b), ignore_case, culture)
                                          for a, b in zip(xs, ys))
    return _equal(x, y)


def value_bucket(v: Any, ignore_case: bool, culture: Optional[str]) -> Any:
    """A hashable agreeing with ``value_equals`` under the comparer (V6): equal values share it; values sharing it
    are then compared by ``value_equals`` itself. Text by its upper-cased units when ignoring case; structured
    values only by their kind."""
    from .table_ops import _bucket
    k = kind_of(v)
    if k == "text":
        u = units(v)
        if culture is not None:                      # equal sort keys (K32, V6)
            from .culture_match import hash_key
            return ("text", _culture_text(hash_key, u, culture, ignore_case))
        return ("text", _upper_units(u) if ignore_case else u)
    return _bucket(v)


class Comparer(Function):
    """A library comparer (V7): its culture (None for the ordinal two), whether it ignores case, strict or lax.
    It reports its culture and case to Text.Contains (K29) and has an equality side (``equals``)."""
    culture: Optional[str] = None
    ignore_case: bool = False
    strict: bool = True

    def equals(self, x: Any, y: Any) -> bool:
        return value_equals(x, y, self.ignore_case, self.culture)

    def bucket(self, v: Any) -> Any:
        return value_bucket(v, self.ignore_case, self.culture)


def _comparer(name: str, culture: Optional[str], ignore_case: bool, strict: bool) -> Comparer:
    c = Comparer(name, lambda x, y: value_compare(x, y, strict, ignore_case, culture), 2, 2)
    c.culture, c.ignore_case, c.strict = culture, ignore_case, strict
    return c


ORDINAL = _comparer("Comparer.Ordinal", None, False, True)
ORDINAL_IGNORE_CASE = _comparer("Comparer.OrdinalIgnoreCase", None, True, True)



def _from_culture(culture: Any, ignore_case: Any = None) -> Comparer:
    culture = _text(culture)
    if ignore_case is not None and not isinstance(ignore_case, bool):
        raise cast_error(ignore_case, "Logical")
    if not cultures.known(culture):       # C5: the CultureInfo is made when the comparer is built
        raise cultures.unsupported(culture)
    return _comparer("Comparer.FromCulture", culture, bool(ignore_case), False)


def _comparer_equals(comparer: Any, x: Any, y: Any) -> bool:
    """Comparer.Equals: a library comparer's equality side, else the function's answer is 0."""
    if kind_of(comparer) != "function":
        raise cast_error(comparer, "Function")
    if isinstance(comparer, Comparer):
        return comparer.equals(x, y)
    r = comparer.invoke([x, y])
    return kind_of(r) == "number" and r == 0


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
    a, b = units(text), units(substring)                   # always UTF-16 units, lone surrogates as is (K33)
    if comparer.culture is not None:                       # K30/K32: the culture's linguistic IndexOf
        from .culture_match import index_of
        return _culture_text(index_of, a, b, comparer.culture, comparer.ignore_case) >= 0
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


TEXT_REPLACE = Function("Text.Replace", _replace, 3, 3, returns=MType("text", True))


# --- Replacer.ReplaceValue, Table.ReplaceValue (K40-K47) --------------------------------------------------------
def _replace_value(value: Any, old: Any, new: Any) -> Any:
    from .evaluate import _equal
    return new if _equal(value, old) else value              # K41: M's own =, no error across kinds


REPLACE_VALUE = Function("Replacer.ReplaceValue", _replace_value, 3, 3)


def _nullable(t: MType) -> bool:
    return t.nullable or t.kind in ("any", "null")


def _strip(t: MType) -> MType:
    return replace(t, kind={"any": "anynonnull", "null": "none"}.get(t.kind, t.kind), nullable=False)


def _make_nullable(t: MType) -> MType:
    if t.kind == "none":
        return MType("null", True)
    if t.kind in ("any", "anynonnull"):
        return ANY
    return t if t.kind == "null" else t.with_nullable()


def type_union(t1: MType, t2: MType) -> MType:
    """Type.Union of two types (K44): equal types are kept; nullability is set aside and put back (the side that
    already had it is kept); one kind keeps the second type (a number or a text drops its facets); null with
    another kind makes that kind nullable; two kinds give any."""
    if t1 == t2:
        return t2
    if _nullable(t1) or _nullable(t2):
        s1, s2 = _strip(t1), _strip(t2)
        r = type_union(s1, s2)
        if r == s2 and _nullable(t2):
            return t2
        if r == s1 and _nullable(t1):
            return t1
        return _make_nullable(r)
    k1, k2 = ("any" if t.kind == "anynonnull" else t.kind for t in (t1, t2))
    if k1 == "none":
        return t2
    if k1 == k2 and k1 in ("list", "record", "table", "function"):
        raise MError("Expression.Error", f"The union of two {k1} types isn't supported yet.")
    if k1 == k2:
        return MType(k1) if k1 in ("number", "text") else t2
    if k1 == "null":
        return t2 if k2 in ("null", "any") else _make_nullable(t2)
    if k2 == "none":
        return t1
    if k2 == "null":
        return _make_nullable(t1)
    return t2 if k2 == "any" else t1 if k1 == "any" else ANY


def _value_type(v: Any) -> MType:
    k = kind_of(v)
    return MType("null", True) if k == "null" else MType(k)


def _return_type(f: Function) -> MType:
    """A function's declared return type: an M function without one is any; a library function must declare it."""
    if f.returns is not None:
        return f.returns
    if f.node is not None:
        return ANY
    raise MError("Expression.Error", f"Table.ReplaceValue with {f.name} as the replacer isn't supported yet "
                                     "(its return type isn't known).")


def _table_replace_value(table: Any, old: Any, new: Any, replacer: Any, columns: Any) -> Table:
    from .evaluate import _equal
    from .tables import row_record
    if not isinstance(table, Table):                         # K40: the M function's typed parameters
        raise cast_error(table, "Table")
    if kind_of(replacer) != "function":
        raise cast_error(replacer, "Function")
    if kind_of(columns) != "list":
        raise cast_error(columns, "List")
    slow = isinstance(old, Function) or isinstance(new, Function)

    def missing(n: str) -> None:
        if n not in table.columns:
            raise MError("Expression.Error", f"The column '{n}' of the table wasn't found.", n)

    def twice(names: list[str]) -> None:
        seen: set[str] = set()
        for n in names:
            if n in seen:
                raise MError("Expression.Error", f"The field '{n}' already exists in the record.",
                             Record.of({"Name": n, "Value": None}))
            seen.add(n)

    if slow:
        # K45: Table.SelectColumns(…, MissingField.Error) reads each name in turn, converting then looking it up
        # (TableValue.cs 1345-1375); only then does a name given twice fail (KeysBuilder.Add, TableValue.cs 665-673)
        names = []
        for c in columns:
            names.append(_text(force(c)))
            missing(names[-1])
        twice(names)
    else:
        names = [_text(force(c)) for c in columns]          # Table.TransformColumns: every operation read first,
        twice(names)                                         # K43 (M29): a column named twice, even a missing one
        for n in names:                                      # K43 (M32): the first missing one, at the call
            missing(n)
    idx = [table.columns.index(n) for n in names]
    is_value = _equal(replacer, REPLACE_VALUE)
    types = list(table.types)
    if slow:                                                 # K45: per row, a failing replacement keeps the value
        new_type = (_return_type(replacer) if not is_value else
                    _return_type(new) if isinstance(new, Function) else _value_type(new))
        for i in idx:
            types[i] = type_union(types[i], new_type)
    else:
        for i in idx:                                        # K44 / K42
            types[i] = type_union(_value_type(new), types[i]) if is_value else _return_type(replacer)
    rows = []
    for r in table.rows:
        out = list(r)
        row = row_record(table, r) if slow else None
        for i in idx:
            cell = r[i]
            if isinstance(cell, CellError):                  # K46: the cell is read first; an error stays
                continue
            try:
                if slow:
                    o = old.invoke([row]) if isinstance(old, Function) else old
                    n = new.invoke([row]) if isinstance(new, Function) else new
                    out[i] = replacer.invoke([cell, o, n])
                else:
                    out[i] = replacer.invoke([cell, old, new])
            except MError as e:
                if not slow:                                 # K47: an error in that cell only
                    out[i] = CellError(e)
        rows.append(out)
    return Table(list(table.columns), rows, types)

TEXT: dict[str, Any] = {
    "Text.Combine": Function("Text.Combine", _combine, 1, 2),
    # host-bound: legacy UTF-16 or rune mode, as the document says (K1, K2)
    "Text.Start": lambda ev: Function("Text.Start", lambda t, c: _start(t, c, count_runes(ev)), 2, 2),
    "Text.Trim": lambda ev: Function("Text.Trim", lambda t, x=None: _trim(t, x, count_runes(ev)), 1, 2),
    "Text.Contains": Function("Text.Contains", _contains, 2, 3),
    "Text.Replace": TEXT_REPLACE,
    "Replacer.ReplaceText": TEXT_REPLACE,                  # the same function value (K35)
    "Comparer.Ordinal": ORDINAL,
    "Comparer.OrdinalIgnoreCase": ORDINAL_IGNORE_CASE,
    "Comparer.FromCulture": Function("Comparer.FromCulture", _from_culture, 1, 2),
    "Comparer.Equals": Function("Comparer.Equals", _comparer_equals, 3, 3),
    "Replacer.ReplaceValue": REPLACE_VALUE,
    "Table.ReplaceValue": Function("Table.ReplaceValue", _table_replace_value, 5, 5),
}
