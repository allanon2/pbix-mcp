"""Generate the cases for the culture IndexOf / Compare differential (pivot-studio #105, audit K32).

Writes a tab-separated file, one case per line:
    id  kind  category  culture  options  source  value
kind is I (CompareInfo.IndexOf(source, value, options)) or C (CompareInfo.Compare(source, value, options),
with both sort keys); culture is "-" for the invariant culture; options None or IgnoreCase; strings are
space-separated hex UTF-16 units, "-" for the empty string. run.ps1 evaluates them on .NET Framework.

Usage: python gen_cases.py OUT.tsv            the first round (targeted edges, fuzz on a small alphabet)
       python gen_cases.py OUT.tsv --fresh   a second round the matcher was not fitted on: a new seed, a wide
                                             alphabet (Latin, Greek, Cyrillic, punctuation, kana, fullwidth), NUL
       python gen_cases.py OUT.tsv --extra   a third: CJK ideographs, jamo, Hangul, repeat and cho-on marks
"""
from __future__ import annotations

import random
import sys

CULTURES = ["", "en-US", "en-AU"]
OPTIONS = ["None", "IgnoreCase"]

IGN = ["­", "​", "‌", "‍", "﻿", "\u0001", "\u0000", "\u007f"]
ACUTE, DIAER = "́", "̈"
SMILE = "\ud83d\ude00"

# category -> (sources, values): every source against every value
TARGETED = {
    "ignorable": (
        ["abc", "a­bc", "­abc", "abc­", "a​b", "a‍b‌", "﻿ab", "a\u0001b",
         "a\u0000b", "ab\u007f", "­", "­​", "xa­"],
        ["a", "b", "ab", "bc", "­", "​", "‍", "﻿", "\u0001", "\u0000", "­​",
         "a­", "­b", "a­b", "­" + "c", "c­", "‌b"]),
    "combining": (
        ["é", "é", "xéy", "xéy", "é̈", "ë́", "aé", "e",
         "́", "áb", "ée", "ée", "ex́", "́e", "ü", "ü", "è"],
        ["e", "é", "é", "́", "̈", "ë", "ü", "u", "a", "ae", "xe", "é̈",
         "è", "́e", "x"]),
    "expansion": (
        ["straße", "strasse", "STRASSE", "STRAẞE", "ß", "ss", "sß", "æ", "ae", "Æ",
         "AE", "œuvre", "oeuvre", "ﬁne", "fine", "ĳs", "ijs", "æon", "aæ", "þ",
         "th", "Ǆ", "DŽ"],
        ["ss", "s", "ß", "ẞ", "SS", "a", "e", "ae", "æ", "Æ", "AE", "œ", "oe", "o",
         "ﬁ", "fi", "f", "i", "ĳ", "ij", "j", "þ", "th", "t", "Ǆ", "DŽ", "D"]),
    "width": (
        ["ＡBC", "ABC", "abc", "ａｂ", "ｱｲ", "アイ", "あい", "ｶﾞ",
         "ガ", "が", "1２", "²", "2", "①", "1"],
        ["A", "Ａ", "a", "ａ", "ab", "ｱ", "ア", "あ", "イ ", "ガ", "が",
         "ｶﾞ", "カ", "2", "２", "²", "1", "①"]),
    "kana": (
        ["ひらがな", "ヒラガナ", "ﾋﾗｶﾞﾅ", "ぁ",
         "あ", "ァ", "ア", "ー", "カー", "カア", "佐々木",
         "佐佐木", "あゝ"],
        ["らが", "ラガ", "ﾗｶﾞ", "ぁ", "あ", "ァ", "ア", "ー",
         "ア", "佐佐", "々", "ああ", "ゝ"]),
    "case": (
        ["Istanbul", "İstanbul", "ıstanbul", "istanbul", "ISTANBUL", "σοφος",
         "ΣΟΦΟΣ", "ǅungla", "ǄUNGLA", "ǆungla", "Dzungla", "Hello",
         "hELLO", "Été", "éTÉ", "K", "K", "k", "µ", "μ", "ſ"],
        ["i", "I", "İ", "ı", "is", "IS", "σ", "ς", "Σ", "Ǆ", "ǅ", "ǆ",
         "dz", "DZ", "ello", "ELLO", "ét", "ÉT", "k", "K", "K", "μ", "µ", "s", "S",
         "ſ"]),
    "punct": (
        ["co-op", "coop", "co‑op", "co'op", "it's", "its", "co’op", "a-b-c", "abc", "-ab", "ab-",
         "a--b", "a b", "a,b", "a.b", "e-́", "a‐b", "a–b", "a—b"],
        ["coop", "co-op", "-", "'", "op", "-op", "o-o", "oo", "ts", "'s", "s", "ab", "a-b", "b-c", "bc", "a b",
         "a.b", ",", "‑", "‐", "–", "́", "-́", "--"]),
    "digits": (
        ["a1b2", "١٢", "12", "½", "1/2", "Ⅰ", "I", "x9", "٩", "9", "９"],
        ["1", "2", "12", "١", "٢", "½", "1/2", "Ⅰ", "I", "9", "٩", "９"]),
    "surrogate": (
        [SMILE, "a" + SMILE + "b", "\ud800", "a\ud800b", "\udc00", "a\udc00b", "\ud800\ud800", SMILE + SMILE,
         "\ud83d", "x\ude00", "\U0001d400".encode("utf-16-le").decode("utf-16-le", "surrogatepass"),
         "𝐀", "A"],
        [SMILE, "\ud83d", "\ude00", "\ud800", "\udc00", "b", "a", "ab", "𝐀", "A", "\ud835",
         SMILE + "b"]),
    "empty": (
        ["", "a", "­", "́", "-", " "],
        ["", "a", "­", "́", "-", " ", "​­"]),
}

