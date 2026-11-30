"""Audit K's rules left out of the first port: the comparers in full (V1-V7, Comparer.Equals), Table.ReplaceValue with
Replacer.ReplaceValue / Replacer.ReplaceText (K40-K47), rune mode (K17, K23, Text.PadStart) and Comparer.FromCulture's
culture check (C5, as far as the fork knows cultures). Expected values worked out by hand from the rules."""
import pytest

from pbix_mcp.m import CellError, MError, evaluate
from pbix_mcp.m.values import ANY, MType

EMOJI = "\U0001F600"
HIGH = "\ud83d"
T = '#table({"a", "b"}, {{"hello", 1}, {null, 2}})'
INVALID = "The processed text in argument 'text' contains an invalid unicode code point."


def err(expr: str, **kw) -> MError:
    with pytest.raises(MError) as e:
        evaluate(expr, **kw)
    return e.value


def sec(expr: str, flag: str = "true"):
    return evaluate(f"[CountSupplementaryCodePoints = {flag}] section Section1; shared Q = {expr};")["Q"]


def sec_err(expr: str) -> MError:
    with pytest.raises(MError) as e:
        sec(expr)
    return e.value


class TestStrictComparers:                                                      # V1-V4, V7
    def test_same_kind(self):
        assert evaluate("Comparer.Ordinal(1, 2)") == -1
        assert evaluate("Comparer.Ordinal(2, 1)") == 1
        assert evaluate("Comparer.Ordinal(1, 1.0)") == 0
        assert evaluate("Comparer.Ordinal(#nan, -#infinity)") == -1
        assert evaluate("Comparer.Ordinal(null, null)") == 0
        assert evaluate("Comparer.Ordinal(#date(2024, 1, 2), #date(2024, 1, 1))") == 1
        assert evaluate("Comparer.Ordinal(#datetimezone(2024, 1, 1, 10, 0, 0, 10, 0), "
                        "#datetimezone(2024, 1, 1, 0, 0, 0, 0, 0))") == 0
        assert evaluate("Comparer.Ordinal(false, true)") == -1
        assert evaluate('Comparer.Ordinal(Text.ToBinary("ab"), Text.ToBinary("a"))') == 1
        assert evaluate('Comparer.Ordinal("B", "a")') == -1
        assert evaluate('Comparer.OrdinalIgnoreCase("B", "a")') == 1

    @pytest.mark.parametrize("x, y, names", [("null", "1", "Null and Number"), ("1", '"a"', "Number and Text"),
                                             ("{1}", "{1}", "List and List"), ('"a"', "null", "Text and Null")])
    def test_kinds_differ(self, x, y, names):
        e = err(f"Comparer.Ordinal({x}, {y})")
        assert (e.reason, e.message) == ("Expression.Error", f"We cannot apply operator < to types {names}.")


class TestLaxCultureComparer:                                                   # V1, V2, V7
    def test_kind_order_and_text_refused(self):
        assert evaluate('Comparer.FromCulture("en-US")(1, "a")') == -1
        assert evaluate('Comparer.FromCulture("en-US")(null, 1)') == -1
        assert evaluate('Comparer.FromCulture("en-AU", true)(#date(2024, 1, 1), 5)') == -1
        assert err('Comparer.FromCulture("en-US")("a", "b")').message.startswith(
            "Comparer.FromCulture's culture-sensitive comparison isn't supported yet")
        assert err('Comparer.FromCulture("en-US")({1}, 1)').message == \
            "We cannot apply operator < to types List and Number."

    def test_culture_names(self):                                               # C5 (as far as known)
        assert evaluate('Comparer.FromCulture("") is function') is True
        assert evaluate('Comparer.FromCulture("EN-us") is function') is True
        assert err('Comparer.FromCulture("fr-FR")').message == \
            "Comparer.FromCulture: the culture 'fr-FR' isn't supported yet."


