# #376: K32's residue, measured (2026-12-10)

pivot-studio #376: the cases `culture_match` still answered otherwise than .NET Framework 4.8 after K32
(`tests/fixtures/culture_residue.tsv`, 236 rows, four causes). Windows' NLS search and sort code isn't in Desktop's
tree (it's the OS's `FindNLSString` / `CompareStringEx`), so this area is measurement only. Timeboxed (Ken,
2026-12-10): one NUC round per cause, a second only to test the rules' predictions on fresh points, then stop and
record.

The oracle is Windows PowerShell 5.1 on the NUC (CLR 4.0.30319, Windows 10.0.26300): `run.ps1` answers
`CompareInfo.IndexOf`, and for `CompareInfo.Compare` it also writes both texts' `GetSortKey` bytes. `nuc_run.sh`
uploads, runs (hard limit 2,400 s) and fetches, in `measure\r376`.

## Round 1: one sweep per cause (21,991 cases)

`gen_round1.py` (c1, c2 over all 2,533 BMP units that weigh nothing; c3, c4 over ゟ and the marks in context).

| Cause | Measured | Rule |
|---|---|---|
| c1 IndexOf: NUL after a value ending in a weightless unit | `IndexOf("a\0b", "a"+W)` = −1 for every W | uniform; see round 2 |
| c2 IndexOf: a mark after trailing weightless units | `IndexOf("a"+W+U+0301+"b", "a"+W)` = −1 for every W | uniform; see round 2 |
| c3 Compare of ゟ (U+309F) | GetSortKey keeps ゟ's own key (03 3E 03 43, diacritic 27 27) | Compare weighs it as よ り, and a repeat mark after it repeats nothing (FF FF): 2,278 of 2,278 |
| c4 Compare of runs of ゝヽゞヾ々ー | `Compare` = the sign of the byte comparison of the two keys: 4,515 of 4,515 | a run repeats the unit before it; ゞ ヾ weigh diacritic 05 and 々 06; 03 once per run at the kana level; ー after an ideograph repeats it (05 hh) as 々 does; equal keys compare equal |

`analyze.py` groups c1/c2 per unit; `fit34.py` tests candidate rules on c3/c4; `keys.py` checks our `sort_key`
bytes against all 277 measured keys (all match after the port).

## Round 2: fresh points (55,854 cases)

`gen_round2.py` (seed 20261210): `f_idx` 6,000 random IndexOf over letters, weightless units, NUL and marks; `f_cmp`
5,000 random Compare over kana, the marks, ゟ, halfwidth kana, punctuation, latin, han; `f_punct` 5,880 runs of marks
after punctuation. Plus the K32 differential's three seeded sets again (`gen_cases.py`, `gen_cases.py --fresh`,
`gen_order_cases.py` of 2026-12-01), as the regression check. `analyze2.py` counts, per category, the cases the
original module (`git show 8416248:src/pbix_mcp/m/culture_match.py`) and the candidate get wrong, and lists every
regression.

| Category | Cases | Original wrong | Ported rules wrong |
|---|---|---|---|
| f_punct | 5,880 | 1,672 | 0 |
| f_cmp | 5,000 | 247 | 4 (all with the halfwidth voiced mark U+FF9E; one a regression) |
| oldC_kana | 1,540 | 32 | 0 |
| every other old category | 37,434 | 28 | 28 (the IndexOf residue) |
| f_idx | 6,000 | 434 | 434 (the IndexOf candidate reverted, below) |

**The Compare rules stand**: they predicted the fresh points. **The IndexOf rule didn't.** Round 1's candidate (a
value ending in weightless units can't end a match before a NUL or a mark, past the source's weightless units)
fixed round 1 and cut f_idx's misses from 434 to 175, but broke 47 IndexOf cases the original got right, e.g. `IndexOf("a" U+00AD NUL "b",
"a" U+00AD)` = 0 on Windows. `variants.py` tried five narrower forms over both rounds' 46,366 IndexOf cases; none
fits both (best: 0 wrong in round 1, 179 in round 2). Under the timebox it stops here; the candidate was:

```python
trailing = value[-1] != _NUL and not _weighs(value[-1])
...
if trailing and j < n and _stops(source, j):
    continue
...
def _stops(source, j):
    while j < len(source) and source[j] != _NUL and not _weighs(source[j]) and not _is_mark(source[j]):
        j += 1
    return j < len(source) and (source[j] == _NUL or _is_mark(source[j]))
```

## Equality and hashing (the outside review, 2026-12-10)

Desktop's text comparer is `StringComparer.Create(culture, ignoreCase)` (`_ValueComparer`'s string members): its
Equals is Compare = 0 and its hash is of GetSortKey. `eqcheck`: equal sort keys agree with Compare = 0 on all 27,667
measured pairs without ゟ (the older weights `_key` missed 1,279), so `equals` is now `compare == 0` and `hash_key` the
sort key. With ゟ, Compare says equal where the keys differ (20 pairs), so such texts are equal but hash apart, as on
Windows.

## What the tests hold

`build_fixtures.py` writes `tests/fixtures/culture_376.tsv` (3,353 cases the original got wrong and the port gets
right; `test_m_covid_culture_376.py`) and rewrites `culture_residue.tsv`: 194 rows dropped as fixed, 42 kept, 539
added (round 2's 434 IndexOf and 4 Compare misses; every 50th of round 1's 5,066 uniform IndexOf misses).
`build_keys.py` writes `culture_376_keys.tsv`, the 277 measured keys. To rerun: generate, `nuc_run.sh`, then the
analysers with the fork's Python (`-B`), from the fork's root.