# the fuzz alphabet: units that hit the categories above
ALPHA = (list("abesAESfi-' 1") + IGN[:6] + [ACUTE, DIAER, "é", "É", "ß", "ẞ", "æ", "Æ",
         "œ", "ﬁ", "ı", "İ", "Ｓ", "ｓ", "Ａ", "¹", "①", "ア", "あ",
         "ｱ", "σ", "ς", "Σ", "ǅ", "ǆ", "ĳ", "‑", "ー", "\ud83d",
         "\ude00", "̀"])

# Compare(a, b) == 0 cases
EQ_PAIRS = [
    ("straße", "strasse"), ("ß", "ss"), ("ẞ", "SS"), ("ẞ", "ß"), ("æ", "ae"),
    ("Æ", "AE"), ("Æ", "ae"), ("œ", "oe"), ("ﬁ", "fi"), ("ĳ", "ij"), ("é", "é"),
    ("é", "É"), ("é̈", "ë́"), ("a­b", "ab"), ("ab", "a​b"), ("", "­"),
    ("", "​﻿"), ("co-op", "coop"), ("co-op", "co'op"), ("Ａ", "A"), ("Ａ", "a"),
    ("ア", "あ"), ("ア", "ｱ"), ("ı", "i"), ("İ", "i"), ("ı", "I"), ("σ", "ς"),
    ("σ", "Σ"), ("ς", "Σ"), ("ǅ", "Ǆ"), ("ǅ", "ǆ"), ("Ǆ", "DZ"),
    ("Ǆ", "DŽ"), ("Hello", "HELLO"), ("Hello", "hello"), ("1", "¹"), ("1", "①"), ("2", "２"),
    ("K", "K"), ("K", "k"), ("µ", "μ"), ("ſ", "s"), (SMILE, SMILE), ("\ud800", "\udc00"),
    ("\ud800", ""), ("a\ud800", "a"), ("́", ""), ("e", "é"), ("-", ""), ("a-", "a"), ("a", "a "),
    ("カー", "カア"), ("佐々", "佐佐"), ("½", "1/2"), ("Ⅰ", "I"),
    ("١", "1"), ("þ", "th"), ("Þ", "TH"), ("\u0000", ""), ("a\u0000", "a"), ("\u0001", ""),
    ("\u007f", ""), ("‑", "-"), ("‐", "-"), ("–", "-"), ("’", "'"), ("è", "è"),
    ("è", "é"), ("ぁ", "あ"), ("ァ", "ア"), ("が", "ガ"), ("が", "ｶﾞ"),
]


