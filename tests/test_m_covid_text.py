"""Text.Combine, Text.Start, Text.Trim, Text.Contains (with the Comparer.* values it accepts), Text.Replace and
Replacer.ReplaceText (pbix_mcp.m.text), and Text.PadStart's counting: Power Query's rules, rule by rule (audit K,
pivot-studio #105, covid batch). Text is counted in UTF-16 code units, as Power Query's default text mode does (K2):
an emoji is two units. Every expected value is worked out by hand from the rule, never from running the code."""
import pytest

from pbix_mcp.m import MError, evaluate

EMOJI = "\U0001F600"          # UTF-16: D83D DE00
HIGH, LOW = "\ud83d", "\ude00"


def err(expr: str) -> MError:
    with pytest.raises(MError) as e:
        evaluate(expr)
    return e.value


def msg(expr: str) -> str:
    return err(expr).message


TO_TEXT_1 = "We cannot convert the value 1 to type Text."
NULL_TO_TEXT = "We cannot convert the value null to type Text."
ONE_CHAR = "The value isn't a single-character string."


class TestCombine:
    def test_null_items_are_skipped_with_their_separator(self):                 # K7
        assert evaluate('Text.Combine({"a", null, "b"}, "-")') == "a-b"
        assert evaluate('Text.Combine({null, "a", null, "b", null}, "-")') == "a-b"
        assert evaluate('Text.Combine({null, "a"}, ", ")') == "a"
        assert evaluate('Text.Combine({"a", "b", "c"}, ", ")') == "a, b, c"

    def test_no_separator(self):                                                # K8
        assert evaluate('Text.Combine({"a", "b", "c"})') == "abc"
        assert evaluate('Text.Combine({"a", "b"}, null)') == "ab"
        assert evaluate('Text.Combine({"a", "b"}, "")') == "ab"

    def test_empty_gives_empty_text(self):                                      # K9
        assert evaluate("Text.Combine({})") == ""
        assert evaluate('Text.Combine({null, null}, "-")') == ""

    def test_the_list_is_not_nullable(self):                                    # K6
        assert msg("Text.Combine(null)") == "We cannot convert the value null to type List."
        assert msg('Text.Combine("ab")') == 'We cannot convert the value "ab" to type List.'
        assert msg('Text.Combine({"a"}, 1)') == TO_TEXT_1
        assert msg("Text.Combine({1}, 2)") == "We cannot convert the value 2 to type Text."   # converted first

    def test_a_non_text_item_is_a_cast_error(self):                             # K10
        assert msg('Text.Combine({1, "a"})') == TO_TEXT_1
        assert msg('Text.Combine({"a", 1}, "-")') == TO_TEXT_1
        assert msg('Text.Combine({"a", #date(2024, 1, 2)})') == \
            "We cannot convert the value #date(2024, 1, 2) to type Text."
        assert msg('Text.Combine({"a", {"b"}})') == "We cannot convert a value of type List to type Text."
        assert msg('Text.Combine({"a", error "boom"})') == "boom"


class TestStart:
    def test_counts(self):                                                      # K15
        assert evaluate('Text.Start("abc", 2)') == "ab"
        assert evaluate('Text.Start("abc", 0)') == ""
        assert evaluate('Text.Start("abc", 3)') == "abc"
        assert evaluate('Text.Start("abc", 10)') == "abc"

    def test_null_text_before_the_count_is_checked(self):                       # K14
        assert evaluate("Text.Start(null, -1)") is None
        assert evaluate("Text.Start(null, 2.5)") is None

    def test_arguments_converted_first(self):                                   # K13
        assert msg("Text.Start(null, null)") == "We cannot convert the value null to type Number."
        assert msg('Text.Start("abc", "1")') == 'We cannot convert the value "1" to type Number.'
        assert msg("Text.Start(5, 1)") == "We cannot convert the value 5 to type Text."

    def test_count_range(self):                                                 # K14
        e = err('Text.Start("abc", -1)')
        assert (e.reason, e.message, e.detail) == ("Expression.Error", "The 'count' argument is out of range.", -1)
        assert msg('Text.Start("abc", 1.5)') == "The number is out of range of a 32 bit integer value."
        assert msg('Text.Start("abc", 2147483648)') == "The number is out of range of a 32 bit integer value."

    def test_utf16_units(self):                                                 # K16
        assert evaluate(f'Text.Start("{EMOJI}x", 1)') == HIGH
        assert evaluate(f'Text.Start("{EMOJI}x", 2)') == EMOJI
        assert evaluate(f'Text.Start("x{EMOJI}", 2)') == "x" + HIGH
        assert evaluate(f'Text.Start("{EMOJI}", 2)') == EMOJI


