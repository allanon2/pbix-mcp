"""culture_match on Windows 10's own weights (K32): the per-unit sort keys .NET Framework gives on Windows 10.0.26300
(2026-12-01). Expected values are .NET Framework's answers from the differential's results (CompareInfo.Compare,
IndexOf), where the 2008 weight table answered otherwise."""
from pbix_mcp.m import culture_match as cm
from pbix_mcp.m._sortkey_data import IGNORE_CASE_DIFFERS


def test_reweighed_units():
    assert cm.equals("ϲ", "Ϲ", "", True) is True           # ϲ = Ϲ ignoring case (2008: apart)
    assert cm.equals("Ɔ", "ɔ", "", True) is True           # Ɔ = ɔ
    assert cm.equals("ƕ", "Ƕ", "en-US", True) is True      # ƕ = Ƕ
    assert cm.equals("ẞ", "SS", "", False) is True              # ẞ weighs as "SS"
    assert cm.equals("K", "K", "", False) is True               # Kelvin sign
    assert cm.equals("Å", "Å", "", False) is True          # Angstrom sign
    assert cm.equals("﻿" + "a", "a", "", False) is True         # U+FEFF weighs nothing


def test_newer_characters_weigh():
    assert cm.equals("Ͷ", "", "", False) is False               # 2008: unweighted
    assert cm.index_of("xͳy", "ͳ", "", False) == 1


def test_repeat_mark_adds_its_diacritic():
    assert cm.equals("カ々", "カゝ", "", False) is False
    assert cm.equals("々", "ゝ", "", False) is True


def test_ignore_case_table_applied():
    assert sum(b - a + 1 for a, b in IGNORE_CASE_DIFFERS) == 2740
    assert cm.equals("A", "a", "", True) is True and cm.equals("A", "a", "", False) is False
    assert cm.equals("Ａ", "A", "", True) is False               # width kept
