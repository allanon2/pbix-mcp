"""Fit .NET Framework's decimal.Parse past 29 digits: a model of NumberToDecimal against measure2.tsv's P rows.
Prints a verdict and the mismatches."""
import sys
from decimal import Decimal

MAX = 2 ** 96 - 1


def model(s: str):
    """NumberToDecimal: digits (leading zeros skipped, at most 50 kept), accumulated while the next digit fits, then
    one rounding digit (half to even only when the 5 is followed by zeros for 20 digits or the end)."""
    whole, _, frac = s.partition(".")
    allds = whole + frac
    i = 0
    while i < len(allds) and allds[i] == "0":
        i += 1
    digits = allds[i:][:50]
    e = len(whole) - i                       # the decimal point's position relative to digits
    if not digits:
        return "0" if not frac else "0." + "0" * min(len(frac), 28) if False else Decimal("0").scaleb(-min(len(frac), 28))
    if e > 29:
        return None
    v, p = 0, 0
    while (e > 0 or (p < len(digits) and e > -28)) and v * 10 + (int(digits[p]) if p < len(digits) else 0) <= MAX \
            and (v < 0x19999999_99999999_99999999 or (v == 0x19999999_99999999_99999999 and (p >= len(digits) or digits[p] <= "5"))):
        v = v * 10 + (int(digits[p]) if p < len(digits) else 0)
        p += 1 if p < len(digits) else 0
        e -= 1
    if p < len(digits) and digits[p] >= "5":
        rnd = True
        if digits[p] == "5" and (int(digits[p - 1]) if p > 0 else 0) % 2 == 0:
            q, count = p + 1, 20
            while q < len(digits) and digits[q] == "0" and count:
                q += 1; count -= 1
            if q >= len(digits) or count == 0:
                rnd = False
        if rnd:
            v += 1
            if v > MAX:
                v = 0x19999999_99999999_9999999A; e += 1
    if e > 0:
        return None
    if e <= -29:
        return Decimal(0)
    return Decimal(f"{v}E{e}")


def main():
    bad = n = 0
    for ln in open(sys.argv[1], encoding="utf-8"):
        f = ln.rstrip("\r\n").split("\t")
        if f[0] != "P":
            continue
        n += 1
        got = model(f[1])
        got = "FAIL" if got is None else format(got, "f")
        if got != f[2]:
            bad += 1
            if bad <= 25:
                print("MISMATCH", f[1], "net", f[2], "ours", got)
    print(f"VERDICT {n - bad}/{n} match")


if __name__ == "__main__":
    main()
