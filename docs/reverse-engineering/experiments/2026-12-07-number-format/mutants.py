"""#388: planted bugs in numfmt, each run through the differential; a mutant that matches every case names a rule the
cases don't reach. Usage: python mutants.py CASES RESULTS [IDS_OUT]
"""
from __future__ import annotations

import contextlib
from decimal import ROUND_HALF_EVEN, Decimal, localcontext
import io
import sys

import compare
from pbix_mcp.m import numfmt

orig = {name: getattr(numfmt, name) for name in dir(numfmt)}


def ecvt_even(value: float, precision: int):
    if value == 0:
        return "", 0
    with localcontext() as ctx:
        ctx.prec, ctx.rounding = precision, ROUND_HALF_EVEN
        r = +Decimal(abs(value))
    _, c, e = r.as_tuple()
    return "".join(map(str, c)).ljust(precision, "0"), len(c) + e


def round_gt5(number, pos):
    d = number.digits
    if 0 <= pos < len(d) and d[pos] == "5":
        number.digits = d[:pos] + "4" + d[pos + 1:]
    orig["round_number"](number, pos)


def exact_parse(number):
    if not number.digits:
        return -0.0 if number.sign else 0.0
    x = float(f"0.{number.digits}e{number.scale}")
    return -x if number.sign else x


def parse3(fmt):
    ch, n = orig["parse_format_specifier"](fmt)
    if not ch and len(fmt) == 4 and fmt[0].isalpha() and fmt[1:].isdigit():
        return fmt[0], int(fmt[1:])
    return ch, n


def first_section(fmt, section):
    return 0


def double_e15(value, fmt, nfi):
    ch, digits = numfmt.parse_format_specifier(numfmt._c_string(fmt))
    if ch and numfmt._upper(ch) == "E" and digits == 15 and value == value and abs(value) != float("inf"):
        n = numfmt._double_to_number(value, 15)
        return numfmt.number_to_string(n, ch, digits, nfi)
    return orig["format_double"](value, fmt, nfi)


def decimal_rounds(value, fmt, nfi):
    number = numfmt.decimal_to_number(value)
    ch, digits = numfmt.parse_format_specifier(numfmt._c_string(fmt))
    if ch:
        return numfmt.number_to_string(number, ch, digits, nfi, False)
    return numfmt.number_to_string_format(number, numfmt._c_string(fmt), nfi)


AU = dict(numfmt.NUMBER_FORMAT_INFO)
AU["en-AU"] = numfmt.NumberFormatInfo()

MUTANTS = {
    "ecvt rounds half to even": ("_ecvt", ecvt_even),
    "RoundNumber rounds a 5 down": ("round_number", round_gt5),
    "R checks with an exact parse": ("number_to_double", exact_parse),
    "a format letter takes 3 digits": ("parse_format_specifier", parse3),
    "sections ignored": ("_find_section", first_section),
    "E15 at 15 digits": ("format_double", double_e15),
    "decimal G rounds": ("format_decimal", decimal_rounds),
    "en-AU as en-US": ("NUMBER_FORMAT_INFO", AU),
}


def main(cases: str, results: str, ids_out: str = "") -> int:
    survivors, killing = [], set()
    total, bad, missing, _ = compare.run(cases, results)   # a mutant counts only against a complete, passing base
    if not total or bad or missing:
        print(f"VERDICT FAIL: the unmutated port doesn't pass ({total} cases, {len(bad)} differ, {missing} missing)")
        return 1
    for label, (name, repl) in MUTANTS.items():
        setattr(numfmt, name, repl)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = compare.main(cases, results)
            _, bad, _, _ = compare.run(cases, results)
        setattr(numfmt, name, orig[name])
        killing.update(b[0] for b in bad)
        verdict = [line for line in out.getvalue().splitlines() if line.startswith("VERDICT")][0]
        print(f"{'KILLED ' if code else 'SURVIVED'} {label}: {verdict}")
        if not code:
            survivors.append(label)
    if ids_out:
        with open(ids_out, "w") as f:
            f.write("\n".join(sorted(killing, key=int)) + "\n")
        print(f"{len(killing)} case ids that some mutant fails, in {ids_out}")
    print(f"VERDICT {'PASS' if not survivors else 'FAIL'}: {len(MUTANTS) - len(survivors)} of {len(MUTANTS)} "
          f"killed; survivors {survivors}")
    return 1 if survivors else 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:4]))