class TestComparerEquals:                                                       # V5, V7
    def test_equality_side(self):
        assert evaluate('Comparer.Equals(Comparer.OrdinalIgnoreCase, "a", "A")') is True
        assert evaluate('Comparer.Equals(Comparer.Ordinal, "a", "A")') is False
        assert evaluate('Comparer.Equals(Comparer.Ordinal, 1, "1")') is False
        assert evaluate("Comparer.Equals(Comparer.Ordinal, null, null)") is True
        assert evaluate('Comparer.Equals(Comparer.OrdinalIgnoreCase, {"a", [x = "b"]}, {"A", [x = "B"]})') is True
        assert evaluate("Comparer.Equals((x, y) => 0, 1, 2)") is True
        assert evaluate("Comparer.Equals((x, y) => 1, 1, 1)") is False
        assert err("Comparer.Equals(1, 1, 1)").message == "We cannot convert the value 1 to type Function."


class TestReplacerReplaceValue:                                                 # K41
    def test_values(self):
        assert evaluate('Replacer.ReplaceValue("a", "a", "b")') == "b"
        assert evaluate('Replacer.ReplaceValue(1, "1", 2)') == 1
        assert evaluate("Replacer.ReplaceValue(null, null, 0)") == 0


class TestTableReplaceValue:
    def test_replace_text(self):                                                # K42
        t = evaluate(f'Table.ReplaceValue({T}, "l", "L", Replacer.ReplaceText, {{"a"}})')
        assert t.rows == [["heLLo", 1], [None, 2]]
        assert t.types == [MType("text", True), ANY]

    def test_replace_text_on_numbers_fails_per_cell(self):                      # K47
        t = evaluate(f'Table.ReplaceValue({T}, "1", "x", Replacer.ReplaceText, {{"b"}})')
        assert isinstance(t.rows[0][1], CellError)
        assert t.rows[0][1].error.message == "We cannot convert the value 1 to type Text."
        assert t.rows[0][0] == "hello"

    def test_replace_value_and_its_type(self):                                  # K42, K44
        t = evaluate(f'Table.ReplaceValue({T}, 1, 10, Replacer.ReplaceValue, {{"b"}})')
        assert [r[1] for r in t.rows] == [10, 2]
        assert t.types[1] == ANY
        typed = f'Table.TransformColumnTypes({T}, {{{{"b", Int64.Type}}, {{"a", type text}}}})'
        assert evaluate(f'Table.ReplaceValue({typed}, 1, 10, Replacer.ReplaceValue, {{"b"}})').types[1] == \
            MType("number")
        assert evaluate(f'Table.ReplaceValue({typed}, 1, null, Replacer.ReplaceValue, {{"b"}})').types[1] == \
            MType("number", True, "Int64.Type")
        assert evaluate(f'Table.ReplaceValue({typed}, null, "x", Replacer.ReplaceValue, {{"a"}})').types[0] == \
            MType("text")
        assert evaluate(f'Table.ReplaceValue({typed}, null, 5, Replacer.ReplaceValue, {{"a"}})').types[0] == ANY

    def test_errors_at_the_call(self):                                          # K40, K43
        assert err(f'Table.ReplaceValue({T}, 1, 2, Replacer.ReplaceValue, {{"z"}})').message == \
            "The column 'z' of the table wasn't found."
        assert err(f'Table.ReplaceValue({T}, 1, 2, Replacer.ReplaceValue, {{"a", "a"}})').message == \
            "The field 'a' already exists in the record."
        assert err(f"Table.ReplaceValue({T}, 1, 2, Replacer.ReplaceValue, {{1}})").message == \
            "We cannot convert the value 1 to type Text."
        assert err('Table.ReplaceValue(1, 1, 2, Replacer.ReplaceValue, {"a"})').message == \
            "We cannot convert the value 1 to type Table."
        assert err(f'Table.ReplaceValue({T}, 1, 2, 1, {{"a"}})').message == \
            "We cannot convert the value 1 to type Function."
        assert err(f'Table.ReplaceValue({T}, 1, 2, Replacer.ReplaceValue, "a")').message == \
            'We cannot convert the value "a" to type List.'

    def test_an_error_cell_stays(self):                                         # K46
        t = evaluate(f'Table.ReplaceValue(Table.AddColumn({T}, "c", each error "boom"), 1, 2, '
                     f'Replacer.ReplaceValue, {{"c"}})')
        assert isinstance(t.rows[0][2], CellError) and t.rows[0][2].error.message == "boom"

    def test_functions_per_row(self):                                           # K45
        t = evaluate(f'Table.ReplaceValue({T}, each [b], 0, Replacer.ReplaceValue, {{"b"}})')
        assert [r[1] for r in t.rows] == [0, 0]
        t = evaluate(f'Table.ReplaceValue({T}, each error "x", 0, Replacer.ReplaceValue, {{"b"}})')
        assert [r[1] for r in t.rows] == [1, 2]
        t = evaluate(f'Table.ReplaceValue({T}, each "1", "x", Replacer.ReplaceText, {{"b"}})')
        assert [r[1] for r in t.rows] == [1, 2]                  # the failure is swallowed on this path
        t = evaluate(f'Table.ReplaceValue({T}, each "l", "L", Replacer.ReplaceText, {{"a"}})')
        assert [r[0] for r in t.rows] == ["heLLo", None]


