"""Cases for the culture Compare differential (pivot-studio #105, K32): pairs aimed at the ordering rules, in
run.ps1's format (kind C: CompareInfo.Compare and both sort keys).

Usage: python -B gen_order_cases.py OUT.tsv      (seeded: the same 9,382 cases each time)
Then:  ./nuc_run.sh OUT.tsv RESULTS.tsv; python -B compare_order.py OUT.tsv RESULTS.tsv
"""
import random, sys
rnd = random.Random(20261201)
def hx(s):
    b = s.encode("utf-16-le", "surrogatepass")
    return " ".join(f"{int.from_bytes(b[i:i+2], 'little'):04x}" for i in range(0, len(b), 2)) or "-"
LET = "abcdefghijklmnopqrstuvwxyzéèëçñøåæœßıİσςΣабвгдеё"
ALPHA = LET + LET.upper() + "0123456789-'–— .,_\u00ad\u200d\u0301\u0308\u0327ーゝヽ々あいかがアイカガｱｶﾞぁァ一二丁ａＡ①²ǅǆǄﬁ\u0001\u2011"
rows = []
def add(cat, a, b):
    for cul in ("-", "en-US"):
        for opt in ("None", "IgnoreCase"):
            if cul == "en-US" and rnd.random() < 0.7: continue
            rows.append((cat, cul, opt, hx(a), hx(b)))
for _ in range(500):      # one string, case flipped at two places
    w = "".join(rnd.choice(LET) for _ in range(rnd.randint(2, 6)))
    i, j = rnd.sample(range(len(w)), 2) if len(w) > 1 else (0, 0)
    a = list(w); b = list(w)
    a[i] = a[i].upper(); b[j] = b[j].upper()
    if rnd.random() < 0.4:
        k = rnd.randrange(len(w) + 1); ins = rnd.choice("\u200d\u00ad-ß'")
        a.insert(k, ins); b.insert(k, ins)
    add("case2", "".join(a), "".join(b))
for _ in range(2500):
    a = "".join(rnd.choice(ALPHA) for _ in range(rnd.randint(0, 5)))
    b = a if rnd.random() < 0.2 else "".join(rnd.choice(ALPHA) for _ in range(rnd.randint(0, 5)))
    if rnd.random() < 0.5 and a:
        b = list(a); b[rnd.randrange(len(b))] = rnd.choice(ALPHA); b = "".join(b)
    add("fuzz", a, b)
for _ in range(600):
    K = "あいかがアイカガｱｶﾞぁァーゝヽゞ々ゟ"
    a = "".join(rnd.choice(K) for _ in range(rnd.randint(1, 4))); b = "".join(rnd.choice(K) for _ in range(rnd.randint(1, 4)))
    add("kana", a, b)
with open(sys.argv[1], "w") as f:
    for i, r in enumerate(rows):
        f.write("\t".join((f"o{i}", "C") + r) + "\n")
print(len(rows), "cases")
