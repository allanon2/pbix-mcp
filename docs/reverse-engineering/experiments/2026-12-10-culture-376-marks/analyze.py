"""#376 round 1: culture_match against .NET per cause. Prints, per category, the count of differing cases and the
patterns: c1/c2 group each weightless unit by its tuple of .NET answers (with Unicode category and NLS key), c3/c4
list each differing pair with both keys. Usage: <fork python> -B analyze.py CASES.tsv RESULTS.tsv"""
import sys
import unicodedata
from collections import Counter, defaultdict

from pbix_mcp.m import culture_match as cm


def dec(h):
    return "" if h == "-" else "".join(chr(int(x, 16)) for x in h.split())


def show(s):
    return "".join(c if 0x21 <= ord(c) < 0x7F or ord(c) > 0x3000 else f"<{ord(c):04x}>" for c in s) or "''"


if __name__ == "__main__":
    cases = {l.split("\t")[0]: l.rstrip("\n").split("\t") for l in open(sys.argv[1], encoding="utf-8") if l.strip()}
    res = {}
    for l in open(sys.argv[2], encoding="utf-8-sig"):
        if l.startswith("#") or not l.strip():
            continue
        f = l.rstrip("\r\n").split("\t")
        res[f[0]] = f[1:]
    per_w = defaultdict(list)
    diff = Counter()
    pairs = defaultdict(list)
    for cid, c in cases.items():
        cat, kind, a, b = c[2], c[1], dec(c[5]), dec(c[6])
        r = res.get(cid)
        if r is None or r[0].startswith("ERR"):
            diff[(cat, "no answer")] += 1
            continue
        if kind == "I":
            ours, net = cm.index_of(a, b, "", False), int(r[0])
            w = b[1] if cat == "c1" and len(b) >= 2 else (a[1] if cat == "c2" else "?")
            per_w[(cat, w)].append((net, ours))
        else:
            ours, net = cm.compare(a, b, "", False), int(r[0])
            if ours != net:
                pairs[cat].append((a, b, net, ours, r[1], r[2]))
        diff[(cat, "same" if ours == net else "DIFF")] += 1
    print("counts:", dict(sorted(diff.items())))
    for cat in ("c1", "c2"):
        bad = {w: v for (k, w), v in per_w.items() if k == cat and any(n != o for n, o in v)}
        print(f"\n{cat}: {len(bad)} weightless units with a differing case")
        groups = defaultdict(list)
        for w, v in bad.items():
            groups[(tuple(n for n, _ in v), tuple(o for _, o in v), unicodedata.category(w))].append(w)
        for (net, ours, catg), ws in sorted(groups.items(), key=lambda g: -len(g[1])):
            print(f"  {len(ws):5d} {catg} net={net} ours={ours}: {' '.join(f'{ord(w):04X}' for w in ws[:16])}")
        good = Counter(unicodedata.category(w) for (k, w), v in per_w.items() if k == cat and all(n == o for n, o in v))
        print("  matching units by category:", dict(good.most_common(8)))
    for cat in ("c3", "c4"):
        print(f"\n{cat}: {len(pairs[cat])} differing pairs")
        for a, b, n, o, ka, kb in pairs[cat][:25]:
            print(f"  {show(a)} vs {show(b)}: net {n} ours {o}  {ka} | {kb}")
