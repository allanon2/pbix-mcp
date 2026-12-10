"""#376 round 1, causes 3 and 4: candidate rules checked against every measured Compare pair.
A: .NET's Compare is the sign of the byte comparison of the two GetSortKey keys it returned.
B: ours with ゟ expanded to より on both sides.
C: B, and equal keys (after the expansion's keys) compare equal (A where both keys match).
Prints, per category, how many pairs each candidate gets right. Usage: <fork python> -B fit34.py CASES RESULTS"""
import sys
from collections import Counter

from pbix_mcp.m import culture_match as cm


def dec(h):
    return "" if h == "-" else "".join(chr(int(x, 16)) for x in h.split())


def sgn(x):
    return (x > 0) - (x < 0)


if __name__ == "__main__":
    cases = {l.split("\t")[0]: l.rstrip("\n").split("\t") for l in open(sys.argv[1], encoding="utf-8") if l.strip()}
    ok = Counter()
    n = Counter()
    miss = {}
    for l in open(sys.argv[2], encoding="utf-8-sig"):
        f = l.rstrip("\r\n").split("\t")
        if l.startswith("#") or len(f) != 4:
            continue
        c = cases[f[0]]
        cat, a, b = c[2], dec(c[5]), dec(c[6])
        net, ka, kb = int(f[1]), bytes.fromhex(f[2]), bytes.fromhex(f[3])
        n[cat] += 1
        A = sgn((ka > kb) - (ka < kb))
        ea, eb = a.replace("ゟ", "より"), b.replace("ゟ", "より")
        B = cm.compare(ea, eb, "", False)
        C = 0 if cm.sort_key(ea, "", False) == cm.sort_key(eb, "", False) else B
        for name, v in (("A keys", A), ("B expand", B), ("C expand+equal keys", C), ("ours", cm.compare(a, b, "", False))):
            ok[(cat, name)] += v == net
            if v != net and (cat, name) not in miss:
                miss[(cat, name)] = (a, b, net, v)
    for k in sorted(ok):
        print(f"{k[0]} {k[1]:24s} {ok[k]:5d} of {n[k[0]]}" + ("" if ok[k] == n[k[0]] else f"   first miss {miss[k]}"))