def hexs(s: str) -> str:
    if s == "":
        return "-"
    b = s.encode("utf-16-le", "surrogatepass")   # a non-BMP character as its two surrogates
    return " ".join(f"{int.from_bytes(b[i:i + 2], 'little'):04x}" for i in range(0, len(b), 2))


# the fresh round: small units drawn from these ranges, plus the first round's alphabet and NUL
WIDE = [(0x0000, 0x0250), (0x0300, 0x0370), (0x0370, 0x0530), (0x2000, 0x2070), (0x3040, 0x3100), (0xFF00, 0xFFF0)]
FRESH_PROBES = [
    ("a\u0000b", "a\u200d"), ("a\u0000", "a\u00ad"), ("\u0000a", "\u00ada"), ("ab\u0000", "b\u00ad"),
    ("a\u0000b", "\u00adb"), ("a\u00ad\u0000b", "a\u00ad"), ("a\u0000\u0000b", "a\u00ad"), ("a\u0000b", "a\u0000"),
    ("a\u0000b", "a\u00ad\u00ad"), ("ab", "a\u00ad\u0000"), ("a\u0000b", "a\u0000\u00ad"), ("ax", "a\u00ad"),
    ("e-\u0301x", "-\u0301"), ("e-\u0301x", "e-"), ("e\u0301-x", "\u0301-"), ("\u30ab\u30fc\u30ad", "\u30fc\u30ad"),
    ("\u30ab\u30fc", "\u30ab\u30a2"), ("\u30ab\u30fd", "\u30ab\u30ab"), ("\u3042\u309d", "\u3042\u3042"),
    ("a\uff0db", "a-b"), ("a-b", "\uff0d"), ("\u00c5", "A\u030a"), ("\u212b", "\u00c5"), ("\u01c4", "D"),
]


def wide_char(rnd: random.Random) -> str:
    if rnd.random() < 0.4:
        return rnd.choice(ALPHA + ["\u0000"])
    lo, hi = rnd.choice(WIDE)
    c = rnd.randrange(lo, hi)
    return chr(c) if not 0xD800 <= c < 0xE000 else "a"


def fresh(out: str) -> None:
    rows = []

    def add(kind, cat, src, val, cultures, options=OPTIONS):
        for c in cultures:
            for o in options:
                rows.append((kind, cat, c or "-", o, hexs(src), hexs(val)))
    for s, v in FRESH_PROBES:
        add("I", "fresh-probe", s, v, ["", "en-AU"])
        add("C", "fresh-probe-eq", s, v, ["en-US"])
    rnd = random.Random(20261201)
    for _ in range(4000):
        s = "".join(wide_char(rnd) for _ in range(rnd.randint(0, 7)))
        k = rnd.randint(0, 3)
        if s and rnd.random() < 0.5:     # half the values cut from the source, so matches are common
            a = rnd.randrange(len(s))
            v = s[a:a + rnd.randint(1, 3)]
        else:
            v = "".join(wide_char(rnd) for _ in range(k))
        add("I", "fresh-fuzz", s, v, [rnd.choice(CULTURES)])
    for _ in range(1500):
        a = "".join(wide_char(rnd) for _ in range(rnd.randint(0, 4)))
        b = a if rnd.random() < 0.3 else "".join(wide_char(rnd) for _ in range(rnd.randint(0, 4)))
        if rnd.random() < 0.5 and a:     # perturb: swap case, drop or add an ignorable
            b = a.swapcase() if rnd.random() < 0.5 else a + rnd.choice(IGN)
        add("C", "fresh-eq", a, b, [rnd.choice(CULTURES)])
    with open(out, "w", encoding="utf-8", newline="\n") as f:
        for i, r in enumerate(rows):
            f.write("\t".join((f"f{i}",) + r) + "\n")
    print(f"wrote {len(rows)} fresh cases to {out}")


