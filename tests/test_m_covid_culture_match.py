"""pbix_mcp.m.culture_match: .NET Framework's culture-sensitive IndexOf and equality (pivot-studio #105, covid
batch, audit K32).

Every expected value below was measured on .NET Framework 4, Windows 10.0.26300, 2026-12-01 (Windows PowerShell 5.1,
.NET Framework 4.8.10008: CultureInfo.GetCultureInfo(c).CompareInfo.IndexOf / Compare, by
docs/reverse-engineering/experiments/2026-12-01-culture-indexof-differential/run.ps1) and copied from its results by a script, not computed by our code.
"""
from __future__ import annotations

import pytest

from pbix_mcp.m import culture_match as cm

# (rule, source, value, culture, ignore_case, .NET's IndexOf)
INDEX_OF = [
    ('ignorable value', 'abc', '\xad', '', False, 0),
    ('ignorable value', 'abc', '\ufeff', 'en-US', True, 0),
    ('ignorable lead', '\xadabc', 'a', '', False, 1),
    ('ignorable mid', 'a\xadbc', 'b', 'en-US', False, 2),
    ('ignorable in value', 'a\xadbc', 'a\xadb', '', False, 0),
    ('leading ignorables skipped', '\xad\u200b', '\u200b', '', False, 1),
    ('ZWSP weighs', 'abc', '\u200b', '', False, -1),
    ('ZWSP weighs', 'a\u200bb', 'ab', '', False, -1),
    ('control is punctuation', 'abc', '\x01', '', False, -1),
    ('control is punctuation', 'a\x01b', '\x01', '', True, 1),
    ('control is punctuation', 'a\x01b', 'ab', '', False, -1),
    ('NUL a unit', 'a\x00b', '\x00', '', False, 1),
    ('NUL a unit', 'a\x00b', 'ab', '', False, -1),
    ('NUL a unit', 'abc', '\x00', '', False, -1),
    ('BOM ignorable', '\ufeffab', 'ab', '', False, 1),
    ('empty source', '', '\xad', '', False, -1),
    ('empty both', '', '', '', False, 0),
    ('empty value', 'a', '', '', True, 0),
    ('empty source', '', 'a', '', False, -1),
    ('mark kept', 'é', 'e', '', False, -1),
    ('lone mark', 'é', '́', '', False, 1),
    ('lone mark', 'é', '́', '', False, -1),
    ('composed', 'é', 'é', '', False, 0),
    ('mark then letter', 'ée', '́e', '', False, 1),
    ('mark split', 'é̈', '́', '', False, -1),
    ('last mark', 'é̈', '̈', '', False, 2),
    ('orphan mark', '́e', 'e', '', False, 1),
    ('mark after', 'ex́', 'e', '', False, 0),
    ('expansion', 'straße', 'ss', '', False, 4),
    ('expansion', 'strasse', 'ß', '', False, 4),
    ('expansion whole', 'ß', 's', '', False, -1),
    ('capital sharp s', 'straße', 'ẞ', '', False, -1),
    ('capital sharp s', 'straße', 'ẞ', '', True, 4),
    ('expansion', 'æon', 'ae', 'en-US', False, 0),
    ('expansion, ignore case', 'straße', 'SS', '', True, 4),
    ('expansion whole', 'aæ', 'e', '', False, -1),
    ('ligature', 'ﬁne', 'fi', '', False, 0),
    ('ligature', 'ĳs', 'ij', '', False, 0),
    ('expansion', 'þ', 'th', '', False, 0),
    ('expansion', 'Ǆ', 'D', '', False, -1),
    ('width kept', 'ＡBC', 'A', '', False, -1),
    ('width kept', 'ＡBC', 'A', '', True, -1),
    ('width kept', 'ＡBC', 'ａ', '', True, 0),
    ('kana kept', 'アイ', 'あ', '', True, -1),
    ('width kept', 'ｱｲ', 'ア', '', True, -1),
    ('width kept', '1２', '2', '', True, -1),
    ('kana kept', 'ひらがな', 'ラガ', '', True, -1),
    ('cho-on', 'カー', 'ー', '', False, 1),
    ('cho-on', 'カー', '々', '', False, 1),
    ('CJK', '佐佐木', '佐佐', '', False, 0),
    ('case', 'Istanbul', 'i', '', True, 0),
    ('case', 'Istanbul', 'i', '', False, -1),
    ('dotted I', 'İstanbul', 'i', '', True, -1),
    ('dotless i', 'ıstanbul', 'I', '', True, -1),
    ('sigma', 'σοφος', 'Σ', '', True, 0),
    ('sigma', 'σοφος', 'ς', '', False, 4),
    ('titlecase', 'ǅungla', 'Ǆ', '', True, 0),
    ('titlecase', 'ǅungla', 'Ǆ', '', False, -1),
    ('case', 'Hello', 'ELLO', '', False, -1),
    ('case', 'Hello', 'ELLO', 'en-US', True, 1),
    ('Kelvin', 'K', 'k', '', True, 0),
    ('Kelvin', 'K', 'K', '', False, 0),
    ('word sort', 'co-op', 'coop', '', False, -1),
    ('word sort', 'coop', 'co-op', '', False, -1),
    ('word sort', 'co-op', '-op', '', False, 2),
    ('word sort', "it's", "'s", '', False, 2),
    ('word sort', 'co‑op', '-', '', False, -1),
    ('word sort', 'a-b-c', 'b-c', 'en-US', True, 2),
    ('punct width', 'a－b', 'a-b', '', False, -1),
    ('punct width', 'a-b', '－', 'en-AU', True, -1),
    ('surrogates', 'a\ud83d\ude00b', '\ud83d\ude00', '', False, 1),
    ('surrogates', 'a\ud800b', '\ud800', '', False, 1),
    ('surrogates', '\ud83d\ude00', '\ud83d', '', False, 0),
    ('Angstrom', 'Å', 'Å', '', False, 0),
    ('ignorable then mark', 'aハͅ\u200d́Χĳ', 'ハͅ', 'en-AU', False, 1),
    ('CJK', '一丁', '丁', '', False, 1),
    ('CJK', '一', '丁', '', False, -1),
    ('CJK ext A', '㐀㐁', '㐁', '', False, 1),
    ('jamo', 'ᄀᄁ', 'ᄁ', '', False, 1),
    ('jamo', 'ᆨ', 'ᆩ', '', True, -1),
    ('Hangul', '가각', '각', '', True, 1),
    ('cho-on in context', 'カーキ', 'ーキ', '', False, 1),
    ('repeat in context', 'カー', 'カゝ', '', True, -1),
    ('repeat in context', 'カヽ', 'カ', '', False, 0),
    ('word sort position', '-ab', 'a-b', '', False, -1),
    ('word sort position', 'ab-', 'a-b', '', True, -1),
    ('kana primary', 'カア', 'ア', '', False, 1),
    ('kana primary', 'アイ', 'カ', '', False, -1),
]


