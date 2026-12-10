"""#376: the repeat and cho-on marks and the ligature ゟ in CompareInfo.Compare, measured on .NET Framework 4.8 on
Windows 10.0.26300 (NUC, 2026-12-10; docs/reverse-engineering/experiments/2026-12-10-culture-376-marks). Each case
culture_match answered otherwise before the rules were ported, with .NET's answer expected: a run of marks repeats
the unit before it (03 once per run at the kana level), ゞ ヾ and 々 weigh their diacritic (05, 06), ー after an
ideograph repeats it as 々 does, Compare weighs ゟ as よ り, and equal keys compare equal."""
import os

import pytest

from pbix_mcp.m import culture_match as cm

FIXTURE = os.path.join(os.path.dirname(__file__), "fixtures", "culture_376.tsv")


def _dec(h: str) -> str:
    return "" if h == "-" else "".join(chr(int(x, 16)) for x in h.split())


def _rows():
    with open(FIXTURE, encoding="utf-8") as f:
        return [ln.rstrip("\n").split("\t") for ln in f if ln.strip() and not ln.startswith("#")]


def test_every_measured_case_matches():
    rows = _rows()
    assert len(rows) == 3353
    bad = []
    for kind, culture, options, a, b, dotnet in rows:
        cul, ic = ("" if culture == "-" else culture), options == "IgnoreCase"
        ours = (cm.index_of if kind == "I" else cm.compare)(_dec(a), _dec(b), cul, ic)
        if ours != int(dotnet):
            bad.append((kind, _dec(a), _dec(b), options, int(dotnet), ours))
    assert bad == [], f"{len(bad)} of {len(rows)} differ, first {bad[:5]}"


@pytest.mark.parametrize("a, b, want", [
    ("あゝゝ", "あゝヽ", 0),      # a run repeats あ: equal keys compare equal
    ("aゟゝ", "aゟ漢", 1),        # ゟ as より; the mark after it repeats nothing (FF FF)
    ("漢ー", "漢ゝ", 0),          # ー after an ideograph repeats it, as ゝ does
    ("あゞ", "あ々", -1),         # ゞ's diacritic 05 before 々's 06
])
def test_the_rules_by_example(a, b, want):
    assert cm.compare(a, b, "", False) == want


def test_every_measured_sort_key():
    """GetSortKey's bytes: the levels joined by 01, then 00; a run of marks writes 03 once at the kana level."""
    path = os.path.join(os.path.dirname(__file__), "fixtures", "culture_376_keys.tsv")
    with open(path, encoding="utf-8") as f:
        rows = [ln.rstrip("\n").split("\t") for ln in f if ln.strip() and not ln.startswith("#")]
    assert len(rows) == 277
    bad = []
    for text, key in rows:
        p, d, c, ea, sp = cm.sort_key(_dec(text), "", False)
        ours = (p + b"\x01" + d + b"\x01" + c + b"\x01" + ea + b"\x01" + sp + b"\x00").hex()
        if ours != key:
            bad.append((_dec(text), key, ours))
    assert bad == [], f"{len(bad)} of {len(rows)} keys differ, first {bad[:3]}"
