"""Audit K's rules left out of the first port: the comparers in full (V1-V7, Comparer.Equals), Table.ReplaceValue with
Replacer.ReplaceValue / Replacer.ReplaceText (K40-K47), rune mode (K17, K23, Text.PadStart) and Comparer.FromCulture's
culture check (C5, as far as the fork knows cultures). Expected values worked out by hand from the rules."""
import pytest

from pbix_mcp.m import CellError, MError, Refusal, evaluate
from pbix_mcp.m.values import ANY, MType

EMOJI = "\U0001F600"
HIGH = "\ud83d"
T = '#table({"a", "b"}, {{"hello", 1}, {null, 2}})'
INVALID = "The processed text in argument 'text' contains an invalid unicode code point."


def err(expr: str, **kw) -> MError:
    with pytest.raises(MError) as e:
        evaluate(expr, **kw)
    return e.value


def refusal(expr: str, **kw) -> Refusal:
    with pytest.raises(Refusal) as e:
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
        assert refusal('Comparer.FromCulture("fr-FR")("a", "b")').message.startswith(
            "Comparer.FromCulture's culture-sensitive comparison isn't supported yet")
        assert err('Comparer.FromCulture("en-US")({1}, 1)').message == \
            "We cannot apply operator < to types List and Number."

    def test_culture_names(self):                                               # C5 (as far as known)
        assert evaluate('Comparer.FromCulture("") is function') is True
        assert evaluate('Comparer.FromCulture("EN-us") is function') is True
        assert evaluate('Comparer.FromCulture("fr-FR") is function') is True        # C5: .NET knows it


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
        # Changed Type makes nullable Int64.Type and nullable text (HL24, measured 2026-12-02); K44's union sets the
        # nullability aside and puts it back: Int64 with number is number, made nullable; text with text is text,
        # the nullable side kept
        typed = f'Table.TransformColumnTypes({T}, {{{{"b", Int64.Type}}, {{"a", type text}}}})'
        assert evaluate(f'Table.ReplaceValue({typed}, 1, 10, Replacer.ReplaceValue, {{"b"}})').types[1] == \
            MType("number", True)
        assert evaluate(f'Table.ReplaceValue({typed}, 1, null, Replacer.ReplaceValue, {{"b"}})').types[1] == \
            MType("number", True, "Int64.Type")
        assert evaluate(f'Table.ReplaceValue({typed}, null, "x", Replacer.ReplaceValue, {{"a"}})').types[0] == \
            MType("text", True)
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


class TestReviewFixes:
    """The text area's review (2026-12-01): each expected value read from Power Query's code."""

    def test_library_functions_equal_themselves(self):
        # Library.cs binds each host-bound function once per host (1217 Text.Start, 1239 Text.Trim); function equality
        # is FunctionIdentity's (FunctionValue.cs 149-156), so a library function equals itself however it's reached
        from pbix_mcp.m.library import LIBRARY
        from pbix_mcp.m.values import Function
        bound = [n for n, v in LIBRARY.items() if callable(v) and not isinstance(v, (Function, MType))]
        assert {"Text.Start", "Text.Trim", "Text.PadStart", "Date.From", "DateTime.LocalNow"} <= set(bound)
        for name in bound:
            assert evaluate(f"{name} = {name}") is True, name
            assert evaluate(f"let f = {name}, g = {name} in f = g") is True, name
            assert evaluate(f"[CountSupplementaryCodePoints = true] section S; shared Q = {name} = {name};")["Q"] is True

    def test_text_joined_as_utf16(self):
        # Text.Combine appends to a StringBuilder (Library.cs 6044-6061) and & is String + String (TextValue.cs
        # 108-117): UTF-16 units, so a high and a low surrogate side by side are one character
        assert evaluate('Text.Combine({"#(D83D)", "#(DE00)"}) = "#(D83D)#(DE00)"') is True
        assert evaluate('Text.Combine({"#(D83D)", "#(DE00)"})') == EMOJI
        assert evaluate('Text.Combine({"a#(D83D)", null, "#(DE00)b"})') == "a" + EMOJI + "b"
        assert evaluate('Text.Combine({"#(D83D)", "#(D83D)"}, "#(DE00)")') == EMOJI + HIGH
        assert evaluate('"#(D83D)" & "#(DE00)"') == EMOJI
        assert evaluate('("x#(D83D)" & "#(DE00)") = "x" & "#(D83D)#(DE00)"') is True
        # Text.PadStart pads with PadLeft (Library.cs 5935): a low half after a high padding unit is one character
        assert evaluate('Text.PadStart("#(DE00)", 2, "#(D83D)")') == EMOJI

    def test_pad_start_character_error_detail(self):
        # legacy mode reads the character with AsCharacter (Library.cs 5935), whose error's detail is [Value = it]
        # (Value.cs 121-131)
        e = err('Text.PadStart("abc", 2, "xy")')
        assert (e.reason, e.message) == ("Expression.Error", "The value isn't a single-character string.")
        assert list(e.detail.fields) == ["Value"] and evaluate('"xy"') == _force(e.detail["Value"])

    def test_replace_value_slow_branch_error_order(self):
        # the slow branch checks its columns with Table.SelectColumns(…, MissingField.Error) (TableModuleSource,
        # Table.ReplaceValueSlow): names are read in order, each converted then looked up (TableValue.cs 1345-1375),
        # and only then is a name given twice found (KeysBuilder.Add, TableValue.cs 665-673)
        t = '#table({"a"}, {{1}})'
        assert err(f'Table.ReplaceValue({t}, each 1, 2, Replacer.ReplaceValue, {{"zz", "a", "a"}})').message == \
            "The column 'zz' of the table wasn't found."
        assert err(f'Table.ReplaceValue({t}, each 1, 2, Replacer.ReplaceValue, {{"zz", 1}})').message == \
            "The column 'zz' of the table wasn't found."
        assert err(f'Table.ReplaceValue({t}, each 1, 2, Replacer.ReplaceValue, {{1, "zz"}})').message == \
            "We cannot convert the value 1 to type Text."
        e = err(f'Table.ReplaceValue({t}, each 1, 2, Replacer.ReplaceValue, {{"a", "a", "zz"}})')
        assert e.message == "The column 'zz' of the table wasn't found."
        e = err(f'Table.ReplaceValue({t}, each 1, 2, Replacer.ReplaceValue, {{"a", "a"}})')
        assert e.message == "The field 'a' already exists in the record."
        # the fast branch (Table.TransformColumns) still finds the name given twice first (M29)
        assert err(f'Table.ReplaceValue({t}, 1, 2, Replacer.ReplaceValue, {{"zz", "a", "a"}})').message == \
            "The field 'a' already exists in the record."


def _force(v):
    from pbix_mcp.m.values import force
    return force(v.get() if hasattr(v, "get") else v)
