"""Culture names as Power Query's engine resolves them (audit C5): .NET Framework's list, measured on Windows
10.0.26300 under .NET Framework (CLR v4.0.30319) on 2026-12-01 (CultureInfo.GetCultures(AllCultures), 915 names)."""
import pytest

from pbix_mcp.m import MError, evaluate
from pbix_mcp.m import cultures


@pytest.mark.parametrize("name, neutral", [
    ("", False), ("en", True), ("en-US", False), ("EN-au", False), ("fr-FR", False), ("zh-Hans", True),
    ("zh-CHS", True), ("sr-Latn-RS", False), ("de", True),
])
def test_known(name, neutral):
    assert cultures.known(name) is True
    assert cultures.neutral(name) is neutral


@pytest.mark.parametrize("name", ["xx-INVALID", "en-XX", "english", " en-US", "en_US"])
def test_unknown(name):
    assert cultures.known(name) is False
    assert cultures.neutral(name) is False


@pytest.mark.parametrize("name", ["xx-INVALID", "en_US"])
def test_from_culture_unknown_name(name):
    with pytest.raises(MError) as e:
        evaluate(f'Comparer.FromCulture("{name}")')
    assert (e.value.reason, e.value.message, e.value.detail) == (
        "DataFormat.Error", "The specified culture is not supported.", name)


def test_from_culture_known_names_build():
    # a neutral culture builds a comparer too: .NET makes a CompareInfo for it (no neutral-culture error here)
    assert evaluate('Comparer.FromCulture("en") is function') is True
    assert evaluate('Comparer.FromCulture("de-DE", true)(1, 2)') == -1


def test_ignore_case_converted_before_the_culture():
    with pytest.raises(MError) as e:
        evaluate('Comparer.FromCulture("xx-INVALID", 1)')
    assert e.value.message == "We cannot convert the value 1 to type Logical."


def test_module_imports_no_text_functions():
    import sys
    src = open(cultures.__file__).read()
    assert "from .text" not in src and "import text" not in src
