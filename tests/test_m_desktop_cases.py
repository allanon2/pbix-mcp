"""Measured M probe cases (pivot-studio #105y, #105z: #371, #372): each case's M evaluated here, every cell against
Power BI Desktop 2.157's refresh. The cases are in tests/fixtures/desktop_cases.json, made by
scripts/gen_desktop_cases.py from pivot-studio's fixtures; no expected value comes from the code under test."""
import json
from pathlib import Path

import pytest

from pbix_mcp.m import CellError, MError, evaluate

CASES = json.loads((Path(__file__).parent / "fixtures" / "desktop_cases.json").read_text("utf-8"))


def _cell(v) -> list:
    try:
        v = v.get() if hasattr(v, "get") else v
    except MError as e:
        return ["error", f"{e.reason}: {e.message}"]
    if isinstance(v, CellError):                     # a table cell whose value is an error
        return ["error", f"{v.error.reason or ''}: {v.error.message or ''}"]
    if v is None:
        return ["null", ""]
    if isinstance(v, bool):
        return ["logical", "true" if v else "false"]
    if isinstance(v, str):
        return ["text", v]
    return ["number", v]


def _same(ours: list, desktop: list) -> bool:
    if ours[0] == desktop[0] == "number":
        a, b = ours[1], desktop[1]
        if isinstance(a, int) and isinstance(b, int):
            return a == b                   # exact beyond 2**53 (review of #105y)
        return float(a) == float(b)
    return ours == desktop


@pytest.mark.parametrize("name", sorted(CASES))
def test_case_as_desktop(name):
    case = CASES[name]
    t = evaluate(case["m"])
    ours = {}
    for row in t.rows:
        k = row[0].get() if hasattr(row[0], "get") else row[0]
        assert k not in ours, f"key {k!r} twice"    # a repeated key would hide a row (review of #105y)
        ours[k] = _cell(row[1])
    assert sorted(ours) == sorted(case["cells"])
    bad = {k: (ours[k], d) for k, d in case["cells"].items() if not _same(ours[k], d)}
    assert bad == {}, f"{len(bad)} of {len(case['cells'])} cells differ"
