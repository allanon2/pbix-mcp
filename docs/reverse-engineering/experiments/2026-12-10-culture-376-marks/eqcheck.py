"""#376 review: over every measured Compare pair, does (our GetSortKey bytes equal) agree with (.NET Compare == 0)?
Also old _key equality. Prints a table of disagreements by kind."""
import sys
from collections import Counter
from pbix_mcp.m import culture_match as cm
def dec(h): return "" if h == "-" else "".join(chr(int(x, 16)) for x in h.split())
if __name__ == "__main__":
    d = sys.argv[1]; c = Counter(); ex = []
    for cf, rf in (("cases.tsv", "results.tsv"), ("round2.tsv", "results2.tsv")):
        cases = {l.split("\t")[0]: l.rstrip("\n").split("\t") for l in open(f"{d}/{cf}", encoding="utf-8") if l.strip()}
        for l in open(f"{d}/{rf}", encoding="utf-8-sig"):
            f = l.rstrip("\r\n").split("\t")
            if l.startswith("#") or len(f) < 2 or f[1].startswith("ERR"): continue
            k = cases[f[0]]
            if k[1] != "C": continue
            cul, ic, a, b = ("" if k[3] == "-" else k[3]), k[4] == "IgnoreCase", dec(k[5]), dec(k[6])
            net0 = int(f[1]) == 0
            sk = cm.sort_key(a, cul, ic) == cm.sort_key(b, cul, ic)
            old = cm._key(cm._units(a), ic) == cm._key(cm._units(b), ic)
            lig = "ゟ" in a + b
            c[("sortkey", "lig" if lig else "-", sk == net0)] += 1
            c[("_key", "lig" if lig else "-", old == net0)] += 1
            if sk != net0 and not lig and len(ex) < 8: ex.append((a, b, k[4], f[1], sk))
    for key in sorted(c): print(key, c[key])
    for e in ex: print("  MISS", e)