WHITESPACE = ("\u0020\u00a0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a"
              "\u202f\u205f\u3000\u2028\u2029\t\n\u000b\u000c\r\u0085")


class TestTrim:
    def test_default_set(self):                                                 # K19
        assert len(WHITESPACE) == 25
        assert evaluate('Text.Trim("  a b  ")') == "a b"
        assert evaluate(f'Text.Trim("{WHITESPACE}a{WHITESPACE}")') == "a"
        assert evaluate('Text.Trim("\u3000\u0085a\u00a0")') == "a"
        assert evaluate('Text.Trim(" a ", null)') == "a"

    @pytest.mark.parametrize("text", ["\u200ba\ufeff", "\u001ca", "\u180ea", "\u001fa\u001d", EMOJI])
    def test_not_whitespace(self, text):                                        # K19
        assert evaluate(f'Text.Trim("{text}")') == text

    def test_null(self):                                                        # K18
        assert evaluate("Text.Trim(null, 5)") is None
        assert evaluate("Text.Trim(null)") is None
        assert msg("Text.Trim(5)") == "We cannot convert the value 5 to type Text."

    def test_one_character(self):                                               # K20
        assert evaluate('Text.Trim("xxaxx", "x")') == "a"
        assert evaluate('Text.Trim("Aaba", "a")') == "Aab"
        assert msg('Text.Trim("abcba", "ab")') == ONE_CHAR
        assert msg('Text.Trim("a", "")') == ONE_CHAR
        assert msg(f'Text.Trim("a", "{EMOJI}")') == ONE_CHAR        # two units

    def test_a_list(self):                                                      # K21
        assert evaluate('Text.Trim("abcba", {"a", "b"})') == "c"
        assert evaluate('Text.Trim("  a  ", {})') == "a"
        assert msg('Text.Trim("a", {"ab"})') == ONE_CHAR
        assert msg('Text.Trim("a", {1})') == TO_TEXT_1

    @pytest.mark.parametrize("trim", ["1", "true", "[x = 1]", "#date(2024, 1, 1)"])
    def test_anything_else(self, trim):                                         # K22
        e = err(f'Text.Trim("a", {trim})')
        assert (e.reason, e.message) == ("Expression.Error", "The argument value isn't valid.")

    def test_utf16_units(self):                                                 # K20, K2
        assert evaluate(f'Text.Trim(Text.Start("{EMOJI}", 1) & "a", Text.Start("{EMOJI}", 1))') == "a"
        assert evaluate(f'Text.Trim("{EMOJI}a{EMOJI}", Text.Start("{EMOJI}", 1))') == LOW + "a" + EMOJI


