"""Culture-sensitive text matching as .NET Framework does it on Windows (pivot-studio #105, audit K32):
``CompareInfo.IndexOf`` and ``CompareInfo.Compare(a, b) == 0`` (``StringComparer.Create(culture, ignoreCase)``) for
the invariant culture, en-US and en-AU, with ``CompareOptions.None`` or ``IgnoreCase``.

Mechanism. .NET Framework hands both to Windows' NLS (``CompareStringEx`` / ``FindNLSStringEx``), whose answers are
those of a Windows sort key ([MS-UCODEREF] 3.1.5.2.4 GetWindowsSortKey) built from Windows' sorting weight table. The
weights are Microsoft's published Windows Server 2008 table, already in the fork for DAX (``pbix_mcp.dax.collation``
loads it; DAX's own matching rules differ and are not used here). A key has these levels, compared in full for
equality:

- primary: per UTF-16 unit its script member and alphabetic weight; an expansion (ß, æ, œ, ﬁ, ĳ, þ, Ǆ) weighs as its
  two characters; units the table gives no weight (U+00AD, U+200C, U+200D, NUL) weigh nothing;
- diacritic: one weight per primary; a nonspacing mark adds its weight to the one before it, or starts one of its own
  when there is none (so "é" = "e" + U+0301, and marks add up in any order);
- case: one weight per primary, the table's case weight; ``IgnoreCase`` clears its two case bits (bits 3 and 4) and
  keeps the width and kana bits, so "Ａ" <> "A" and "ア" <> "あ" under either option;
- special: punctuation (script member 6: hyphens, the apostrophe, controls) weighs only here, as (number of primary
  weights before it, weight, case weight): "co-op" <> "coop", "-" <> U+FF0D.

(The key drops trailing minimum diacritic and case weights; for equality that changes nothing, as the levels line
up with the primaries but for one mark group at the start.) Equal keys are equal texts (``equals``,
``hash_key``).

``IndexOf`` finds the first unit ``i`` from which some ``source[i:j]`` has the value's key, where ``source[i]`` weighs
something (a match is reported where its first weighed unit is) and ``source[j]`` is not a nonspacing mark (a match
may not split a letter from its marks; a unit that weighs nothing between them ends the letter: "a" is found in
"a" + U+200D + U+0301). A value that weighs nothing is found at 0. NUL weighs nothing in a key but is
a unit of its own to ``IndexOf`` (it matches only itself).

The cultures named weigh as the invariant culture: the table has no exceptions for them, and .NET's answers agree.
Every rule here is checked against .NET Framework 4.8 on Windows 10.0.26300 (2026-12-01) by the differential in
docs/reverse-engineering/experiments/2026-12-01-culture-indexof-differential: 30,484 cases, 64 exceptions left, each
put down by its compare.py to one of
- a unit the 2008 table leaves unweighted that Windows 10 weighs: characters newer than the table (U+0373, U+0376,
  U+03CF, U+0515-U+0527, ...) or unassigned (U+3040), and U+206A;
- a unit Windows 10 weighs anew: Ɔ = ɔ, ƕ = Ƕ, ϲ = Ϲ, ΐ = Ϊ́ under IgnoreCase, U+1160 = U+1161, U+309C not a mark;
- NUL right after a match of a value that ends in a unit weighing nothing ("a" + U+0000 + "b" doesn't find
  "a" + U+00AD): not understood, left as it is.
"""
from __future__ import annotations

from functools import lru_cache

from pbix_mcp.dax import collation as _coll

_CULTURES = {"", "en-us", "en-au"}

# [MS-UCODEREF] 3.1.5.2.4 script members
_UNSORTABLE = 0
_NONSPACE_MARK = 1
_EXPANSION = 2
_EASTASIA_SPECIAL = 3
_JAMO_SPECIAL = 4
_EXTENSION_A = 5
_PUNCTUATION = 6
_KANA = 34
_MIN_DW = 2
_MIN_CW = 2         # the minimum weights, given to what the levels don't weigh
_CW_CASE_BITS = 0x18        # upper / lower case: what IgnoreCase drops
_MAX_REPEAT_AW = 1          # repeat (AW 0) and cho-on (AW 1) marks among the East Asian specials

_NUL = "\x00"

# K32: where Windows 10's weights differ from the 2008 table, as .NET Framework's sort keys show them
# (CompareInfo.GetSortKey on Windows 10.0.26300, 2026-12-01; the differential named above): the unit weighs as
# the characters listed, or nothing for an empty tuple. U+FEFF weighs nothing (the table: a symbol); U+1E9E, unassigned in
# the table, weighs as "SS" (its key is "SS"'s, upper case weights and all); the canonical singletons U+212A KELVIN
# SIGN and U+212B ANGSTROM SIGN weigh as what they decompose to, "K" and U+00C5 (equal keys).
_WEIGHS_AS = {0xFEFF: (), 0x1E9E: (0x53, 0x53), 0x212A: (0x4B,), 0x212B: (0xC5,)}


def _units(s: str) -> str:
    """``s`` as UTF-16 units, one per character: a non-BMP character becomes its two surrogates."""
    if all(ord(c) < 0x10000 for c in s):
        return s
    b = s.encode("utf-16-le", "surrogatepass")
    return "".join(chr(int.from_bytes(b[i:i + 2], "little")) for i in range(0, len(b), 2))


