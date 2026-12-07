"""Generate src/pbix_mcp/dax/_varformat_data.py: the locale data DAX FORMAT reads through oleaut32's VarFormat
(pivot-studio #360). Input: the experiment's locales.tsv (docs/reverse-engineering/experiments/
2026-12-07-dax-format-cultures/locales.ps1 on Windows, every culture .NET Framework 4.8 lists: LocaleNameToLCID's
LCID, GetLocaleInfoEx's strings and VarFormat's own answers to probes.tsv). The generator checks its rules against
those answers for every culture (the named date and time formats, picture names, designators, separators, the number
and currency formats) and fails on any culture it would hold that they don't reproduce.

    python scripts/gen_varformat_data.py docs/reverse-engineering/experiments/2026-12-07-dax-format-cultures/locales.tsv.gz \
        docs/reverse-engineering/experiments/2026-12-07-dax-format-cultures/probes.tsv

The 0x1000 (Afar) answers in locales.tsv hold because the dump touched Afar ("aa", first in order) before any other
name without an LCID: VarFormat's 0x1000 data is the process's, and Desktop's process gave Afar in both sessions
measured (2026-12-06, 2026-12-07)."""
from __future__ import annotations

import gzip
import sys
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "src" / "pbix_mcp" / "dax" / "_varformat_data.py"
# GetLocaleInfoEx LCTYPEs held, in the record's order
FIELDS = {
    "short": "1f", "long": "20", "time": "1003", "am": "28", "pm": "29", "date_sep": "1d", "time_sep": "1e",
    "decimal": "e", "thousand": "f", "currency": "14", "curr_digits": "19", "curr_pos": "1b", "curr_neg": "1c",
}
DAYS = [format(0x2A + i, "x") for i in range(7)]          # SDAYNAME1..7: Monday..Sunday
ADAYS = [format(0x31 + i, "x") for i in range(7)]
MONTHS = [format(0x38 + i, "x") for i in range(12)]
AMONTHS = [format(0x44 + i, "x") for i in range(12)]
# VarFormat's Medium Date where it isn't dd-mmm-yy: oleaut32's own table (closed code), read off its answers.
# {dd} {d} {mm} {m} {mmm} (the locale's abbreviation less a trailing ".") {yy} {yyyy}
MEDIUM = {
    0x405: "{dd}.{mmm} {yyyy}",                                   # cs-CZ
    0x407: "{dd}. {mmm}. {yy}", 0x807: "{dd}. {mmm}. {yy}", 0xC07: "{dd}. {mmm}. {yy}",
    0x1007: "{dd}. {mmm}. {yy}", 0x1407: "{dd}. {mmm}. {yy}",      # de-*
    0x411: "{yy}-{mm}-{dd}", 0x804: "{yy}-{mm}-{dd}",              # ja-JP, zh-CN
    0x412: "{yy}년 {m}월 {d}일",                                     # ko-KR
    0x414: "{dd}.{mm}.{yyyy}", 0x814: "{dd}.{mm}.{yyyy}",          # nb-NO, nn-NO
    0x416: "{dd}/{mmm}/{yy}",                                     # pt-BR
    0x41D: "{dd}/{mm} {yyyy}", 0x81D: "{dd}/{mm} {yyyy}",          # sv-SE, sv-FI
}
AFAR = 0x1000


def load(locales: str, probes: str):
    # numbered by physical line, as locales.ps1 numbers them (it fails on a blank line, and so does this)
    probes_l = [l.rstrip("\n").split("\t") for l in open(probes, encoding="utf-8")]
    cult: dict = {}
    opener = gzip.open if locales.endswith(".gz") else open
    for line in opener(locales, "rt", encoding="utf-8"):
        c, lcid, key, val = line.rstrip("\n").split("\t")
        d = cult.setdefault(c, {"lcid": int(lcid, 16), "info": {}, "probe": {}})
        kind, k = key.split(":")
        text = None if val.startswith("ERR") else "" if val == "-" else bytes.fromhex(val).decode("utf-16-be")
        (d["info"] if kind == "info" else d["probe"])[k if kind == "info" else int(k)] = text
    return probes_l, cult