class TestContains:
    def test_ordinal(self):                                                     # K26, K27
        assert evaluate('Text.Contains("abc", "b")') is True
        assert evaluate('Text.Contains("abc", "B")') is False
        assert evaluate('Text.Contains("abc", "B", null)') is False
        assert evaluate('Text.Contains("abc", "x")') is False
        assert evaluate('Text.Contains("", "")') is True
        assert evaluate('Text.Contains("abc", "")') is True

    def test_null_text_first(self):                                             # K25
        assert evaluate("Text.Contains(null, null)") is None
        assert evaluate('Text.Contains(null, 1, "junk")') is None
        assert evaluate('Text.Contains(null, "a", Comparer.OrdinalIgnoreCase)') is None

    def test_conversions(self):                                                 # K26, K28
        assert msg('Text.Contains("abc", null)') == NULL_TO_TEXT
        assert msg('Text.Contains(1, "a")') == TO_TEXT_1
        assert msg('Text.Contains(1, null)') == TO_TEXT_1    # text first
        assert msg('Text.Contains("abc", 1)') == TO_TEXT_1
        assert msg('Text.Contains(1, "a", Comparer.Ordinal)') == TO_TEXT_1
        assert msg('Text.Contains("a", 1, Comparer.Ordinal)') == TO_TEXT_1
        assert msg('Text.Contains("abc", "a", 1)') == "We cannot convert the value 1 to type Function."

    def test_ordinal_comparers(self):                                           # K30
        assert evaluate('Text.Contains("abc", "B", Comparer.OrdinalIgnoreCase)') is True
        assert evaluate('Text.Contains("ABC", "b", Comparer.OrdinalIgnoreCase)') is True
        assert evaluate('Text.Contains("abc", "x", Comparer.OrdinalIgnoreCase)') is False
        assert evaluate('Text.Contains("abc", "B", Comparer.Ordinal)') is False
        assert evaluate('Text.Contains("abc", "b", Comparer.Ordinal)') is True
        assert evaluate('Text.Contains("abc", "", Comparer.OrdinalIgnoreCase)') is True
        assert evaluate('Text.Contains("abc", "B", Comparer.OrdinalIgnoreCase meta [a = 1])') is True

    def test_ignore_case_is_per_unit_upper_casing(self):                        # K31
        assert evaluate('Text.Contains("STRASSE", "ß", Comparer.OrdinalIgnoreCase)') is False
        assert evaluate('Text.Contains("straße", "SS", Comparer.OrdinalIgnoreCase)') is False
        assert evaluate('Text.Contains("STRAßE", "straße", Comparer.OrdinalIgnoreCase)') is True
        assert evaluate('Text.Contains("ﬁ", "fi", Comparer.OrdinalIgnoreCase)') is False
        assert evaluate('Text.Contains("ÉCOLE", "école", Comparer.OrdinalIgnoreCase)') is True
        # U+1FB3's full upper-casing is two characters; its simple one is U+1FBC (Windows' table agrees: K31, measured)
        assert evaluate('Text.Contains("\u1fbc", "\u1fb3", Comparer.OrdinalIgnoreCase)') is True

    @pytest.mark.parametrize("comparer", ["(x, y) => 0", "each 0", "List.Sum"])
    def test_other_functions_refused(self, comparer):                           # K29
        assert msg(f'Text.Contains("abc", "a", {comparer})') == \
            "The specified comparer does not support culture sensitive comparisons."

    def test_culture_comparer_refused_not_guessed(self):                        # K32 (unsupported)
        e = err('Text.Contains("abc", "a", Comparer.FromCulture("en-US", true))')
        assert e.message == ("Text.Contains with Comparer.FromCulture isn't supported yet: culture-sensitive "
                             "matching needs Windows' collation tables.")
        assert msg("Comparer.FromCulture(1)") == TO_TEXT_1
        assert msg('Comparer.FromCulture("en-US", 1)') == "We cannot convert the value 1 to type Logical."

    def test_lone_surrogates_searched_as_is(self):                              # K33
        assert evaluate(f'Text.Contains("{EMOJI}", Text.Start("{EMOJI}", 1))') is True
        assert evaluate(f'Text.Contains("{EMOJI}", Text.Start("{EMOJI}", 1), Comparer.OrdinalIgnoreCase)') is True


class TestComparerValues:
    def test_compare(self):
        assert evaluate('Comparer.Ordinal("a", "b")') == -1
        assert evaluate('Comparer.Ordinal("b", "a")') == 1
        assert evaluate('Comparer.Ordinal("a", "A")') == 1
        assert evaluate('Comparer.OrdinalIgnoreCase("a", "A")') == 0
        assert evaluate('Comparer.Ordinal("a", "a")') == 0
        # UTF-16 order: FF61 sorts after the emoji's D83D (code point order would say before)
        assert evaluate(f'Comparer.Ordinal("｡", "{EMOJI}")') == 1

    def test_other_kinds_refused_not_guessed(self):
        assert msg('Comparer.Ordinal(null, "a")') == "We cannot apply operator < to types Null and Text."   # V1


class TestReplace:
    def test_replace(self):                                                     # K37, K38
        assert evaluate('Text.Replace("abc", "", "x")') == "abc"
        assert evaluate('Text.Replace("aaa", "aa", "X")') == "Xa"
        assert evaluate('Text.Replace("hello", "l", "")') == "heo"
        assert evaluate('Text.Replace("abab", "ab", "b")') == "bb"
        assert evaluate('Text.Replace("aXa", "a", "aa")') == "aaXaa"
        assert evaluate('Replacer.ReplaceText("hEllo", "e", "E")') == "hEllo"
        assert evaluate(f'Text.Replace("{EMOJI}", Text.Start("{EMOJI}", 1), "x")') == "x" + LOW

    def test_the_same_function(self):                                           # K35
        assert evaluate("Replacer.ReplaceText = Text.Replace") is True

    def test_conversions_first(self):                                           # K36
        assert evaluate('Text.Replace(null, "a", "b")') is None
        assert msg('Replacer.ReplaceText(null, null, "x")') == NULL_TO_TEXT
        assert msg('Text.Replace(null, "a", null)') == NULL_TO_TEXT
        assert msg('Text.Replace(1, "a", "b")') == TO_TEXT_1


class TestPadStartUnits:
    def test_utf16_units(self):                                                 # K2 on D16
        assert evaluate(f'Text.PadStart("{EMOJI}", 2, "0")') == EMOJI
        assert evaluate(f'Text.PadStart("{EMOJI}", 3, "0")') == "0" + EMOJI
        assert msg(f'Text.PadStart("a", 3, "{EMOJI}")') == ONE_CHAR
