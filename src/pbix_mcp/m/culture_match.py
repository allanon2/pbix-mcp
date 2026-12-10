"""Culture-sensitive text matching as .NET Framework does it on Windows (pivot-studio #105, audit K32):
``CompareInfo.IndexOf`` and ``CompareInfo.Compare(a, b) == 0`` (``StringComparer.Create(culture, ignoreCase)``) for
the invariant culture, en-US and en-AU, with ``CompareOptions.None`` or ``IgnoreCase``.

Mechanism. .NET Framework hands both to Windows' NLS (``CompareStringEx`` / ``FindNLSStringEx``), whose answers are
those of Windows' sort keys. Every unit's weights are Windows 10's own: .NET Framework's ``GetSortKey`` of each UTF-16
unit alone (``_sortkey_data``, measured on Windows 10.0.26300, 2026-12-01; en-US and en-AU are byte for byte the
invariant culture's). A key has five levels, compared in full for equality:

- primary: per unit its weights (two bytes each; an expansion such as ß, æ, ẞ has several); units whose key is empty
  (U+00AD, U+200C, U+200D, U+FEFF, NUL, unassigned ones) weigh nothing;
- diacritic: one weight per primary; a nonspacing mark adds its weight to the one before it, or starts one of its own
  when there is none (so "é" = "e" + U+0301, and marks add up in any order);
- case: one weight per primary; ``IgnoreCase`` uses Windows' IgnoreCase keys, which drop case only: "Ａ" <> "A",
  "ア" <> "あ" under either option;
- East Asian: kana and width weights of each kana;
- special: punctuation (hyphens, the apostrophe, controls) weighs only here, as (number of primary weights before
  it, weight, case weight): "co-op" <> "coop", "-" <> U+FF0D.

Repeat and cho-on marks (ー, 々, ゝ) have the key FF FF alone; with nothing before them they are all alike, after a
letter each keeps its table weights (``_records``).

``IndexOf`` finds the first unit ``i`` from which some ``source[i:j]`` has the value's key, where ``source[i]`` weighs
something (a match is reported where its first weighed unit is) and ``source[j]`` is not a nonspacing mark (a match
may not split a letter from its marks; a unit that weighs nothing between them ends the letter: "a" is found in
"a" + U+200D + U+0301). A value that weighs nothing is found at 0. NUL weighs nothing in a key but is a unit of its own
to ``IndexOf`` (it matches only itself).

Checked against .NET Framework 4.8 on Windows 10.0.26300 (2026-12-01) by the differential in
docs/reverse-engineering/experiments/2026-12-01-culture-indexof-differential: 30,484 cases, 28 exceptions, both
causes in FindNLSString's search, not in the weights (each unit's key is the same as a unit that behaves the other
way, so no per-unit weight can express them):
- U+206A and the unassigned U+3040 don't end a letter before a mark ("Ø" + U+3040 isn't found in "Ø" + U+3040 +
  U+032D), while U+200D and U+202B, with the very same key (01 01 01 01 00), do (4 cases);
- a value ending in a unit that weighs nothing isn't found where NUL follows the match ("a" + U+0000 + "b" doesn't
  find "a" + U+00AD, though it finds "a"); NUL's key is U+00AD's, and "a" + NUL has "a"'s key (24 cases).
"""
from __future__ import annotations

from functools import lru_cache
from typing import Optional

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

def _units(s: str) -> str:
    """``s`` as UTF-16 units, one per character: a non-BMP character becomes its two surrogates."""
    if all(ord(c) < 0x10000 for c in s):
        return s
    b = s.encode("utf-16-le", "surrogatepass")
    return "".join(chr(int.from_bytes(b[i:i + 2], "little")) for i in range(0, len(b), 2))


def _check_culture(culture: str) -> None:
    if not isinstance(culture, str) or culture.lower() not in _CULTURES:
        raise ValueError(f"culture_match: the culture {culture!r} isn't supported")