def extra(out: str) -> None:
    """A third round for the levels the first two left unmeasured: CJK ideographs, jamo, repeat and cho-on marks."""
    rows = []

    def add(kind, cat, src, val, cultures=("",), options=OPTIONS):
        for c in cultures:
            for o in options:
                rows.append((kind, cat, c or "-", o, hexs(src), hexs(val)))
    for base in (0x4E00, 0x3400, 0x1100, 0x1160, 0x11A8, 0xAC00):
        for k in range(24):
            a, b = chr(base + k), chr(base + k + 1)
            add("C", "extra-eq", a, b)
            add("I", "extra", a + b, b)
            add("I", "extra", a, b)
    for a, b in [("\u30ab\u30fc", "\u30ab\u309d"), ("\u30ab\u30fc", "\u30ab\u30fd"), ("\u30ab\u3005", "\u30ab\u309d"),
                 ("\u30a2\u30fc", "\u30a2\u30a2"), ("\u30fc\u30ab", "\u3005\u30ab"), ("\u30ab\u30fd", "\u30ab\u30ab"),
                 ("\u30ab\u30fc", "\u30ad\u30fc"), ("\u30fc", "\u3005"), ("\u30fc", "\u309e")]:
        add("C", "extra-eq", a, b)
    for s, v in [("\u30ab\u30fc\u30ad", "\u30fc\u30ad"), ("\u30a2\u30fc\u30a2", "\u30fc\u30a2"),
                 ("\u30ab\u30fc", "\u30ab\u309d"), ("\u30ab\u30fc", "\u30ab\u30a2"), ("\u30ab\u30fd", "\u30ab")]:
        add("I", "extra", s, v)
    with open(out, "w", encoding="utf-8", newline="\n") as f:
        for i, r in enumerate(rows):
            f.write("\t".join((f"x{i}",) + r) + "\n")
    print(f"wrote {len(rows)} extra cases to {out}")


def main() -> None:
    out = sys.argv[1]
    if "--extra" in sys.argv:
        extra(out)
        return
    if "--fresh" in sys.argv:
        fresh(out)
        return
    rows = []

    def add(kind, cat, src, val, cultures=CULTURES, options=OPTIONS):
        for c in cultures:
            for o in options:
                rows.append((kind, cat, c or "-", o, hexs(src), hexs(val)))

    for cat, (srcs, vals) in TARGETED.items():
        for s in srcs:
            for v in vals:
                add("I", cat, s, v, cultures=["", "en-US"])
    rnd = random.Random(105)
    for _ in range(2500):
        s = "".join(rnd.choice(ALPHA) for _ in range(rnd.randint(0, 6)))
        v = "".join(rnd.choice(ALPHA) for _ in range(rnd.randint(0, 3)))
        add("I", "fuzz", s, v, cultures=[rnd.choice(CULTURES)])
    for a, b in EQ_PAIRS:
        add("C", "equals", a, b)
        add("C", "equals", b, a, cultures=["en-AU"])
    for _ in range(400):
        a = "".join(rnd.choice(ALPHA) for _ in range(rnd.randint(0, 4)))
        b = "".join(rnd.choice(ALPHA) for _ in range(rnd.randint(0, 4)))
        add("C", "equals-fuzz", a, b, cultures=[rnd.choice(CULTURES)])
    # an ASCII-only block: .NET may take a fast path for ASCII text
    for _ in range(300):
        s = "".join(rnd.choice("aAbB-' 1sS\u0001") for _ in range(rnd.randint(0, 6)))
        v = "".join(rnd.choice("aAbB-' 1sS\u0001") for _ in range(rnd.randint(0, 3)))
        add("I", "ascii", s, v, cultures=["en-US"])
    with open(out, "w", encoding="utf-8", newline="\n") as f:
        for i, r in enumerate(rows):
            f.write("\t".join((str(i),) + r) + "\n")
    print(f"wrote {len(rows)} cases to {out}")


if __name__ == "__main__":
    main()
