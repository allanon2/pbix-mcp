"""#376 round 2: per category, cases where the original culture_match and the candidate differ from .NET.
A regression is a case the original matched and the candidate doesn't. Prints counts and the regressions.
Usage: <fork python> -B analyze2.py CASES RESULTS ORIG_MODULE.py"""
import importlib.util
import sys
from collections import Counter

from pbix_mcp.m import culture_match as new


def load_orig(path):
    spec = importlib.util.spec_from_file_location("pbix_mcp.m._culture_match_orig", path)
    mod = importlib.util.module_from_spec(spec)
    mod.__package__ = "pbix_mcp.m"
    spec.loader.exec_module(mod)
    return mod


def dec(h):
    return "" if h == "-" else "".join(chr(int(x, 16)) for x in h.split())


def show(s):
    return "".join(c if 0x21 <= ord(c) < 0x7F or ord(c) > 0x3000 else f"<{ord(c):04x}>" for c in s) or "''"


def answer(m, kind, a, b, cul, ic):
    return m.index_of(a, b, cul, ic) if kind == "I" else m.compare(a, b, cul, ic)


if __name__ == "__main__":
    old = load_orig(sys.argv[3])
    cases = {l.split("\t")[0]: l.rstrip("\n").split("\t") for l in open(sys.argv[1], encoding="utf-8") if l.strip()}
    c, regress, err = Counter(), [], 0
    for l in open(sys.argv[2], encoding="utf-8-sig"):
        f = l.rstrip("\r\n").split("\t")
        if l.startswith("#") or len(f) < 2:
            continue
        if f[1].startswith("ERR"):
            err += 1
            continue
        k = cases[f[0]]
        kind, cat, cul, ic = k[1], k[2], ("" if k[3] == "-" else k[3]), k[4] == "IgnoreCase"
        a, b, net = dec(k[5]), dec(k[6]), int(f[1])
        o, n = answer(old, kind, a, b, cul, ic) == net, answer(new, kind, a, b, cul, ic) == net
        c[(cat, "total")] += 1
        c[(cat, "orig wrong")] += not o
        c[(cat, "cand wrong")] += not n
        if o and not n:
            regress.append((cat, kind, k[4], show(a), show(b), net, answer(new, kind, a, b, cul, ic)))
    cats = sorted({k[0] for k in c})
    print(f"{'category':22s} {'total':>7s} {'orig wrong':>11s} {'cand wrong':>11s}")
    for cat in cats:
        print(f"{cat:22s} {c[(cat, 'total')]:7d} {c[(cat, 'orig wrong')]:11d} {c[(cat, 'cand wrong')]:11d}")
    print(f"ERR answers: {err}; regressions: {len(regress)}")
    for r in regress:
        print("  REGRESS", r)
