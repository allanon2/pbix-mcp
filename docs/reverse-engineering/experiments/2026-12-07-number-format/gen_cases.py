"""#388's differential cases: Int32, Int64, Double and Decimal ToString(format, culture) on .NET Framework 4.8.

One row per case: id, kind (i Int32, l Int64, d Double as its IEEE bits in hex, m Decimal as invariant text), value,
the format as UTF-16 code units in hex (4 digits each), the culture name. Seeded: the same file every run.
Usage: python3 gen_cases.py OUT.tsv
"""
from __future__ import annotations

import random
import struct
import sys

CULTURES = ["", "en-US", "en-AU", "en"]
rng = random.Random(388)

LETTERS = "CDEFGNPRXcdefgnprxZBQ"
STANDARD = [""] + [f"{c}{p}" for c in LETTERS for p in ("", "0", "1", "2", "5", "10", "14", "15", "16", "17", "20", "99")]
STANDARD += ["G100", "D100", "E+5", "F-1", "N 2", " N2", "G\u0000x", "X\u00002", "N2\u0000", "R0", "r5"]
CUSTOM = [
    "0", "00000", "#", "##", "#.#", "0.0", "0.00", "#.##", "0.###", "#,0", "#,##0", "#,##0.00", "#,#", "#,,", "#,,,",
    "0,", "0,.0", "0.0,", ",0", "#,##0,", "#,##0,,", "0.00%", "0%", "%0", "0‰", "0.0‰", "0%%", "%",
    "0.0E0", "0.00E+00", "0.00e-00", "0E00", "#E0", "0.###E+000", "##0.0E0", "0E+0", "0e", "0E+", "0E-x", "E0", "e+0",
    "0.0;(0.0)", "0.0;(0.0);zero", "0;-0;", ";;", "0;;zero", ";(0)", "#;#;#", "0.00;", "0;0;0;0",
    "'lit'0", "\"q\"0.0\"x\"", "\\#0", "0\\%", "0'%'", "'unterminated", "\"0", "\\", "0\\", "abc", "x0y", "D0.00",
    "00.00.00", "0..0", ".0", "0.", ".", ",", "0.#0#", "#0.0#", "000,000", "0,0,0", "#,##0.00;(#,##0.00);'-'",
    "[0]", "0   0", "$#,##0.00", "0.00 €", "#.##%;-#.##%", "0E0%", "0.0E+0‰", "##,#.##,", "0.0000000000",
    "#####################0.00000000000000000000", "0.00000000000000000000000000000000",
]
FUZZ_ALPHABET = "0#.,%‰Ee+-;'\"\\ab 0#0.0"


def fuzz_format() -> str:
    return "".join(rng.choice(FUZZ_ALPHABET) for _ in range(rng.randint(1, 12)))


def d_bits(x: float) -> str:
    return format(struct.unpack("<Q", struct.pack("<d", x))[0], "016x")


def random_double() -> float:
    while True:
        kind = rng.random()
        if kind < 0.35:                                  # any finite bit pattern
            x = struct.unpack("<d", struct.pack("<Q", rng.getrandbits(64)))[0]
            if x == x and abs(x) != float("inf"):
                return x
        elif kind < 0.6:                                 # few decimal digits, a human number
            return round(rng.uniform(-1e6, 1e6), rng.randint(0, 6)) * 10 ** rng.randint(-8, 8)
        elif kind < 0.75:                                # whole
            return float(rng.randint(-10 ** rng.randint(1, 17), 10 ** rng.randint(1, 17)))
        elif kind < 0.9:                                 # x.5 at some digit: ties for the rounding
            return (rng.randint(0, 10 ** rng.randint(1, 16)) + 0.5) * 10 ** -rng.randint(0, 6)
        else:                                            # powers of two
            return (-1) ** rng.randint(0, 1) * 2.0 ** rng.randint(-1074, 1023)


SPECIAL_DOUBLES = [0.0, -0.0, 1.0, -1.0, 0.5, 0.125, 1 / 3, 2 / 3, 1e15, 999999999999999.0, 1e16, 1e-5, 1e-4,
                   123456789.123, 5e-324, 1.7976931348623157e308, 2.2250738585072014e-308, float("nan"), float("inf"),
                   float("-inf"), 100000000000000.5, 2.0 ** -22, 0.15, 2.5, 1.005, 1234.5678, -1234.5678, 0.1, 0.7,
                   9.995, 99.995, 0.045, 1e21, 1.2345678901234567e28, 123456789012345680.0, 0.000123, -0.000999,
                   4.35, 4.345, 1e-7, 9.999999999999999e22]