class TestRuneMode:                                                             # K2, K17, K23
    def test_the_attribute_switches_mode(self):
        assert sec(f'Text.Start("{EMOJI}x", 1)') == EMOJI
        assert sec(f'Text.Start("{EMOJI}x", 1)', "false") == HIGH
        assert evaluate(f'Text.Start("{EMOJI}x", 1)', count_runes=True) == EMOJI
        assert evaluate(f'Text.Start("{EMOJI}x", 1)') == HIGH

    def test_start_invalid_code_points(self):                                   # K17
        assert sec(f'Text.Start("x{HIGH}", 1)') == "x"
        assert sec_err(f'Text.Start("{HIGH}x", 1)').message == INVALID
        assert sec_err(f'Text.Start("x{HIGH}", 5)').message == INVALID
        assert sec(f'Text.Start("{EMOJI}", 5)') == EMOJI

    def test_trim(self):                                                        # K23
        assert sec(f'Text.Trim("{EMOJI}a{EMOJI}", "{EMOJI}")') == "a"
        assert sec(f'Text.Trim("{EMOJI}a", {{"{EMOJI}", "b"}})') == "a"
        assert sec('Text.Trim("  a ", {})') == "a"
        assert sec_err('Text.Trim("a", "ab")').message == "The value isn't a single-character string."

    def test_pad_start(self):
        assert sec(f'Text.PadStart("{EMOJI}", 2, "0")') == "0" + EMOJI
        assert sec('Text.PadStart("ab", 1, "xy")') == "ab"         # no padding: the character isn't read
        assert sec(f'Text.PadStart("a", 3, "{EMOJI}")') == EMOJI + EMOJI + "a"
        assert sec('Text.PadStart("a", 3)') == "  a"
        assert sec_err(f'Text.PadStart("{HIGH}", 1)').message == INVALID
        assert sec_err('Text.PadStart("a", 3, "xy")').message == "The value isn't a single-character string."


class TestRuleEdges:
    def test_replace_value_uses_m_equality(self):                               # K41: kinds first, then values
        assert evaluate('Replacer.ReplaceValue(true, 1, "x")') is True
        assert evaluate('Replacer.ReplaceValue(1, true, "x")') == 1

    def test_type_union(self):                                                  # K44
        from pbix_mcp.m.text import type_union
        int64 = MType("number", facet="Int64.Type")
        assert type_union(int64, int64) == int64                    # equal types kept, facet and all
        assert type_union(MType("number"), int64) == MType("number")
        assert type_union(MType("null", True), MType("text")) == MType("text", True)
        assert type_union(MType("date"), MType("text")) == ANY
