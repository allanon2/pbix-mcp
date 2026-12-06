"""pbix_mcp.m.numfmt, .NET Framework 4.8's numeric formatting (pivot-studio #388), against the real API.

``fixtures/numfmt_net48.tsv`` holds .NET Framework 4.8's own answers, measured on Windows (x64, 2026-12-07) by
``docs/reverse-engineering/experiments/2026-12-07-number-format``: every 40th of its 188,454 cases and every case that
one of its eight planted bugs fails (10,671). None is computed by the code under test."""
from decimal import Decimal
from pathlib import Path
import struct

from pbix_mcp.m import numfmt

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests" / "fixtures" / "numfmt_net48.tsv"
NFI_DUMP = ROOT / "docs" / "reverse-engineering" / "experiments" / "2026-12-07-number-format" / "nfi.tsv"


def _unhex(s: str) -> str:
    if s == "-":
        return ""
    return struct.pack(f"<{len(s) // 4}H", *(int(s[i:i + 4], 16) for i in range(0, len(s), 4))).decode(
        "utf-16-le", "surrogatepass")


def _ours(kind: str, value: str, fmt: str, culture: str) -> str:
    nfi = numfmt.NUMBER_FORMAT_INFO[culture]
    try:
        if kind == "i":
            return numfmt.format_int(int(value), fmt, nfi, numfmt.INT32_PRECISION)
        if kind == "l":
            return numfmt.format_int(int(value), fmt, nfi, numfmt.INT64_PRECISION)
        if kind == "d":
            return numfmt.format_double(struct.unpack("<d", struct.pack("<Q", int(value, 16)))[0], fmt, nfi)
        return numfmt.format_decimal(Decimal(value), fmt, nfi)
    except numfmt.NetFormatError as e:
        return f"ERR:FormatException:{e}"


def test_every_case_as_net_framework_writes_it():
    rows = [line.rstrip("\n").split("\t") for line in FIXTURE.open(encoding="ascii") if not line.startswith("#")]
    assert len(rows) == 10671
    bad = []
    for kind, value, fhex, culture, want in rows:
        fmt = _unhex(fhex)
        want = want if want.startswith("ERR:") else _unhex(want)
        got = _ours(kind, value, fmt, culture)
        if got != want:
            bad.append((kind, value, fmt, culture, got, want))
    assert bad == [], f"{len(bad)} differ, first: {bad[:10]}"


def test_the_cultures_are_the_dumped_number_format_info():
    names = {"NegativeSign": "negative", "PositiveSign": "positive", "NumberDecimalSeparator": "number_decimal",
             "NumberGroupSeparator": "number_group", "NumberGroupSizes": "number_sizes",
             "NumberDecimalDigits": "number_decimals", "NumberNegativePattern": "number_negative_pattern",
             "CurrencySymbol": "currency", "CurrencyDecimalSeparator": "currency_decimal",
             "CurrencyGroupSeparator": "currency_group", "CurrencyGroupSizes": "currency_sizes",
             "CurrencyDecimalDigits": "currency_decimals", "CurrencyPositivePattern": "currency_positive_pattern",
             "CurrencyNegativePattern": "currency_negative_pattern", "PercentSymbol": "percent",
             "PerMilleSymbol": "per_mille", "PercentDecimalSeparator": "percent_decimal",
             "PercentGroupSeparator": "percent_group", "PercentGroupSizes": "percent_sizes",
             "PercentDecimalDigits": "percent_decimals", "PercentPositivePattern": "percent_positive_pattern",
             "PercentNegativePattern": "percent_negative_pattern", "NaNSymbol": "nan",
             "PositiveInfinitySymbol": "positive_infinity", "NegativeInfinitySymbol": "negative_infinity"}
    seen = 0
    for line in NFI_DUMP.open(encoding="utf-8-sig"):
        culture, prop, value = line.rstrip("\n").split("\t")
        if culture == "CLR":
            continue
        kind, text = value.split(":", 1)
        if kind == "s":
            want = "".join(chr(int(text[i + 2:i + 6], 16)) for i in range(0, len(text), 6))
        elif kind == "a":
            want = tuple(int(x) for x in text.split(","))
        else:
            want = int(text)
        assert getattr(numfmt.NUMBER_FORMAT_INFO[culture], names[prop]) == want, (culture, prop)
        seen += 1
    assert seen == 4 * 25


def test_decimal_from_double_as_net_framework_converts():
    # VarDecFromR8 on whole doubles in [2^63, 2^97), measured on Windows (2026-12-07): every case an exact 15-digit
    # rounding gets wrong, every 50th of the rest, and the first eight (2^63, 2^64, 7.92e28, past a decimal)
    path = ROOT / "tests" / "fixtures" / "decimal_from_double_net48.tsv"
    rows = [line.rstrip("\n").split("\t") for line in path.open(encoding="ascii") if not line.startswith("#")]
    assert len(rows) > 600
    bad = []
    for h, want in rows:
        d = numfmt.decimal_from_double(struct.unpack("<d", struct.pack("<Q", int(h, 16)))[0])
        got = "ERR:OverflowException" if d is None else str(int(d))
        if got != want:
            bad.append((h, got, want))
    assert bad == [], f"{len(bad)} differ, first: {bad[:10]}"


def test_a_callers_decimal_context_reaches_nothing():
    # second review (Sol): _ecvt used a copy of the caller's context, so a FloatOperation trap raised and a small
    # Emax overflowed; .NET's answer doesn't depend on the host's settings
    import decimal
    nfi = numfmt.NUMBER_FORMAT_INFO["en-US"]
    with decimal.localcontext() as ctx:
        ctx.traps[decimal.FloatOperation] = True
        ctx.Emax, ctx.Emin, ctx.prec = 99, -99, 3
        assert numfmt.format_double(0.125, "F2", nfi) == "0.13"
        assert numfmt.format_double(1e300, "R", nfi) == "1E+300"
        assert numfmt.format_double(5e-324, "R", nfi) == "4.94065645841247E-324"
