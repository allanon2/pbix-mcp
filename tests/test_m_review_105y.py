"""The outside review of #105's leftovers (pivot-studio #368, #371, #372, #378), each fix from Desktop 2.157's code."""
import math

import pytest

from pbix_mcp.m.evaluate import evaluate
from pbix_mcp.m.values import MError


def test_a_member_cannot_shadow_a_predefined_literal():
    """#date, #infinity and the other #-keywords are literals (DocumentReader.ReadLiteralExpression: a constant at
    parse time, LiteralValue.TryGetPredefinedIdentifier), never a name looked up, so a member named so can't hide
    them."""
    assert evaluate("Date.Year(#date(2020, 1, 2))", resolve=lambda n: 5, members=["#date"]) == 2020
    assert math.isinf(evaluate("#infinity", resolve=lambda n: 1, members=["#infinity"]))


def test_a_section_document_exports_its_own_members_under_its_name():
    """#sections is [<the section's name> = its members]; #shared starts with them (Linker.Link)."""
    doc = evaluate("section Sales; shared A = 1; shared B = #sections[Sales][A]; "
                   "shared C = Record.FieldNames(#sections[Sales]); shared D = #shared[A];")
    assert doc["B"] == 1
    assert doc["C"] == ["A", "B", "C", "D"]
    assert doc["D"] == 1
    doc = evaluate('section S; A = 1; shared B = Record.FieldNames(#sections[S]); shared C = Record.HasFields(#shared, "A");')
    assert doc["B"] == ["A", "B", "C"] and doc["C"] is False        # #shared: the shared members only


def _req(expr):
    return evaluate(f"Type.FunctionRequiredParameters(Value.Type({expr}))")


def test_a_returned_function_has_its_own_type_not_its_factory_signature():
    """Splitter.SplitByNothing() returns NothingSplitFunctionValue, NativeFunctionValue1("line"): function (line as
    any) as any; Comparer.FromCulture returns ComparerFunctionValue: function (x as any, y as any) as number."""
    assert _req("Splitter.SplitByNothing()") == 1
    assert evaluate("Record.FieldNames(Type.FunctionParameters(Value.Type(Splitter.SplitByNothing())))") == ["line"]
    assert evaluate("Type.FunctionReturn(Value.Type(Splitter.SplitByNothing())) = type any") is True
    assert _req('Comparer.FromCulture("en-US")') == 2
    assert evaluate('Record.FieldNames(Type.FunctionParameters(Value.Type(Comparer.FromCulture("en-US"))))') == ["x", "y"]
    assert evaluate('Type.FunctionReturn(Value.Type(Comparer.FromCulture("en-US"))) = type number') is True
    assert _req("Splitter.SplitByNothing") == 0          # the exports keep their measured signatures
    assert _req("Comparer.FromCulture") == 1


def test_field_or_default_converts_the_record_first():
    """NativeFunctionValue3.Invoke converts arg0, arg1, arg2 in turn: the record's error before the field's."""
    with pytest.raises(MError) as e:
        evaluate("Record.FieldOrDefault(1, 2)")
    assert "Record" in str(e.value) and "Text" not in str(e.value)
    assert evaluate('Record.FieldOrDefault(null, "a", 3)') == 3
    with pytest.raises(MError):
        evaluate("Record.FieldOrDefault(null, 2)")        # a null record still needs a text field
