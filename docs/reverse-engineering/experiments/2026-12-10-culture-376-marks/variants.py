"""#376: IndexOf rule variants against rounds 1 and 2 (every I case). Prints wrong counts per variant."""
import sys
from collections import Counter
from pbix_mcp.m import culture_match as cm
def dec(h): return "" if h == "-" else "".join(chr(int(x, 16)) for x in h.split())
NUL = "\0"
V0 = cm._stops
def v_none(s, j): return False
def v_skip(s, j, _f=cm._stops):
    return _f(s, j)
def v_direct(s, j):                     # only a NUL or mark right at j
    return s[j] == NUL or cm._is_mark(s[j])
def v_nul_direct_mark_skip(s, j):
    return s[j] == NUL or (V0(s, j) and not s[j] == NUL and cm._is_mark(next((c for c in s[j:] if cm._weighs(c) or c == NUL or cm._is_mark(c)), "a")))
def v_nul_direct(s, j): return s[j] == NUL
def v_mark_skip(s, j):
    k = j
    while k < len(s) and s[k] != NUL and not cm._weighs(s[k]) and not cm._is_mark(s[k]): k += 1
    return k < len(s) and cm._is_mark(s[k])
V = dict(none=v_none, skip=v_skip, direct=v_direct, nul_direct=v_nul_direct, mark_skip=v_mark_skip,
         nul_direct_mark_skip=lambda s, j: v_nul_direct(s, j) or v_mark_skip(s, j))
if __name__ == "__main__":
    rows = []
    for cf, rf in (("cases.tsv", "results.tsv"), ("round2.tsv", "results2.tsv")):
        cases = {l.split("\t")[0]: l.rstrip("\n").split("\t") for l in open(cf, encoding="utf-8") if l.strip()}
        for l in open(rf, encoding="utf-8-sig"):
            f = l.rstrip("\r\n").split("\t")
            if l.startswith("#") or len(f) < 2 or f[1].startswith("ERR"): continue
            k = cases[f[0]]
            if k[1] != "I": continue
            rows.append((cf[:5] + ":" + k[2], ("" if k[3] == "-" else k[3]), k[4] == "IgnoreCase", dec(k[5]), dec(k[6]), int(f[1])))
    orig = cm._stops
    for name, fn in V.items():
        cm._stops = fn
        wrong = Counter(r[0].split(":")[0] for r in rows if cm.index_of(r[3], r[4], r[1], r[2]) != r[5])
        print(f"{name:22s} round1 wrong {wrong['cases']:5d}   round2 wrong {wrong['round']:5d}   of {len(rows)}")
    cm._stops = orig
