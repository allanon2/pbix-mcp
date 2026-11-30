"""The culture names .NET Framework knows, as Power Query's engine resolves them (audit C5).

A culture name becomes .NET Framework's ``CultureInfo`` for that name (the culture's stock data, never the user's
overrides); a name .NET doesn't know gives no culture, and using it raises ``DataFormat.Error`` "The specified culture
is not supported." with the name as the detail. ``""`` is the invariant culture. Names are matched ignoring case, as
.NET's lookup does. The list is .NET Framework's own (``_culture_data``, measured on Windows).

Alternate sort names (``de-DE_phoneb``) aren't among all cultures, but .NET's constructor takes them: measured on
Windows 10.0.26300 under .NET Framework 4.8 (2026-12-01), the ones whose culture has a real English name, which
Power Query's "Unknown " check lets through, are ``ALTERNATE_SORTS`` (any case; ``de-de-phoneb`` with a hyphen too).
``ja-JP_unicod``, ``ko-KR_unicod``, ``zh-HK_stroke`` and made-up suffixes give "Unknown Locale (…)": unsupported.
"""
from __future__ import annotations

from ._culture_data import CULTURES
from .values import MError

_BY_LOWER: dict[str, bool] = {name.lower(): neutral for name, neutral in CULTURES.items()}

ALTERNATE_SORTS = frozenset(n.lower() for n in (
    "de-DE_phoneb", "de-de-phoneb", "es-ES_tradnl", "hu-HU_technl", "ka-GE_modern", "zh-CN_stroke", "zh-SG_stroke",
    "zh-TW_pronun", "zh-HK_radstr", "zh-MO_radstr", "zh-MO_stroke", "zh-TW_radstr", "ja-JP_radstr", "x-IV_mathan"))


def known(name: str) -> bool:
    """Whether .NET Framework knows the culture ``name`` (any case; ``""`` is the invariant culture)."""
    return name.lower() in _BY_LOWER or name.lower() in ALTERNATE_SORTS


def canonical(name: str) -> str:
    """``name`` in .NET's own spelling (``EN-us`` is ``en-US``); an alternate sort name as given."""
    low = name.lower()
    return next((n for n in CULTURES if n.lower() == low), name)


def neutral(name: str) -> bool:
    """Whether ``name`` is a neutral culture (a language without a region, such as ``en``); False when unknown."""
    return _BY_LOWER.get(name.lower(), False)


def unsupported(name: str) -> MError:
    """The error for a culture .NET doesn't know, raised where its CultureInfo is needed (C5)."""
    return MError("DataFormat.Error", "The specified culture is not supported.", name)
