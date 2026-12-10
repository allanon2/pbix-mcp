"""#376: our sort_key serialized as .NET's GetSortKey bytes (levels joined by 01, then 00) against every measured key.
Prints matches per category and the first mismatches. Usage: <fork python> -B keys.py CASES RESULTS"""
import sys
from collections import Counter
from pbix_mcp.m import culture_match as cm

def dec(h):
    return "" if h == "-" else "".join(chr(int(x, 16)) for x in h.split())

if __name__ == "__main__":
    cases = {l.split("\t")[0]: l.rstrip("\n").split("\t") for l in open(sys.argv[1], encoding="utf-8") if l.strip()}
    seen, ok, bad = {}, Counter(), []
    for l in open(sys.argv[2], encoding="utf-8-sig"):
        f = l.rstrip("\r\n").split("\t")
        if l.startswith("#") or len(f) != 4:
            continue
        c = cases[f[0]]
        for s, k in ((dec(c[5]), f[2]), (dec(c[6]), f[3])):
            if s in seen:
                continue
            seen[s] = k
            p, d, cs, ea, sp = cm.sort_key(s, "", False)
            ours = (p + b"\x01" + d + b"\x01" + cs + b"\x01" + ea + b"\x01" + sp + b"\x00").hex()
            ok[(c[2], ours == k)] += 1
            if ours != k:
                bad.append((c[2], s, k, ours))
    print(dict(ok))
    for b in [x for x in bad if x[0] == (sys.argv[3] if len(sys.argv) > 3 else x[0])][:40]:
        print(b[0], b[1], "\n   net ", b[2], "\n   ours", b[3])