@pytest.mark.parametrize("rule,source,value,culture,ignore_case,expected", INDEX_OF,
                         ids=[f"{i}-{c[0]}" for i, c in enumerate(INDEX_OF)])
def test_index_of(rule, source, value, culture, ignore_case, expected):
    assert cm.index_of(source, value, culture, ignore_case) == expected


# (a, b, culture, ignore_case, .NET's Compare(a, b) == 0)
EQUALS = [
    ('straße', 'strasse', '', False, True),
    ('Æ', 'ae', '', False, False),
    ('Æ', 'ae', '', True, True),
    ('ẞ', 'ß', '', False, False),
    ('ẞ', 'ß', '', True, True),
    ('ẞ', 'SS', '', False, True),
    ('a\xadb', 'ab', '', False, True),
    ('ab', 'a\u200bb', '', False, False),
    ('', '\u200b\ufeff', '', False, False),
    ('co-op', 'coop', '', False, False),
    ('Ａ', 'A', '', True, False),
    ('ア', 'あ', '', True, False),
    ('σ', 'ς', '', True, True),
    ('σ', 'ς', '', False, False),
    ('ǅ', 'ǆ', '', True, True),
    ('ı', 'i', '', True, False),
    ('Hello', 'HELLO', '', True, True),
    ('Hello', 'HELLO', 'en-AU', False, False),
    ('K', 'k', '', True, True),
    ('\x00', '', '', False, True),
    ('\x01', '', '', False, False),
    ('‐', '-', '', False, False),
    ('é̈', 'ë́', '', False, True),
    ('é', 'É', '', False, False),
    ('é', 'É', '', True, True),
    ('佐々', '佐佐', '', False, False),
    ('カー', 'カア', '', False, False),
    ('a－b', 'a-b', 'en-US', False, False),
    ('Å', 'Å', 'en-US', False, True),
    ('þ', 'th', '', False, True),
    ('œ', 'oe', '', False, True),
    ('Ⅰ', 'I', '', True, False),
    ('\ud800', '\udc00', '', False, False),
    ('e', 'é', '', False, False),
    ('一', '丁', '', False, False),
    ('㐀', '㐁', '', False, False),
    ('ᄀ', 'ᄁ', '', False, False),
    ('ᆨ', 'ᆩ', '', True, False),
    ('가', '각', '', False, False),
    ('カー', 'カゝ', '', False, False),
    ('カ々', 'カゝ', '', False, False),
    ('カー', 'カヽ', '', False, False),
    ('ー', '々', '', False, True),
    ('ー', 'ゞ', '', True, True),
    ('ーカ', '々カ', '', False, True),
    ('アー', 'アア', '', False, False),
    ('ᄓ', 'ᄔ', '', False, False),
    ('ᅡ', 'ᅢ', '', False, False),
]


