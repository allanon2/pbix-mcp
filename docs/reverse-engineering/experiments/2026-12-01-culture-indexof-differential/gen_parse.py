"""Literal texts for .NET's decimal.Parse past 29 significant digits (x3 follow-up). Writes parse_cases.txt."""
import random
import sys

rnd = random.Random(20261203)
out = set()
heads = ["1", "2", "5", "7", "8", "9", "0", "79228162514264337593543950335", "7922816251426433759354395033",
         "12345678901234567890123456789", "99999999999999999999999999999"]
for _ in range(400):
    whole = rnd.choice(heads)
    if rnd.random() < 0.3:
        whole = "".join(rnd.choice("0123456789") for _ in range(rnd.randint(1, 29))).lstrip("0") or "0"
    nfrac = rnd.randint(0, 40)
    frac = "".join(rnd.choice("0123456789") for _ in range(nfrac))
    r = rnd.random()
    if r < 0.4 and nfrac > 2:      # ties and near-ties at a random place
        k = rnd.randint(1, nfrac - 1)
        tail = rnd.choice(["5" + "0" * (nfrac - k - 1), "5" + "0" * (nfrac - k - 2) + "1", "4" + "9" * (nfrac - k - 1),
                           "50" + "0" * max(0, nfrac - k - 2)])[: nfrac - k]
        frac = frac[:k] + tail
    s = whole + ("." + frac if frac else "")
    if len(s.replace(".", "").lstrip("0")) >= 29:
        out.add(s)
for n in range(28, 34):           # 1.(n zeros)5 style ties right at the 29th / 30th digit
    for d in "45":
        out.add("1." + "0" * n + d)
        out.add("1." + "0" * n + d + "1")
        out.add("9." + "9" * n + d)
        out.add("0." + "0" * (n - 28) + "1" * 29 + d)
for w in ["7922816251426433759354395033", "79228162514264337593543950335", "792281625142643375935439503"]:
    for t in [".4", ".5", ".50", ".51", ".6", ".45", ".55", ".05", ".15", ".25", ".35"]:
        out.add(w + t)
with open(sys.argv[1], "w") as f:
    f.write("\n".join(sorted(out)) + "\n")
print(len(out), "texts")
