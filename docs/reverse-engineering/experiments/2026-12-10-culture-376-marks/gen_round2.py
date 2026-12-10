"""#376 round 2: points the round-1 candidates were not fitted on. Seeded (20261210), invariant culture, None and
IgnoreCase. f_idx: IndexOf over random texts from an alphabet of letters, weightless units, NUL, combining marks; the
value is often a cut of the source with weightless units appended. f_cmp: Compare of random texts from kana, repeat
and cho-on marks, ゟ, punctuation, latin, han. f_punct: runs of marks after punctuation, every pair in a prefix.
Usage: <fork python> -B gen_round2.py CASES.tsv"""
import random
import sys

from pbix_mcp.m import culture_match as cm

rnd = random.Random(20261210)


def hx(s):
    return " ".join(f"{ord(c):04x}" for c in s) or "-"


if __name__ == "__main__":
    W = [chr(u) for u in range(1, 0x10000) if not 0xD800 <= u < 0xE000 and not cm._weighs(chr(u))]
    rows = []
    letters = "abAé漢あ"
    marks = "゙́̈"
    for _ in range(6000):
        alpha = [rnd.choice(letters), rnd.choice(W), rnd.choice(W), "\0", rnd.choice(marks), rnd.choice(letters)]
        s = "".join(rnd.choice(alpha) for _ in range(rnd.randint(1, 7)))
        if rnd.random() < 0.6 and s:
            i = rnd.randrange(len(s)); j = rnd.randint(i + 1, len(s)); v = s[i:j]
        else:
            v = "".join(rnd.choice(alpha) for _ in range(rnd.randint(1, 3)))
        if rnd.random() < 0.5:
            v += "".join(rnd.choice(W) for _ in range(rnd.randint(1, 2)))
        rows.append(("f_idx", "I", rnd.choice(("None", "IgnoreCase")), s, v))
    K = "あかがアカガｱﾞーゝヽゞヾ々ゟ漢一a-'"
    for _ in range(5000):
        a = "".join(rnd.choice(K) for _ in range(rnd.randint(1, 5)))
        b = a if rnd.random() < 0.1 else "".join(rnd.choice(K) for _ in range(rnd.randint(1, 5)))
        if rnd.random() < 0.3 and a:
            b = list(a); b[rnd.randrange(len(b))] = rnd.choice(K); b = "".join(b)
        rows.append(("f_cmp", "C", rnd.choice(("None", "IgnoreCase")), a, b))
    runs = list("ゝヽゞヾ々ー") + [m + n for m in "ゝヽゞヾ々ー" for n in "ゝヽゞヾ々ー"]
    for pre in ("-", "'", "-a", "a-", "あ-"):
        ss = [pre + r for r in runs] + [pre + r + "a" for r in runs[:6]]
        for i, x in enumerate(ss):
            for y in ss[i:]:
                rows.append(("f_punct", "C", "None", x, y))
    with open(sys.argv[1], "w", encoding="utf-8") as f:
        for i, (cat, kind, opt, a, b) in enumerate(rows):
            f.write("\t".join((f"q{i}", kind, cat, "-", opt, hx(a), hx(b))) + "\n")
    print(len(rows), "cases")