def record(info: dict) -> tuple:
    return (tuple(info[v] for v in FIELDS.values()), tuple(info[k] for k in DAYS), tuple(info[k] for k in ADAYS),
            tuple(info[k] for k in MONTHS), tuple(info[k] for k in AMONTHS))


def main() -> None:
    probes, cult = load(sys.argv[1], sys.argv[2])
    # the LCID's data: the first culture with that LCID whose strings Windows gives (names like zh-CHS have none)
    by_lcid: dict = {}
    for c in sorted(cult):
        d = cult[c]
        if d["lcid"] in (0, AFAR) or d["info"].get("20") is None:
            continue
        rec = record(d["info"])
        if d["lcid"] in by_lcid and by_lcid[d["lcid"]] != rec:
            sys.exit(f"FAIL: two cultures of LCID {d['lcid']:#x} differ ({c})")
        by_lcid.setdefault(d["lcid"], rec)
    by_lcid[AFAR] = record(cult["aa"]["info"])
    names = {c.lower(): d["lcid"] for c, d in cult.items() if d["lcid"] != AFAR and c}
    # self-check: every culture's VarFormat answers from the held data (the port's rules, written out again here)
    sys.path.insert(0, str(OUT.parent.parent.parent))
    held = {"LOCALES": by_lcid, "LCID_BY_NAME": names, "MEDIUM": MEDIUM}
    from pbix_mcp.dax import varformat as V                   # noqa: E402  (the port, reading `held`)
    bad = 0
    by_fmt: dict = {}
    for c, d in sorted(cult.items()):
        try:
            loc = V.resolve(c, held)
        except V.LocaleNameError:
            continue                    # LCID 0 (zh-CHS, zh-CHT): Desktop's error, no answers to check
        if loc is None:
            continue
        for i, (val, fmt) in enumerate(probes):
            want = d["probe"].get(i)
            if val.startswith("d:"):
                got = V.format_date(datetime.fromisoformat(val[2:]), fmt, loc)
            else:
                got = V.format_number(Decimal(val[2:]), fmt, loc)
            if got is not None and got != want:
                bad += 1
                by_fmt.setdefault(fmt, []).append((c, val, want, got))
    for fmt, rows in sorted(by_fmt.items(), key=lambda kv: -len(kv[1])):
        print(f"  {fmt!r:18} {len(rows):5} e.g. {rows[:3]}")
    if bad:
        sys.exit(f"FAIL: {bad} answers differ from VarFormat's")
    with open(OUT, "w", encoding="utf-8") as f:
        f.write('"""The locale data DAX FORMAT reads (oleaut32 VarFormat at LocaleNameToLCID\'s LCID; pivot-studio #360).\n\n'
                'Generated by scripts/gen_varformat_data.py from docs/reverse-engineering/experiments/\n'
                '2026-12-07-dax-format-cultures/locales.tsv.gz (GetLocaleInfoEx on Windows 10.0.26300, measured\n'
                '2026-12-07). Do not edit. A record: (fields, day names Monday..Sunday, abbreviated, month names,\n'
                f'abbreviated); fields: {", ".join(FIELDS)}."""\n\n')
        f.write("MEDIUM: dict[int, str] = {\n" + "".join(f"    {k:#x}: {v!r},\n" for k, v in sorted(MEDIUM.items())) + "}\n")
        f.write(f"# {len(names)} names with an LCID of their own (LCID 0: the host's locale, refused); any other is AFAR\n")
        f.write("LCID_BY_NAME: dict[str, int] = {\n" + "".join(f"    {k!r}: {v:#x},\n" for k, v in sorted(names.items())) + "}\n")
        f.write(f"# {len(by_lcid)} LCIDs\nLOCALES: dict[int, tuple] = {{\n")
        for k, v in sorted(by_lcid.items()):
            f.write(f"    {k:#x}: {v!r},\n")
        f.write("}\n")
    print(f"ok: {len(by_lcid)} LCIDs, {len(names)} names -> {OUT}")


if __name__ == "__main__":
    main()