# K32: every unit's weights are Windows 10's own, read from .NET Framework's sort key of the unit alone
# (_sortkey_data, CompareInfo.GetSortKey on Windows 10.0.26300, 2026-12-01), never the 2008 table: a key is its primary
# weights (two bytes each), 01, the diacritic weights, 01, the case weights, 01, the East Asian (kana and width)
# weights, 01, the punctuation weights (position, weight, case), 00; trailing minimum weights are left out.


@lru_cache(maxsize=None)
def _tables() -> tuple:
    import base64
    import lzma

    from ._sortkey_data import IGNORE_CASE_DIFFERS, KEYS
    blob = lzma.decompress(base64.b85decode("".join(KEYS)))
    keys, i = [], 0
    while i < len(blob):
        n = blob[i]
        keys.append(blob[i + 1:i + 1 + n])
        i += 1 + n
    none = keys[:0x10000]
    ic = list(none)
    rest = iter(keys[0x10000:])
    for a, b in IGNORE_CASE_DIFFERS:
        for u in range(a, b + 1):
            ic[u] = next(rest)
    return none, ic


def _sections(k: bytes) -> Optional[tuple]:
    """A one-unit key's five levels, or None when a level holds a 01 byte (its levels can't be told apart)."""
    parts = k.split(b"\x01")
    return tuple(parts) if len(parts) == 5 else None


@lru_cache(maxsize=8192)
def _records(cp: int, ignore_case: bool = False) -> tuple:
    """The weights a UTF-16 unit has, as records (SM, AW, DW, CW, EX): one per primary weight; a nonspacing mark's
    one record has SM 1 (its diacritic weight only); punctuation's has SM 6 (its weight and case); a unit with no
    weight at all has none. EX is the unit's East Asian level (kana and width), on its first record."""
    key = _tables()[1 if ignore_case else 0][cp]
    sec = _sections(key)
    if sec is None:                     # an odd key: the unit weighs as its whole key, one primary
        return ((0xF0, key, _MIN_DW, _MIN_CW, b""),)
    p, d, c, e, x = sec
    if not p:
        if x:                           # punctuation: (position, weight, case) at the end of the key
            return ((_PUNCTUATION, x[2], _MIN_DW, x[3], b""),) if len(x) == 4 else ((0xF1, key, _MIN_DW, _MIN_CW, b""),)
        if d:
            return ((_NONSPACE_MARK, 0, d[0], _MIN_CW, b""),) if len(d) == 1 and not c and not e else \
                ((0xF2, key, _MIN_DW, _MIN_CW, b""),)
        return ()
    if p == b"\xff\xff":
        # repeat and cho-on marks: their key alone says only "FF FF"; what they weigh after a letter (AW 0 repeat, 1
        # cho-on, and the diacritic weight they add: "カ々" <> "カゝ" by 々's 06) is the table's ([MS-UCODEREF] SM 3)
        _coll._load()
        _sm, aw, dw, cw = _coll._raw(cp)
        return ((_EASTASIA_SPECIAL, aw, dw, cw, b""),)
    if len(p) % 2:
        return ((0xF3, key, _MIN_DW, _MIN_CW, b""),)
    if p[0] == 0xFD and len(p) == 4:   # an ideograph: one weight of four bytes (one diacritic, one case weight)
        return ((0xFD, p, d[0] if d else _MIN_DW, c[0] if c else _MIN_CW, e),)
    n = len(p) // 2
    return tuple((p[2 * j], p[2 * j + 1], d[j] if j < len(d) else _MIN_DW, c[j] if j < len(c) else _MIN_CW,
                  e if j == 0 else b"") for j in range(n))


def _weighs(ch: str) -> bool:
    return bool(_records(ord(ch)))


def _is_mark(ch: str) -> bool:
    recs = _records(ord(ch))
    return bool(recs) and all(r[0] == _NONSPACE_MARK for r in recs)


