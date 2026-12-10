"""#376: every GetSortKey measured in round 1 (c3, c4), as tests/fixtures/culture_376_keys.tsv: text (hex units), key."""
import sys
if __name__ == "__main__":
    d = sys.argv[1]
    cases = {l.split("\t")[0]: l.rstrip("\n").split("\t") for l in open(f"{d}/cases.tsv", encoding="utf-8") if l.strip()}
    keys = {}
    for l in open(f"{d}/results.tsv", encoding="utf-8-sig"):
        f = l.rstrip("\r\n").split("\t")
        if l.startswith("#") or len(f) != 4: continue
        c = cases[f[0]]
        keys.setdefault(c[5], f[2]); keys.setdefault(c[6], f[3])
    with open("tests/fixtures/culture_376_keys.tsv", "w", encoding="utf-8") as out:
        out.write("# #376: CompareInfo.GetSortKey (invariant, None) on .NET Framework 4.8, Windows 10.0.26300, NUC "
                  "2026-12-10\n# text (UTF-16 units, hex)\tkey (hex)\n")
        for t in sorted(keys):
            out.write(f"{t}\t{keys[t]}\n")
    print(f"VERDICT {len(keys)} keys")