@pytest.mark.parametrize("a,b,culture,ignore_case,expected", EQUALS, ids=[str(i) for i in range(len(EQUALS))])
def test_equals_and_hash_key(a, b, culture, ignore_case, expected):
    assert cm.equals(a, b, culture, ignore_case) is expected
    assert cm.equals(b, a, culture, ignore_case) is expected
    assert (cm.hash_key(a, culture, ignore_case) == cm.hash_key(b, culture, ignore_case)) is expected


def test_hash_key_groups_as_equals():
    texts = [a for a, *_ in EQUALS] + [b for _, b, *_ in EQUALS]
    for ic in (False, True):
        groups: dict = {}
        for t in texts:
            groups.setdefault(cm.hash_key(t, "en-US", ic), []).append(t)
        for members in groups.values():
            assert all(cm.equals(members[0], m, "en-US", ic) for m in members)
        assert len({cm.hash_key(t, "", ic) for t in texts}) == len(groups)


def test_non_bmp_as_one_character():
    # a non-BMP character passed whole counts as its two UTF-16 units, as .NET's string holds it
    smile = "\U0001F600"
    assert cm.index_of("a" + smile + "b", "b", "", False) == 3
    assert cm.index_of("a" + smile + "b", smile, "", False) == 1
    assert cm.equals(smile, "\ud83d\ude00", "", False)


def test_cultures():
    # "" (invariant), en-US and en-AU, by name in any case, weigh alike; others are refused
    # .NET Framework's IndexOf("straße", "SS", IgnoreCase) is 4 (measured, INDEX_OF above); en-AU's per-unit sort
    # keys are the invariant culture's byte for byte (_sortkey_data), so the name in any case gives the same 4
    assert cm.index_of("stra\u00dfe", "SS", "EN-au", True) == 4
    assert cm.index_of("stra\u00dfe", "SS", "en-us", True) == 4
    assert cm.equals("a", "A", "en-us", True)
    for bad in ("tr-TR", "xx", None):
        with pytest.raises(ValueError):
            cm.index_of("a", "a", bad, False)
        with pytest.raises(ValueError):
            cm.hash_key("a", bad, False)
        with pytest.raises(ValueError):
            cm.equals("a", "b", bad, False)
