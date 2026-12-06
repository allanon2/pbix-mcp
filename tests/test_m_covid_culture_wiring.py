"""Comparer.FromCulture wired to the culture matcher (K30, K32; V6/V7 for Table.Distinct). Expected values are .NET
Framework's CompareInfo answers measured on Windows 10.0.26300 on 2026-12-01 (the differential behind
tests/test_m_covid_culture_match.py): a soft hyphen is ignorable, IgnoreCase keeps width, Ordinal sees every unit."""
import pytest

from pbix_mcp.m import MError, Refusal, evaluate

SHY = "#(00AD)"


@pytest.mark.parametrize("expr, expected", [
    (f'Text.Contains("a{SHY}b", "ab", Comparer.FromCulture("en-US"))', True),
    (f'Text.Contains("a{SHY}b", "ab", Comparer.Ordinal)', False),
    ('Text.Contains("xABy", "ab", Comparer.FromCulture("en-AU", true))', True),
    ('Text.Contains("xABy", "ab", Comparer.FromCulture("", false))', False),
    ('Text.Contains("#(FF21)", "a", Comparer.FromCulture("en-US", true))', False),      # width kept
    ('Text.Contains("abc", "", Comparer.FromCulture("en-US"))', True),
    ('Comparer.Equals(Comparer.FromCulture("en-US", true), "Abc", "aBC")', True),
    ('Comparer.Equals(Comparer.FromCulture("en-US"), "Abc", "aBC")', False),
    (f'Comparer.Equals(Comparer.FromCulture("en-US"), "ab", "a{SHY}b")', True),
    (f'Comparer.Equals(Comparer.Ordinal, "ab", "a{SHY}b")', False),
    ('Comparer.Equals(Comparer.FromCulture("en-US"), {"a", [x = "b"]}, {"a", [x = "B"]})', False),
    ('Comparer.Equals(Comparer.FromCulture("en-US", true), {"a", [x = "b"]}, {"A", [x = "B"]})', True),
])
def test_culture_text(expr, expected):
    assert evaluate(expr) is expected


def test_distinct_under_a_culture():
    t = evaluate('Table.Distinct(#table({"a", "n"}, {{"abc", 1}, {"ABC", 2}, {"abd", 3}, {"Abc", 4}}), '
                 '{"a", Comparer.FromCulture("en-US", true)})')
    assert [r[1] for r in t.rows] == [1, 3]


def test_unverified_culture_refused_at_use():
    assert evaluate('Comparer.FromCulture("fr-FR") is function') is True
    with pytest.raises(Refusal) as e:
        evaluate('Text.Contains("abc", "a", Comparer.FromCulture("fr-FR"))')
    assert e.value.message.startswith("Comparer.FromCulture's culture-sensitive comparison isn't supported yet")
