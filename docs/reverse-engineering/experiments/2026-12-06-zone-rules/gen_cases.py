"""Cases for the zone differential (#380): every zone; each rule's own year edges; W = GetUtcOffset of an unspecified wall time, U = of a UTC time.
Around each transition (+-0, 1 tick, 30 min, 1 h, 1 day) in sample years, year edges, and a seeded random sample."""
import random, sys
sys.path.insert(0, sys.argv[1])
from pbix_mcp.m._zone_rules_data import WINDOWS_ZONES
from pbix_mcp.m import zones as Z

H = 36_000_000_000
YEARS = [1, 2, 1600, 1899, 1900, 1950, 1970, 1987, 1999, 2000, 2004, 2006, 2007, 2008, 2009, 2011, 2014, 2016, 2020,
         2024, 2026, 2037, 2100, 9998, 9999]
rnd = random.Random(380)
out = []
for zid in sorted(WINDOWS_ZONES):
    z = Z.WindowsZone(zid)
    pts = set()
    for y in YEARS:
        pts.update((Z.ticks(y, 1, 1), Z.ticks(y, 12, 31, 23, 59, 59), Z.ticks(y, 7, 1)))
        for r in z._rules:
            if not r.start <= Z.ticks(y, 6, 30) <= r.end and not (r.start <= Z.ticks(y, 1, 1) <= r.end):
                continue
            for tt in (r.ts, r.te):
                try:
                    t = Z._transition_to_datetime(y, tt)
                except Exception:
                    continue
                for d in (0, 1, -1, H // 2, -H // 2, H, -H, 2 * H, -2 * H, 24 * H, -24 * H):
                    pts.add(t + d)
        for r in z._rules:
            for t in (r.start, r.end):
                for d in (0, -1, 24 * H, -24 * H):
                    pts.add(t + d)
    # every rule's own years, at the year edges as UTC and wall times see them (the marker rules' paths)
    base = z._base
    for r in z._rules:
        for y in {Z._year(r.start), Z._year(r.end), Z._year(r.end) + 1}:
            if not 1 <= y <= 9999:
                continue
            for edge in (Z.ticks(y, 1, 1), Z.ticks(y, 12, 31)):
                for shift in (0, base + r.base_delta, base + r.base_delta + r.delta, base + r.base_delta - r.delta):
                    for d in (0, 1, -1, H, -H):
                        pts.add(edge - shift + d)
    for _ in range(40):
        pts.add(rnd.randrange(0, Z._MAX_TICKS))
    for t in sorted(p for p in pts if 0 <= p <= Z._MAX_TICKS):
        out.append(f"{zid}\tW\t{t}")
        out.append(f"{zid}\tU\t{t}")
open(sys.argv[2], "w").write("\n".join(out) + "\n")
print(f"{len(out)} cases")
