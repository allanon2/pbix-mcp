"""Comparer.OrdinalIgnoreCase's casing is Windows' (audit K31): .NET Framework upper-cases each UTF-16 unit by its own
table, which differs from Unicode's as Python ships it. Expected values are .NET Framework's own, measured on Windows
10.0.26300 (CLR v4.0.30319) on 2026-12-01 by scripts/nls/dump-casing.ps1 (char.ToUpperInvariant per unit, each pair
checked equal under StringComparer.OrdinalIgnoreCase)."""
import pytest

from pbix_mcp.m import evaluate
from pbix_mcp.m._casing_data import UPPER


def oic_equal(a: str, b: str) -> bool:
    return evaluate(f'Comparer.Equals(Comparer.OrdinalIgnoreCase, "{a}", "{b}")')


@pytest.mark.parametrize("unit, python_upper", [
    ("00B5", "039C"),   # micro sign: Unicode upper-cases it to Greek capital mu; Windows leaves it
    ("0131", "0049"),   # dotless i
    ("017F", "0053"),   # long s
    ("01C5", "01C4"),   # titlecase digraph Dz with caron
    ("03C2", "03A3"),   # final sigma
    ("0345", "0399"),   # combining ypogegrammeni
    ("10D0", "1C90"),   # Georgian an: Mkhedruli to Mtavruli is Unicode 11, not Windows'
    ("AB70", "13A0"),   # Cherokee small letter a
])
def test_units_windows_leaves_alone(unit, python_upper):
    assert oic_equal(f"#({unit})", f"#({python_upper})") is False
    assert evaluate(f'Text.Contains("#({python_upper})", "#({unit})", Comparer.OrdinalIgnoreCase)') is False
    assert evaluate(f'Comparer.OrdinalIgnoreCase("#({unit})", "#({unit})")') == 0


@pytest.mark.parametrize("lower, upper", [
    ("0061", "0041"), ("00E9", "00C9"), ("00FF", "0178"), ("01C6", "01C4"), ("03C3", "03A3"), ("1FB3", "1FBC"),
    ("0430", "0410"), ("FF41", "FF21"),
])
def test_units_windows_maps(lower, upper):
    assert oic_equal(f"#({lower})", f"#({upper})") is True
    assert evaluate(f'Text.Contains("x#({upper})y", "#({lower})", Comparer.OrdinalIgnoreCase)') is True
    assert evaluate(f'Comparer.OrdinalIgnoreCase("#({lower})", "#({upper})")') == 0


def test_order_is_by_the_upper_cased_units():
    # dotless i stays U+0131, above "I" (U+0049); a Unicode fold would call them equal
    assert evaluate('Comparer.OrdinalIgnoreCase("#(0131)", "I")') == 1
    # micro sign U+00B5 is below Greek capital mu U+039C
    assert evaluate('Comparer.OrdinalIgnoreCase("#(00B5)", "#(039C)")') == -1


def test_no_multi_unit_folds():
    assert evaluate('Text.Contains("STRASSE", "#(00DF)", Comparer.OrdinalIgnoreCase)') is False
    assert oic_equal("#(00DF)", "#(1E9E)") is False      # ß and ẞ: neither maps to the other


def test_table_is_the_measured_one():
    assert len(UPPER) == 973
    assert UPPER[0x61] == 0x41 and 0x131 not in UPPER and 0xDF not in UPPER and 0x1C5 not in UPPER
    assert all(0xD800 > k or k > 0xDFFF for k in UPPER)  # surrogates are compared as they are
