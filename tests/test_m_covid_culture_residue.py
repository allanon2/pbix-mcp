"""K32's known deltas, pinned (Ken, 2026-12-01: "pin and file"): every case where culture_match still differs from
.NET Framework 4.8 on Windows 10.0.26300, with .NET's measured answer as the expected value. Each is a strict xfail,
so a fix shows up as an XPASS failure: then drop the case from tests/fixtures/culture_residue.tsv (regenerate it with
the experiment's residue.py). Groups (the fixture's cause column):

- IndexOf, "NUL after a value ending in an ignorable" (24): "a" + NUL + "b" doesn't find "a" + U+00AD though it finds
  "a"; NUL's one-unit key equals U+00AD's and "a" + NUL has "a"'s key, so it's FindNLSString's search, not a weight.
- IndexOf, "FindNLSString: a unit weighing nothing that does not end a letter" (4): U+206A and the unassigned U+3040
  don't end a letter before a mark, while U+200D and U+202B, with the very same key, do.
- Compare, "runs of repeat / cho-on marks" (14 left of 178; #376 ported the rest): after punctuation, where the run
  repeats the punctuation's weight.
- IndexOf, "a value ending in units that weigh nothing, before NUL or a mark" (535, #376): round 1 measured that such a
  value isn't found before a NUL or a combining mark ("a" + NUL + "b" doesn't find "a" + U+00AD), uniform over the
  2,533 weightless units (every 50th of its 5,066 cases pinned); round 2's fresh points refuted each rule fitted to it
  (the experiment's variants.py: the best still misses 179), so it stays open (timeboxed, Ken 2026-12-10).
- Compare, "the halfwidth voiced mark U+FF9E among repeat marks" (4, #376 round 2).
"""
import os

import pytest

from pbix_mcp.m import culture_match as cm

FIXTURE = os.path.join(os.path.dirname(__file__), "fixtures", "culture_residue.tsv")


def dec(h: str) -> str:
    return "" if h == "-" else "".join(chr(int(x, 16)) for x in h.split())


def _cases():
    out = []
    with open(FIXTURE, encoding="utf-8") as f:
        for i, ln in enumerate(f):
            if ln.startswith("#") or not ln.strip():
                continue
            kind, culture, options, a, b, dotnet, cause = ln.rstrip("\n").split("\t")
            out.append(pytest.param(kind, "" if culture == "-" else culture, options == "IgnoreCase", dec(a), dec(b),
                                    int(dotnet), id=f"{kind}{i}", marks=pytest.mark.xfail(strict=True, reason=cause)))
    return out


CASES = _cases()


def test_counts():
    assert len(CASES) == 581          # 236 before #376, which fixed 194 and pinned 539 more
    assert sum(1 for c in CASES if c.values[0] == "I") == 563


@pytest.mark.parametrize("kind, culture, ignore_case, a, b, dotnet", CASES)
def test_residue(kind, culture, ignore_case, a, b, dotnet):
    ours = cm.index_of(a, b, culture, ignore_case) if kind == "I" else cm.compare(a, b, culture, ignore_case)
    assert ours == dotnet
