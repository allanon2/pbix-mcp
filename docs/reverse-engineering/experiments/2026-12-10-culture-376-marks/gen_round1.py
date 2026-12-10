"""#376 round 1: one sweep per residue cause, invariant culture, None only (the residue's IgnoreCase rows mirror None).
c1  IndexOf("a" X "b", "a" W) and ("a" X "b", "a" W "b") for X in {NUL, W itself, U+00AD}, W every weightless unit
c2  IndexOf("a" W U+0301 "b", "a" W) and ("a" W U+0301, "a"), W every weightless unit
c3  Compare/GetSortKey of ゟ in context (alone, before/after kana, latin, han, itself)
c4  Compare/GetSortKey of runs of ゝヽゞヾ々ー (1-2 long) alone and after あ, ア, a, 漢; every pair within a prefix
Usage: <fork python> -B gen_round1.py CASES.tsv
"""
import sys

from pbix_mcp.m import culture_match as cm


def hx(s: str) -> str:
    return " ".join(f"{ord(c):04x}" for c in s) or "-"


def weightless() -> list[str]:
    return [chr(u) for u in range(1, 0x10000) if not 0xD800 <= u < 0xE000 and not cm._weighs(chr(u))]


if __name__ == "__main__":
    rows = []
    W = weightless()
    for w in W:
        for x in ("\0", w, "­"):
            rows.append(("c1", "I", "a" + x + "b", "a" + w))
        rows.append(("c1", "I", "a\0b", "a" + w + "b"))
        rows.append(("c2", "I", "a" + w + "́b", "a" + w))
        rows.append(("c2", "I", "a" + w + "́", "a"))
    ctx = ["", "あ", "ア", "a", "漢", "ゟ", "より", "ゝ"]
    c3 = sorted({p + "ゟ" + q for p in ctx for q in ctx} | {"より", "ヨリ", "よ", "り"})
    for i, a in enumerate(c3):
        for b in c3[i:]:
            rows.append(("c3", "C", a, b))
    marks = "ゝヽゞヾ々ー"
    runs = [m for m in marks] + [m + n for m in marks for n in marks]
    for pre in ("", "あ", "ア", "a", "漢"):
        ss = [pre + r for r in runs]
        for i, a in enumerate(ss):
            for b in ss[i:]:
                rows.append(("c4", "C", a, b))
    with open(sys.argv[1], "w", encoding="utf-8") as f:
        for i, (cat, kind, a, b) in enumerate(rows):
            f.write("\t".join((f"r{i}", kind, cat, "-", "None", hx(a), hx(b))) + "\n")
    print(len(rows), "cases;", len(W), "weightless units")