def _key(s: str, ignore_case: bool) -> tuple:
    """The Windows sort key's levels for ``s`` (UTF-16 units, one per character): (primary, diacritic, case,
    East Asian, special), each a tuple."""
    prim: list = []
    dia: list = []
    case: list = []
    east: list = []
    spec: list = []
    for ch in s:
        for sm, aw, dw, cw, ex in _records(ord(ch), ignore_case):
            if sm == _NONSPACE_MARK:
                if dia:
                    dia[-1] = (dia[-1] + dw) & 0xFF
                else:
                    dia.append(dw)      # a mark with nothing before it keeps a diacritic weight of its own
                continue
            if sm == _PUNCTUATION:
                spec.append((len(prim), aw, cw))
                continue
            if sm == _EASTASIA_SPECIAL and aw <= _MAX_REPEAT_AW:
                # K32: repeat and cho-on marks with nothing before them are all alike ("ー" = "々" = "ゞ", "ー"
                # finds "ゝ"); after a letter each keeps its own weights ("カー" <> "カゝ" <> "カヽ", "カ々" <> "カゝ")
                if prim or spec:      # punctuation before counts as something (sort_key repeats it: C-N3)
                    p = ("repeat", aw)
                else:
                    p = ("repeat",)
                    dw, cw = _MIN_DW, _MIN_CW
            else:
                p = (sm, aw)
            prim.append(p)
            dia.append(dw)
            case.append(cw)
            if ex:
                east.append((len(prim), ex))
    return (tuple(prim), tuple(dia), tuple(case), tuple(east), tuple(spec))


def hash_key(s: str, culture: str, ignore_case: bool) -> tuple:
    """The text's hash under ``culture`` and the option, as StringComparer.Create's GetHashCode: a hash of
    GetSortKey's bytes (_ValueComparer.GetHashCode(string) is textComparer.GetHashCode). Equal sort keys are
    exactly Compare = 0 (27,667 measured pairs, #376), except that Compare weighs ゟ as より while its key stays
    its own: such texts are equal but hash apart, as on Windows."""
    _check_culture(culture)
    return sort_key(s, culture, ignore_case)


def equals(a: str, b: str, culture: str, ignore_case: bool) -> bool:
    """``CompareInfo.Compare(a, b, ignore_case ? IgnoreCase : None) == 0`` for ``culture``: StringComparer.Create's
    Equals (_ValueComparer.Equals(string))."""
    return compare(a, b, culture, ignore_case) == 0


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
    if target == ((), (), (), (), ()) and _NUL not in value:
        return 0            # K32: a value that weighs nothing is found at the start
    n_prim, n_spec = len(target[0]), len(target[4])
    n = len(source)
    for i in range(n):
        if not _weighs(source[i]) and source[i] != _NUL:
            continue        # K32: a match is reported at its first weighed unit
        for j in range(i + 1, n + 1):
            piece = source[i:j]
            k = _key(piece, ic)
            if len(k[0]) > n_prim or len(k[4]) > n_spec:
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


# --- ordering (CompareInfo.Compare): the sort key's bytes, level by level ---------------------------------------
_KANA_SM = 0x22


def _vowel(aw: int) -> int:
    """The kana a cho-on mark lengthens after a kana of weight ``aw``: its row's vowel (ア 02 .. オ 06 in rows of
    eight: カー weighs as カア, キー as キイ, measured keys)."""
    return 2 + (aw - 2) % 8


# #376: a repeat mark's diacritic weight where it repeats a unit: ゞ ヾ 05, 々 06, the others the minimum (its table
# weight is 03 / 05; measured keys, .NET Framework 4.8 GetSortKey, 2026-12-10)
_MARK_DW = {3: 5, 5: 6}


