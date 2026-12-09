"""Expected values written as Python's datetime types, as M holds them since pivot-studio #407 (100 ns ticks).

``ticked(x)`` converts every Python datetime, time and timedelta inside ``x`` (lists, tuples, dicts, sets) with
``ticks.of_py`` and leaves every other value as it is, so a test may wrap any expected value in it."""
from __future__ import annotations

import datetime as dt
from typing import Any

from pbix_mcp.m.ticks import of_py


def ticked(x: Any) -> Any:
    if isinstance(x, (dt.datetime, dt.time, dt.timedelta)):
        return of_py(x)
    if isinstance(x, list):
        return [ticked(v) for v in x]
    if isinstance(x, tuple):
        return tuple(ticked(v) for v in x)
    if isinstance(x, dict):
        return {k: ticked(v) for k, v in x.items()}
    if isinstance(x, (set, frozenset)):
        return type(x)(ticked(v) for v in x)
    return x
