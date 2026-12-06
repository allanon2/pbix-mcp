"""Comparer.FromCulture's order of two texts (K32: CompareInfo.Compare) and the alternate sort names (C5). Expected
values are .NET Framework 4.8's answers on Windows 10.0.26300, measured 2026-12-01 (Compare signs from the ordering
differential, scratch order_results; the names from CultureInfo's constructor)."""
import pytest

from pbix_mcp.m import MError, Refusal, evaluate
from pbix_mcp.m import culture_match as cm


@pytest.mark.parametrize("a, b, expected", [
    ("Pjo", "pjO", 1),                       # all ASCII: the first case difference, as the sort key
    ("iUc", "IuC", -1),
    ("Dådå", "dåDå", -1),          # after a unit that isn't ASCII the comparison starts again
    ("tqaÑå", "tqAñå", 1),
    ("zÆ", "Zæ", 1),
    ("ßëBе", "ßËbе", -1),
    ("Xlßi", "xlßI", -1),
    ("カー", "カア", 1),     # cho-on after a kana: its vowel, then the kana level's 03 05
    ("佐々", "佐佐", -1),    # 々 after an ideograph: 05 hh
])
def test_compare(a, b, expected):
    assert cm.compare(a, b, "", False) == expected
    assert cm.compare(b, a, "en-US", False) == -expected


def test_comparer_from_culture_orders_text():
    assert evaluate('Comparer.FromCulture("en-US")("D#(00E5)d#(00E5)", "d#(00E5)D#(00E5)")') == -1
    assert evaluate('Comparer.FromCulture("en-AU", true)("ABC", "abc")') == 0
    assert evaluate('Comparer.FromCulture("")("co-op", "coop")') == 1


@pytest.mark.parametrize("name", ["de-DE_phoneb", "DE-de_PHONEB", "de-de-phoneb", "es-ES_tradnl", "x-IV_mathan",
                                  "zh-TW_radstr"])
def test_alternate_sorts_known(name):
    assert evaluate(f'Comparer.FromCulture("{name}") is function') is True


@pytest.mark.parametrize("name", ["ja-JP_unicod", "ko-KR_unicod", "zh-HK_stroke", "de-DE_nope", "de_phoneb",
                                  "en-US_phoneb", "x-iv", "iv"])
def test_unknown_sorts(name):
    with pytest.raises(MError) as e:
        evaluate(f'Comparer.FromCulture("{name}")')
    assert (e.value.reason, e.value.message) == ("DataFormat.Error", "The specified culture is not supported.")


def test_alternate_sort_text_refused_not_guessed():
    with pytest.raises(Refusal) as e:
        evaluate('Comparer.FromCulture("de-DE_phoneb")("a", "b")')
    assert e.value.message.startswith("Comparer.FromCulture's culture-sensitive comparison isn't supported yet")


@pytest.mark.parametrize("s, level, measured", [
    ("キー", 0, "220b2203"),          # キー: the cho-on weighs as キ's vowel イ
    ("a-", 4, "fffe8212"),                    # punctuation after one primary weight: FFFE
    ("œ-", 4, "fffd8212"),               # after two (œ expands): FFFD
    ("佐々", 0, "fdff3dbc053d"),
])
def test_levels_are_the_measured_keys(s, level, measured):
    # GetSortKey(s).KeyData on .NET Framework 4.8, Windows 10.0.26300 (the differentials' results)
    assert cm.sort_key(s, "", False)[level].hex() == measured