def sort_key(s: str, culture: str, ignore_case: bool, _compare: bool = False) -> tuple:
    """Windows' sort key of ``s`` as its levels' bytes (primary, diacritic, case, East Asian, punctuation), which
    order as .NET Framework's ``CompareInfo.Compare`` does: primary weights concatenated; one diacritic and one case
    weight per primary weight, trailing minimum ones left out; the kana level from each kana's own weights (a mix of
    hiragana and katakana is encoded otherwise by Windows: not measured enough to port); punctuation as (0xFFFF minus
    the primary weights before it, two bytes) then its weight and case."""
    _check_culture(culture)
    ic = bool(ignore_case)
    prim, dia, case, east, marks, spec = bytearray(), [], [], [], [], bytearray()
    last: Optional[tuple] = None        # the last unit's primary records, when it had weights
    in_run = False                      # the last unit was a repeat or cho-on mark repeating a kana (#376)
    for ch in _units(s):
        recs = _records(ord(ch), ic)
        if not recs:
            continue
        if not (recs[0][0] == _EASTASIA_SPECIAL and recs[0][1] in (0, 1)):
            in_run = False
        if _compare and ch == "\u309f":
            # #376: Compare weighs the ligature ゟ as よ り, and a repeat mark after it repeats nothing (GetSortKey keeps
            # its own opaque key: measured, 2,278 + 67 cases, 2026-12-10)
            for u in "\u3088\u308a":
                for sm, aw, dw, cw, ex in _records(ord(u), ic):
                    prim += bytes((sm, aw))
                    dia.append(dw)
                    case.append(cw)
                    if ex:
                        east.append(_east(ex))
            last = None
            continue
        sm0 = recs[0][0]
        if sm0 == _NONSPACE_MARK:
            if dia:
                dia[-1] = (dia[-1] + recs[0][2]) & 0xFF
            else:
                dia.append(recs[0][2])
            continue
        if sm0 == _PUNCTUATION:
            n = len(prim) // 2
            if _compare:    # Compare weighs the position itself ("a" * 65534 + "-a" > "a" * 65535 + "-")
                spec += (0xFFFFFFFF - n).to_bytes(4, "big") + bytes((recs[0][1], recs[0][3]))
            else:           # the key's word wraps past 65,535 and is at least 2 (measured, review 2026-12-01)
                pos = max((0xFFFF - n) & 0xFFFF, 2)
                spec += bytes((pos >> 8, pos & 0xFF, recs[0][1], recs[0][3]))
            last = recs         # a cho-on mark after it repeats it as a primary weight (measured: "‑ー" = 06 85)
            continue
        if sm0 == _EASTASIA_SPECIAL and recs[0][1] in (0, 1):     # the repeat and cho-on marks (ゟ has weights)
            _sm, aw, dw, cw, _ex = recs[0]
            dw = _MARK_DW.get(dw, _MIN_DW)
            if last is not None and len(last) == 1 and last[0][0] == 0xFD:
                prim += bytes((0x05, last[0][1][2]))      # a mark after an ideograph FD FF hh ll: 05 hh (measured
                dia.append(dw)                            # keys; ー too, #376)
                case.append(_MIN_CW)
                continue                                  # #376: a run of marks repeats the same unit
            elif last is not None and len(last) == 1 and isinstance(last[0][1], int):
                lsm, law = last[0][0], last[0][1]
                if lsm == _KANA_SM:
                    w = (lsm, _vowel(law)) if aw == 1 else (lsm, law)
                    code = b"\x05" if aw == 1 else b"\x04"   # measured keys: 03 05 cho-on, 03 04 repeat
                    marks.append(code if in_run else b"\x03" + code)   # #376: 03 once per run of marks
                    prev = _east(last[0][4]) if last[0][4] else (b"", b"", b"")
                    east.append((b"", prev[1], prev[2]))      # it is katakana (and wide) as the kana before it
                else:
                    w = (lsm, law)
                prim += bytes(w)
                dia.append(dw if aw != 1 else _MIN_DW)
                case.append(_MIN_CW)
                in_run = True
                continue                                  # #376: a run of marks repeats the same unit
            else:
                prim += b"\xff\xff"      # with nothing before it: FF FF, and no diacritic or case weight
            last = None
            continue
        for sm, aw, dw, cw, ex in recs:
            prim += aw if isinstance(aw, bytes) else bytes((sm, aw))
            dia.append(dw)
            case.append(cw)
            if ex:
                east.append(_east(ex))
        last = recs
    while dia and dia[-1] == _MIN_DW:
        dia.pop()
    while case and case[-1] == _MIN_CW:
        case.pop()
    ea = b""
    if east or marks:   # the kana level: small kana, FF, cho-on / repeat marks, 02, katakana, FF, width, FF
        # per kana: c4 when it is katakana (wide), else e4 in the katakana part and c5 in the width part, the trailing
        # ones left out (measured: "あア" katakana part e4 c4, "あｱ" width part c5 c4)
        kata = b"".join(b"\xc4" if e[1] else b"\xe4" for e in east).rstrip(b"\xe4")
        width = b"".join(b"\xc4" if e[2] else b"\xc5" for e in east).rstrip(b"\xc5")
        ea = b"".join(e[0] for e in east) + b"\xff" + b"".join(marks) + b"\x02" + kata + b"\xff" + width + b"\xff"
    return (bytes(prim), bytes(dia), bytes(case), ea, bytes(spec))


