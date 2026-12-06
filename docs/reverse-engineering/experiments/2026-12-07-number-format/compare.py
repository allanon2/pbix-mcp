"""#388: the fork's numfmt against .NET Framework 4.8's answers (run.ps1's results.tsv).

Prints only mismatches (the first 40, then counts by kind and format class) and a VERDICT line. Section D's rows
(a whole number as Int32 and as Double) also report the formats whose text the kind changes on .NET itself.
Usage: python gen_cases.py CASES; nuc_run.sh run.ps1 results.tsv RESULTS CASES; python compare.py CASES RESULTS
"""
from __future__ import annotations

from collections import Counter, defaultdict
from decimal import Decimal
import struct
import sys

from pbix_mcp.m import numfmt


def unhex(s: str) -> str:
    if s == "-":
        return ""
    return struct.pack(f"<{len(s) // 4}H", *(int(s[i:i + 4], 16) for i in range(0, len(s), 4))).decode(
        "utf-16-le", "surrogatepass")


def ours(kind: str, value: str, fmt: str, culture: str) -> str:
    nfi = numfmt.NUMBER_FORMAT_INFO[culture]
    try:
        if kind == "i":
            text = numfmt.format_int(int(value), fmt, nfi, numfmt.INT32_PRECISION)
        elif kind == "l":
            text = numfmt.format_int(int(value), fmt, nfi, numfmt.INT64_PRECISION)
        elif kind == "d":
            text = numfmt.format_double(struct.unpack("<d", struct.pack("<Q", int(value, 16)))[0], fmt, nfi)
        else:
            text = numfmt.format_decimal(Decimal(value), fmt, nfi)
    except numfmt.NetFormatError as e:
        return f"ERR:FormatException:{e}"
    return text


def fmt_class(fmt: str) -> str:
    ch, _ = numfmt.parse_format_specifier(numfmt._c_string(fmt))
    return f"std {numfmt._upper(ch)}" if ch else "custom"


def main(cases_path: str, results_path: str) -> int:
    total, bad, missing, pairs = run(cases_path, results_path)
    for i, kind, value, fmt, culture, got, want in bad[:40]:
        print(f"MISMATCH #{i} {kind} {value} fmt={fmt!r} culture={culture!r}: ours={got!r} net={want!r}")
    by = Counter((kind, fmt_class(fmt)) for _, kind, _, fmt, _, _, _ in bad)
    for (kind, cls), n in sorted(by.items()):
        print(f"  {n:6d} mismatches: kind {kind}, {cls}")
    kind_diff = sorted({fmt for (v, fmt, c), k in pairs.items() if len(k) == 2 and k["i"] != k["d"]})
    print(f"formats where .NET's Int32 and Double texts differ for one whole number: {kind_diff!r}")
    print(f"VERDICT {'PASS' if not bad and not missing else 'FAIL'}: {total - len(bad)} of {total} match, "
          f"{len(bad)} mismatches, {missing} without a result")
    return 0 if not bad and not missing else 1


def run(cases_path: str, results_path: str):
    """(cases compared, mismatches, cases without a result, section D's Int32/Double pairs)."""
    theirs: dict[str, str] = {}
    for line in open(results_path, encoding="utf-8-sig"):
        if line.strip():
            i, r = line.rstrip("\n").split("\t", 1)
            theirs[i] = r if r.startswith("ERR:") else unhex(r)
    total, bad, missing = 0, [], 0
    pairs: dict[tuple, dict] = defaultdict(dict)
    for line in open(cases_path, encoding="ascii"):
        i, kind, value, fhex, culture = line.rstrip("\n").split("\t")
        fmt = unhex(fhex)
        if i not in theirs:
            missing += 1
            continue
        total += 1
        want = theirs[i]
        got = ours(kind, value, fmt, culture)
        if got != want:
            bad.append((i, kind, value, fmt, culture, got, want))
        if kind in ("i", "d"):
            v = int(value) if kind == "i" else struct.unpack("<d", struct.pack("<Q", int(value, 16)))[0]
            pairs[(float(v), fmt, culture)][kind] = want
    return total, bad, missing, pairs


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2]))
