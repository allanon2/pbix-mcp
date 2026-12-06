"""#388: the fork suite's copy of the differential: every 40th case and every case some planted bug fails, with
.NET Framework 4.8's answer (UTF-16 hex, or ERR:<type>:<message>). Usage: python make_fixture.py CASES RESULTS IDS OUT
"""
from __future__ import annotations

import sys


def main(cases: str, results: str, ids_path: str, out: str) -> None:
    keep = {line.strip() for line in open(ids_path) if line.strip()}
    theirs = {}
    for line in open(results, encoding="utf-8-sig"):
        if line.strip():
            i, r = line.rstrip("\n").split("\t", 1)
            theirs[i] = r
    n = 0
    with open(out, "w", encoding="ascii", newline="\n") as f:
        f.write("# kind\tvalue\tformat (UTF-16 hex)\tculture\t.NET Framework 4.8 (UTF-16 hex or ERR)"
                " -- pivot-studio #388, docs/reverse-engineering/experiments/2026-12-07-number-format\n")
        for line in open(cases, encoding="ascii"):
            i, kind, value, fhex, culture = line.rstrip("\n").split("\t")
            if int(i) % 40 == 0 or i in keep:
                f.write(f"{kind}\t{value}\t{fhex}\t{culture}\t{theirs[i]}\n")
                n += 1
    print(f"VERDICT ok: {n} cases in {out}")


if __name__ == "__main__":
    main(*sys.argv[1:5])