def _east(ex: bytes) -> tuple:
    """A kana's own East Asian weights from its one-unit key (small, FF, 02, katakana, FF, width, FF): its three
    parts."""
    small, rest = ex.split(b"\xff", 1)
    kata, width = rest[1:].split(b"\xff")[:2]
    return (small, kata, width)


def compare(a: str, b: str, culture: str, ignore_case: bool) -> int:
    """``Math.Sign(CompareInfo.Compare(a, b, ignore_case ? IgnoreCase : None))`` for ``culture``: by the sort keys'
    levels in order, 0 when they're equal (#376)."""
    _check_culture(culture)
    if a == b:
        return 0
    x, y = sort_key(a, culture, ignore_case, True), sort_key(b, culture, ignore_case, True)
    if x[:2] == y[:2] and x[2] != y[2]:
        return _case_order(_units(a), _units(b), culture, bool(ignore_case), x[2], y[2])
    if x == y:
        return 0        # #376: equal keys compare equal (4,515 of 4,515 measured, 2026-12-10)
    return -1 if x < y else 1


def _letter(ch: str) -> bool:
    """Whether a unit has a primary weight (a letter, digit or symbol, not punctuation or an ignorable)."""
    recs = _records(ord(ch))
    return bool(recs) and recs[0][0] != _PUNCTUATION


def _case_order(a: str, b: str, culture: str, ic: bool, ca: bytes, cb: bytes) -> int:
    """Two texts that differ first by case. Measured (.NET Framework, 803 such pairs): while both are ASCII, the first
    case difference counts, as in the sort key; from the first unit that isn't ASCII on, the comparison starts again,
    and a case difference there wins over one before it ("Dådå" < "dåDå", "tqaÑå" > "tqAñå", "ßëBе" < "ßËbе")."""
    i = j = 0
    while True:     # the ASCII walk pairs letters; ASCII units without a primary weight (punctuation, NUL,
        while i < len(a) and a[i] < "\x80" and not _letter(a[i]):     # controls) are passed over on each
            i += 1  # side (measured, review 2026-12-01: "x" NUL "Aé" < "Xaé", "e-A" < "Ea" U+200D)
        while j < len(b) and b[j] < "\x80" and not _letter(b[j]):
            j += 1
        if i < len(a) and j < len(b) and a[i] < "\x80" and b[j] < "\x80":
            i, j = i + 1, j + 1
            continue
        break
    if i < len(a) and j < len(b) and 0 < i + j:
        ta, tb = sort_key(a[i:], culture, ic)[2], sort_key(b[j:], culture, ic)[2]
        if ta != tb:
            return -1 if ta < tb else 1
    return -1 if ca < cb else 1
