"""Compare pbix_mcp.m.culture_match with .NET Framework's answers (run.ps1's results).

Usage: python -B compare.py CASES.tsv RESULTS.tsv [--max N]
Prints a verdict line, a line per known cause with its exception count, then the exceptions only (case id, category,
culture, options, source, value, expected, ours, cause), grouped by category, at most N per category (default 25).
"""
from __future__ import annotations

import sys
from collections import defaultdict

from pbix_mcp.m import culture_match as cm


def dec(h: str) -> str:
    return "" if h == "-" else "".join(chr(int(x, 16)) for x in h.split())


def show(s: str) -> str:
    return "".join(c if 0x21 <= ord(c) < 0x7F else f"<{ord(c):04x}>" for c in s) or "''"


# Causes the remaining exceptions are put down to (culture_match's docstring): a unit the 2008 table leaves
# unweighted (a character newer than the table, or unassigned) that Windows 10 weighs; a unit whose 2008 weights Windows 10 has changed (each
# one shown by a measured pair: Compare equal where the table's weights differ); NUL after a value ending in a unit
# that weighs nothing.
IGNORABLE_CONFIRMED = {0x0000, 0x00AD, 0x200C, 0x200D, 0x200E, 0x200F, 0x202A, 0x202B, 0x202C, 0x202D, 0x202E, 0xFEFF}
REWEIGHED = {0x0186: "U+0186 = U+0254", 0x0254: "U+0186 = U+0254", 0x0195: "U+0195 = U+01F6",
             0x01F6: "U+0195 = U+01F6", 0x03F2: "U+03F2 = U+03F9", 0x03F9: "U+03F2 = U+03F9",
             0x0390: "U+0390 = U+0399 U+0308 U+0301", 0x309C: "U+309C not a mark", 0x1160: "U+1160 = U+1161"}


def cause(s: str, v: str) -> str:
    units = [ord(c) for c in s + v]
    newer = sorted({u for u in units if not cm._records(u) and u not in IGNORABLE_CONFIRMED})
    if newer:
        return "FindNLSString: a unit weighing nothing that does not end a letter: " + " ".join(f"U+{u:04X}" for u in newer[:3])
    changed = sorted({REWEIGHED[u] for u in units if u in REWEIGHED})
    if changed:
        return "Windows 10 reweighs: " + "; ".join(changed)
    if "\x00" in s and v and not cm._weighs(v[-1]):
        return "NUL after a value ending in an ignorable"
    return "UNEXPLAINED"


def main() -> None:
    cases_path, results_path = sys.argv[1], sys.argv[2]
    cap = int(sys.argv[sys.argv.index("--max") + 1]) if "--max" in sys.argv else 25
    res = {}
    header = []
    with open(results_path, encoding="utf-8") as f:
        for line in f:
            line = line.rstrip("\n")
            if line.startswith("#"):
                header.append(line)
                continue
            parts = line.split("\t")
            res[parts[0]] = parts[1:]
    total = 0
    bad = defaultdict(list)
    counts = defaultdict(int)
    with open(cases_path, encoding="utf-8") as f:
        for line in f:
            cid, kind, cat, cul, opt, sh, vh = line.rstrip("\n").split("\t")
            got = res.get(cid)
            if got is None or got[0].startswith("ERR"):
                bad["(no result)"].append((cid, cat, cul, opt, sh, vh, got, None))
                continue
            culture = "" if cul == "-" else cul
            ic = opt == "IgnoreCase"
            s, v = dec(sh), dec(vh)
            total += 1
            counts[cat] += 1
            try:
                if kind == "I":
                    expected = int(got[0])
                    ours = cm.index_of(s, v, culture, ic)
                else:
                    expected = int(got[0]) == 0
                    ours = cm.equals(s, v, culture, ic)
                    assert (cm.hash_key(s, culture, ic) == cm.hash_key(v, culture, ic)) == ours or s == v
            except Exception as e:  # noqa: BLE001 - a crash is an exception row
                ours = f"raised {type(e).__name__}: {e}"
            if ours != expected:
                bad[cat].append((cid, cat, cul, opt, show(s), show(v), expected, ours, cause(s, v)))
    n_bad = sum(len(x) for x in bad.values())
    verdict = "PASS" if n_bad == 0 else "FAIL"
    print(f"VERDICT {verdict}: {total} cases, {n_bad} exceptions "
          f"({', '.join(f'{k} {len(v)}/{counts.get(k, 0)}' for k, v in sorted(bad.items()))})")
    by_cause = defaultdict(int)
    for rows in bad.values():
        for row in rows:
            by_cause[row[-1].split(":")[0]] += 1
    for c, k in sorted(by_cause.items()):
        print(f"CAUSE {c}: {k}")
    for h in header:
        print(h)
    for cat in sorted(bad):
        print(f"\n## {cat}: {len(bad[cat])}")
        print("id\tculture\topt\tsource\tvalue\texpected\tours\tcause")
        for row in bad[cat][:cap]:
            cid, _cat, cul, opt, s, v, e, o, why = row
            print(f"{cid}\t{cul}\t{opt}\t{s}\t{v}\t{e}\t{o}\t{why}")


if __name__ == "__main__":
    main()
