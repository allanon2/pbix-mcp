"""x3 comparer cases (C-N1, C-N3, C-S3) in run.ps1's kind C format: the reviewers' strings, then generated sets
around them. Usage: python -B gen_x3_cases.py OUT.tsv   (seeded)"""
import itertools
import random
import sys

rnd = random.Random(20261202)


def hx(s):
    b = s.encode("utf-16-le", "surrogatepass")
    return " ".join(f"{int.from_bytes(b[i:i+2], 'little'):04x}" for i in range(0, len(b), 2)) or "-"


rows = []


def add(cat, a, b, cultures=("-", "en-US"), opts=("None", "IgnoreCase")):
    for cul in cultures:
        for opt in opts:
            rows.append((cat, cul, opt, hx(a), hx(b)))


# 1. the reviewers' triples, every ordered pair
for t in [("Aé", "Aé", "aÉ", "aÉ"), ("x\x00Aé", "xAé", "Xaé"),
          ("‑ーa", "‑々a", "‑ーá")]:
    for a, b in itertools.permutations(t, 2):
        add("review", a, b)
# 2. ASCII case differences with marks after ASCII letters, precomposed letters, ignorables between
LET = "abcdexyz"
MARK = "̧́̈"
PRE = "éÉèüÜçÇåÅñ"
IGN = "\x00­‍\u0001-'"
for _ in range(1500):
    base = [rnd.choice(LET) for _ in range(rnd.randint(1, 5))]
    a, b = [], []
    for c in base:
        ca = c.upper() if rnd.random() < 0.3 else c
        cb = c.upper() if rnd.random() < 0.3 else c
        a.append(ca); b.append(cb)
        r = rnd.random()
        if r < 0.25:
            m = rnd.choice(MARK); a.append(m); b.append(m)
        elif r < 0.35:
            a.append(rnd.choice(MARK))
        elif r < 0.45:
            p = rnd.choice(PRE); a.append(p); b.append(rnd.choice([p, p.swapcase()]))
        elif r < 0.55:
            a.append(rnd.choice(IGN))
        elif r < 0.6:
            b.append(rnd.choice(IGN))
    add("casemix", "".join(a), "".join(b), cultures=("-",) if rnd.random() < 0.7 else ("en-US",))
# 3. punctuation before repeat / cho-on marks
PUN = ["‑", "-", "'", "\u0001", "­", ""]
REP = "ー々ゝヽゞヾ"
TAIL = ["a", "á", "A", "", "カ", "一"]
for _ in range(700):
    def one():
        return rnd.choice(PUN) + "".join(rnd.choice(REP) for _ in range(rnd.randint(1, 2))) + rnd.choice(TAIL)
    a = one(); b = one() if rnd.random() < 0.6 else a[:1] + rnd.choice(REP) + a[2:]
    add("punrep", a, b, cultures=("-",) if rnd.random() < 0.7 else ("en-US",))
# 4. punctuation past 65,535 primary weights (C-S3)
for n in (65534, 65535, 65536, 65537):
    add("long", "a" * n + "-", "a" * n + "-a"[:1] + "a", opts=("None",), cultures=("-",))
    add("long", "a" * n + "-" + "a", "a" * (n + 1) + "-", opts=("None",), cultures=("-",))
    add("long", "a" * n + "-", "b", opts=("None",), cultures=("en-US",))
with open(sys.argv[1], "w") as f:
    for i, r in enumerate(rows):
        f.write("\t".join((f"x{i}", "C") + r) + "\n")
print(len(rows), "cases")
