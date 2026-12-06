"""Compare the NUC's offsets (results.tsv) with the port's. Prints a verdict and the exceptions, grouped."""
import collections, sys
sys.path.insert(0, sys.argv[1])
from pbix_mcp.m import zones as Z
from pbix_mcp.m.values import Refusal
bad = collections.defaultdict(list); n = 0; refused = 0
for line in open(sys.argv[2], encoding="utf-8-sig"):
    if not line.strip():
        continue
    zid, kind, t, want = line.rstrip("\n").split("\t"); t = int(t); n += 1
    z = Z.WindowsZone(zid)
    try:
        got = str(z.offset_of_wall(t) if kind == "W" else z.offset_of_utc(t))
    except Refusal:
        got = "REFUSED"; refused += 1
        if want.startswith("ERR:"):
            continue
    if got != want:
        bad[(zid, kind)].append((t, want, got))
print(f"{n} cases, {refused} refused, {sum(map(len, bad.values()))} mismatches in {len(bad)} zone/kinds")
for (zid, kind), xs in sorted(bad.items(), key=lambda kv: -len(kv[1]))[:25]:
    t, w, g = xs[0]
    print(f"  {zid} {kind}: {len(xs)}  e.g. {Z._date(t)} t={t} NUC {w} ours {g}")
print("VERDICT", "PASS" if n and not bad else "FAIL")
