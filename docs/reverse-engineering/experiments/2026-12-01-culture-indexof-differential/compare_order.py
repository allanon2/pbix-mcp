"""Compare pbix_mcp.m.culture_match.compare with .NET Framework's CompareInfo.Compare (run.ps1's kind C results).

Usage: python -B compare_order.py CASES.tsv RESULTS.tsv [--max N]
Prints a verdict line, a count per cause, then the exceptions only (id, culture, options, a, b, expected, ours, cause).
"""
from __future__ import annotations

import sys
from collections import Counter

from pbix_mcp.m import culture_match as cm


def dec(h: str) -> str:
    return "" if h == "-" else "".join(chr(int(x, 16)) for x in h.split())


def show(s: str) -> str:
    return "".join(c if 0x21 <= ord(c) < 0x7F else f"<{ord(c):04x}>" for c in s) or "''"


def cause(a: str, b: str) -> str:
    """The known causes of the residue (culture_match.compare's docstring)."""
    if "\u309f" in a + b:
        return "U+309F's one-unit key has 01 inside a level: weighed as one opaque weight"
    if any(c in "\u30fc\u309d\u309e\u30fd\u30fe\u3005" for c in a + b):
        return "runs of repeat / cho-on marks: Windows' resolution not ported"
    return "UNEXPLAINED"


def exceptions(cases_path: str, results_path: str) -> list[tuple]:
    cases = {}
    for ln in open(cases_path, encoding="utf-8"):
        if ln.strip():
            f = ln.rstrip("\n").split("\t")
            cases[f[0]] = f
    out = []
    for ln in open(results_path, encoding="utf-8"):
        f = ln.rstrip("\r\n").split("\t")
        if ln.startswith("#") or len(f) != 4:
            continue
        c = cases[f[0]]
        cul, ic = ("" if c[3] == "-" else c[3]), c[4] == "IgnoreCase"
        a, b = dec(c[5]), dec(c[6])
        exp, got = int(f[1]), cm.compare(a, b, cul, ic)
        if exp != got:
            out.append((f[0], c[3], c[4], c[5], c[6], exp, got, cause(a, b)))
    return out


def main() -> None:
    ex = exceptions(sys.argv[1], sys.argv[2])
    cap = int(sys.argv[sys.argv.index("--max") + 1]) if "--max" in sys.argv else 25
    n = sum(1 for ln in open(sys.argv[2], encoding="utf-8") if not ln.startswith("#") and ln.strip())
    print(f"VERDICT {'PASS' if not ex else 'FAIL'}: {n} cases, {len(ex)} exceptions")
    for c, k in Counter(e[7] for e in ex).most_common():
        print(f"CAUSE {c}: {k}")
    for e in ex[:cap]:
        print(e[0], e[1], e[2], show(dec(e[3])), show(dec(e[4])), e[5], e[6], e[7], sep="\t")


if __name__ == "__main__":
    main()