def _check_culture(culture: str) -> None:
    if not isinstance(culture, str) or culture.lower() not in _CULTURES:
        raise ValueError(f"culture_match: the culture {culture!r} isn't supported")


@lru_cache(maxsize=4096)
def _records(cp: int, depth: int = 0) -> tuple:
    """The table records (SM, AW, DW, CW) a UTF-16 unit weighs as: its own, or its expansion's two characters'."""
    _coll._load()
    if cp in _WEIGHS_AS:
        return tuple(r for c in _WEIGHS_AS[cp] for r in _records(c, depth + 1))
    sm, aw, dw, cw = _coll._raw(cp)
    if sm == _EXPANSION and depth < 2 and cp in _coll._EXPANSIONS:
        a, b = _coll._EXPANSIONS[cp]
        return _records(a, depth + 1) + _records(b, depth + 1)
    if sm in (_UNSORTABLE, _EXPANSION):
        return ()
    return ((sm, aw, dw, cw),)


def _weighs(ch: str) -> bool:
    return bool(_records(ord(ch)))


def _is_mark(ch: str) -> bool:
    recs = _records(ord(ch))
    return bool(recs) and all(r[0] == _NONSPACE_MARK for r in recs)


def _key(s: str, ignore_case: bool) -> tuple:
    """The Windows sort key's levels for ``s`` (UTF-16 units, one per character): (primary, diacritic, case,
    special), each a tuple."""
    prim: list = []
    dia: list = []
    case: list = []
    spec: list = []
    case_mask = 0xFF & ~_CW_CASE_BITS if ignore_case else 0xFF
    for ch in s:
        for sm, aw, dw, cw in _records(ord(ch)):
            if sm == _NONSPACE_MARK:
                if dia:
                    dia[-1] = (dia[-1] + dw) & 0xFF
                else:
                    dia.append(dw)      # a mark with nothing before it keeps a diacritic weight of its own
                continue
            if sm == _PUNCTUATION:
                spec.append((len(prim), aw, cw & case_mask))    # K32: width counts ("-" <> U+FF0D)
                continue
            if sm == _EASTASIA_SPECIAL and aw <= _MAX_REPEAT_AW:
                # K32: repeat and cho-on marks with nothing before them are all alike ("ー" = "々" = "ゞ", "ー"
                # finds "ゝ"); after a letter each keeps its own weights ("カー" <> "カゝ" <> "カヽ", "カ々" <> "カゝ",
                # "カー" <> "カア": the letter before them is in the key already)
                if prim:
                    p = ("repeat", aw)
                else:
                    p = ("repeat",)
                    dw, cw = _MIN_DW, _MIN_CW
            elif sm == _EASTASIA_SPECIAL:
                p = (_KANA, aw)
            elif sm == _JAMO_SPECIAL:
                p = (aw, dw)
                dw = _MIN_DW
            elif sm == _EXTENSION_A:
                p = (0xFE, 0xFF, aw, dw)
                dw = _MIN_DW
            else:
                p = (sm, aw)
            prim.append(p)
            dia.append(dw)
            case.append(cw & case_mask)
    return (tuple(prim), tuple(dia), tuple(case), tuple(spec))


def hash_key(s: str, culture: str, ignore_case: bool) -> tuple:
    """A hashable whose equality is ``equals``': the text's sort key under ``culture`` and the option."""
    _check_culture(culture)
    return _key(_units(s), bool(ignore_case))


def equals(a: str, b: str, culture: str, ignore_case: bool) -> bool:
    """``CompareInfo.Compare(a, b, ignore_case ? IgnoreCase : None) == 0`` for ``culture``."""
    _check_culture(culture)
    return a == b or _key(_units(a), bool(ignore_case)) == _key(_units(b), bool(ignore_case))


def index_of(source: str, value: str, culture: str, ignore_case: bool) -> int:
    """``CompareInfo.IndexOf(source, value, ignore_case ? IgnoreCase : None)`` for ``culture``: the UTF-16 index of
    the first match, or -1. Both texts are UTF-16 units, one per character; a non-BMP character passed whole
    counts as its two surrogates."""
    _check_culture(culture)
    ic = bool(ignore_case)
    source, value = _units(source), _units(value)
    if value == "":
        return 0
    if source == "":
        return -1           # K32: an empty source finds nothing but the empty value, ignorable values too
    target = _key(value, ic)
    if target == ((), (), (), ()) and _NUL not in value:
        return 0            # K32: a value that weighs nothing is found at the start
    n_prim, n_spec = len(target[0]), len(target[3])
    n = len(source)
    for i in range(n):
        if not _weighs(source[i]) and source[i] != _NUL:
            continue        # K32: a match is reported at its first weighed unit
        for j in range(i + 1, n + 1):
            piece = source[i:j]
            k = _key(piece, ic)
            if len(k[0]) > n_prim or len(k[3]) > n_spec:
                break
            if j < n and _is_mark(source[j]):
                continue    # K32: a match may not end between a letter and its marks
            if k == target and _nul_aligned(piece, value, ic):
                return i
    return -1


def _nul_aligned(piece: str, value: str, ic: bool) -> bool:
    """NUL is a unit of its own to IndexOf: the pieces between NULs must match in turn."""
    if _NUL not in piece and _NUL not in value:
        return True
    a, b = piece.split(_NUL), value.split(_NUL)
    return len(a) == len(b) and all(_key(x, ic) == _key(y, ic) for x, y in zip(a, b))
