"""#376: the fixtures from rounds 1 and 2. culture_376.tsv: every case the original culture_match got wrong and the
ported rules get right (a passing test); culture_residue.tsv: rewritten to the cases still differing, the old rows
kept with their causes, round 2's new ones under theirs. Verdict line at the end.
Usage: <fork python> -B build_fixtures.py R376_DIR ORIG_MODULE.py"""
import importlib.util, sys
from pbix_mcp.m import culture_match as new

def load(path):
    spec = importlib.util.spec_from_file_location("pbix_mcp.m._cm_orig", path)
    m = importlib.util.module_from_spec(spec); m.__package__ = "pbix_mcp.m"; spec.loader.exec_module(m); return m
def dec(h): return "" if h == "-" else "".join(chr(int(x, 16)) for x in h.split())
def ans(m, kind, cul, ic, a, b): return m.index_of(a, b, cul, ic) if kind == "I" else m.compare(a, b, cul, ic)

if __name__ == "__main__":
    d, old = sys.argv[1], load(sys.argv[2])
    fixed, still, seen = [], [], set()
    for cf, rf in (("cases.tsv", "results.tsv"), ("round2.tsv", "results2.tsv")):
        cases = {l.split("\t")[0]: l.rstrip("\n").split("\t") for l in open(f"{d}/{cf}", encoding="utf-8") if l.strip()}
        for l in open(f"{d}/{rf}", encoding="utf-8-sig"):
            f = l.rstrip("\r\n").split("\t")
            if l.startswith("#") or len(f) < 2 or f[1].startswith("ERR"): continue
            k = cases[f[0]]; kind, cul, opt = k[1], ("" if k[3] == "-" else k[3]), k[4]
            key = (kind, k[3], opt, k[5], k[6])
            if key in seen: continue
            seen.add(key)
            ic, a, b, net = opt == "IgnoreCase", dec(k[5]), dec(k[6]), int(f[1])
            o, n = ans(old, kind, cul, ic, a, b) == net, ans(new, kind, cul, ic, a, b) == net
            row = [kind, k[3], opt, k[5], k[6], str(net)]
            if n and not o: fixed.append(row)
            if not n and kind == "I" and cf == "cases.tsv":
                r1 = locals().setdefault("_r1", [0]); r1[0] += 1
                if r1[0] % 50 != 1:
                    continue        # round 1's IndexOf misses are one uniform rule: every 50th is pinned
            if not n:
                cause = ("IndexOf: a value ending in units that weigh nothing, before NUL or a mark (#376: no rule "
                         "fits both rounds)" if kind == "I" else
                         "Compare: the halfwidth voiced mark U+FF9E among repeat marks (#376 round 2)")
                still.append(row + [cause])
    res = "tests/fixtures/culture_residue.tsv"
    head, kept, dropped = [], [], 0
    for ln in open(res, encoding="utf-8"):
        if ln.startswith("#") or not ln.strip():
            head.append(ln); continue
        kind, cul, opt, a, b, net, cause = ln.rstrip("\n").split("\t")
        if ans(new, kind, "" if cul == "-" else cul, opt == "IgnoreCase", dec(a), dec(b)) == int(net):
            dropped += 1
        else:
            kept.append(ln)
    have = {tuple(l.split("\t")[:5]) for l in kept}
    add = [r for r in still if tuple(r[:5]) not in have]
    with open(res, "w", encoding="utf-8") as out:
        out.writelines(head); out.writelines(kept)
        out.writelines("\t".join(r) + "\n" for r in add)
    with open("tests/fixtures/culture_376.tsv", "w", encoding="utf-8") as out:
        out.write("# #376: cases culture_match got wrong before the ported rules and gets right now, .NET Framework 4.8"
                  " on Windows 10.0.26300\n# (NUC, 2026-12-10): docs/reverse-engineering/experiments/"
                  "2026-12-10-culture-376-marks\n# kind\tculture\toptions\tsource_or_a\tvalue_or_b\tdotnet\n")
        out.writelines("\t".join(r) + "\n" for r in fixed)
    print(f"VERDICT fixed {len(fixed)} -> culture_376.tsv; residue: {dropped} dropped, {len(kept)} kept, {len(add)} added")