SPECIAL_INT32 = [0, 1, -1, 7, -7, 10, 100, 12345, -12345, 999999, 2 ** 31 - 1, -2 ** 31, 1000000000, -999999999]
SPECIAL_INT64 = [0, 1, -1, 255, -255, 2 ** 32, -2 ** 32, 2 ** 63 - 1, -2 ** 63, 2 ** 53 + 1, 10 ** 18, -10 ** 18 + 7]
SPECIAL_DECIMAL = ["0", "0.00", "-0.00", "1.50", "-1.5", "79228162514264337593543950335",
                   "-79228162514264337593543950335", "0.0000000000000000000000000001", "1234.5678", "-1234.5000",
                   "0.005", "0.015", "2.5", "999999999999999999.99", "100", "1E+3", "12345678901234567890.123456789"]


def random_decimal() -> str:
    digits = rng.randint(1, 29)
    n = rng.randint(0, 10 ** digits - 1)
    if n >= 79228162514264337593543950335:
        n //= 10
    scale = rng.randint(0, min(28, len(str(n)) + 3))
    text = str(n).rjust(scale + 1, "0")
    text = text[:-scale] + "." + text[-scale:] if scale else text
    return ("-" if rng.random() < 0.4 else "") + text


def enc(fmt: str) -> str:
    return "".join(format(u, "04x") for u in struct.unpack(f"<{len(fmt.encode('utf-16-le')) // 2}H",
                                                            fmt.encode("utf-16-le"))) or "-"


def main(out_path: str) -> None:
    rows: list[tuple[str, str, str, str]] = []

    def add(kind: str, value: str, fmt: str) -> None:
        rows.append((kind, value, enc(fmt), rng.choice(CULTURES)))

    # A: the digits themselves (_ecvt at 15 and 17, and R's NumberToDouble check)
    for _ in range(20000):
        x = random_double()
        for fmt in ("E14", "E16", "R"):
            add("d", d_bits(x), fmt)
    for x in SPECIAL_DOUBLES:
        for fmt in ("E14", "E16", "R", "r", "G", "G17"):
            add("d", d_bits(x), fmt)
    # B: standard formats on every kind
    doubles = SPECIAL_DOUBLES + [random_double() for _ in range(110)]
    int32s = SPECIAL_INT32 + [rng.randint(-2 ** 31, 2 ** 31 - 1) for _ in range(40)]
    int64s = SPECIAL_INT64 + [rng.randint(-2 ** 63, 2 ** 63 - 1) for _ in range(40)]
    decimals = SPECIAL_DECIMAL + [random_decimal() for _ in range(60)]
    for fmt in STANDARD:
        for x in doubles:
            add("d", d_bits(x), fmt)
        for v in int32s:
            add("i", str(v), fmt)
        for v in int64s:
            add("l", str(v), fmt)
        for t in decimals:
            add("m", t, fmt)
    # C: custom formats, fixed and fuzzed, on a sample of each kind
    customs = CUSTOM + [fuzz_format() for _ in range(1500)]
    for fmt in customs:
        for x in rng.sample(doubles, 8):
            add("d", d_bits(x), fmt)
        for v in rng.sample(int32s, 4):
            add("i", str(v), fmt)
        for v in rng.sample(int64s, 3):
            add("l", str(v), fmt)
        for t in rng.sample(decimals, 5):
            add("m", t, fmt)
    # D: a whole number as Int32 and as Double, every format (does the kind change the text?)
    wholes = [0, 1, -1, 5, -5, 42, 1000, -123456, 2 ** 31 - 1, -2 ** 31, 999999, 123456789]
    for fmt in STANDARD + CUSTOM:
        for v in wholes:
            culture = rng.choice(CULTURES)
            rows.append(("i", str(v), enc(fmt), culture))
            rows.append(("d", d_bits(float(v)), enc(fmt), culture))

    with open(out_path, "w", encoding="ascii", newline="\n") as f:
        for i, (kind, value, fmt, culture) in enumerate(rows):
            f.write(f"{i}\t{kind}\t{value}\t{fmt}\t{culture}\n")
    print(f"VERDICT ok: {len(rows)} cases in {out_path}")


if __name__ == "__main__":
    main(sys.argv[1])
