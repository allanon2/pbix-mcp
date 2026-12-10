"""Copy measured M probe cases into tests/fixtures/desktop_cases.json for tests/test_m_desktop_cases.py.

Each input is one of pivot-studio's ``tools/oracle`` fixtures (pivot-studio ``python/tests/fixtures/m-desktop``):
a case's whole M expression, a two-column table ``k``/``v`` evaluated by Power BI Desktop's refresh, and Desktop's
answer for every ``v`` cell as ``[kind, text]`` (kind ``text``, ``number``, ``logical``, ``null`` or ``error``, an
error's text being ``Reason: message``). The output keeps the M, the cells and the provenance; nothing comes from
the code under test. Existing cases are kept unless named again. Usage:

    python scripts/gen_desktop_cases.py <fixture.json> [...]
"""
import argparse
import json
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "desktop_cases.json"


def _case(path: Path) -> tuple[str, dict]:
    fx = json.loads(path.read_text("utf-8"))
    d = fx["describe"]
    if not d["ok"]:
        raise SystemExit(f"{path.name}: Desktop didn't answer the case")
    names = {r[1]: r[2] for r in d["rows"] if r[0] == -1}
    if names != {0: "k", 1: "v"}:
        raise SystemExit(f"{path.name}: not a k/v case: {names}")
    keys = {r[0]: r[4] for r in d["rows"] if r[0] >= 0 and r[1] == 0}
    cells = {keys[r[0]]: [r[3], r[4]] for r in d["rows"] if r[0] >= 0 and r[1] == 1}
    if len(cells) != len(keys):
        raise SystemExit(f"{path.name}: a key without a value")
    return fx["case"], {"m": fx["m"], "cells": cells, "provenance": fx["provenance"]}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("fixtures", nargs="+", type=Path)
    a = ap.parse_args()
    out = json.loads(OUT.read_text("utf-8")) if OUT.exists() else {}
    for p in a.fixtures:
        name, case = _case(p)
        out[name] = case
        print(f"{name}: {len(case['cells'])} cells")
    OUT.write_text(json.dumps(dict(sorted(out.items())), indent=1, ensure_ascii=False) + "\n", "utf-8")
    print(f"wrote {OUT} ({len(out)} cases)")


if __name__ == "__main__":
    main()
