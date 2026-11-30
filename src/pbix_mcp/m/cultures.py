"""The culture names .NET Framework knows, as Power Query's engine resolves them (audit C5).

A culture name becomes .NET Framework's ``CultureInfo`` for that name (the culture's stock data, never the user's
overrides); a name .NET doesn't know gives no culture, and using it raises ``DataFormat.Error`` "The specified culture
is not supported." with the name as the detail. ``""`` is the invariant culture. Names are matched ignoring case, as
.NET's lookup does. The list is .NET Framework's own (``_culture_data``, measured on Windows).

Not settled: names .NET's constructor takes without listing them among all cultures (alternate sort names such as
``de-DE_phoneb``) are taken as unknown here.
"""
from __future__ import annotations

from ._culture_data import CULTURES
from .values import MError

_BY_LOWER: dict[str, bool] = {name.lower(): neutral for name, neutral in CULTURES.items()}


def known(name: str) -> bool:
    """Whether .NET Framework knows the culture ``name`` (any case; ``""`` is the invariant culture)."""
    return name.lower() in _BY_LOWER


def neutral(name: str) -> bool:
    """Whether ``name`` is a neutral culture (a language without a region, such as ``en``); False when unknown."""
    return _BY_LOWER.get(name.lower(), False)


def unsupported(name: str) -> MError:
    """The error for a culture .NET doesn't know, raised where its CultureInfo is needed (C5)."""
    return MError("DataFormat.Error", "The specified culture is not supported.", name)
