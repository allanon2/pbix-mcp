"""#390: Record.FieldValues, ToList, HasFields, Text.Split, Type.RecordFields, IsOpenRecord, FunctionParameters,
FunctionRequiredParameters, IsNullable, Value.Is, Value.RemoveMetadata, Guid.Type, function types' nullable
optionals and an M function's own type, and the union of two function types, rule by rule
(audit-m-records-types.md RT1-RT23; audit-m-types.md TY27; read from Desktop 2.157's engine code)."""
import pytest

from pbix_mcp.m import MError, Refusal, evaluate
from pbix_mcp.m.values import CellError


def message(m: str) -> str:
    with pytest.raises(MError) as e:
        evaluate(m)
    return e.value.message


def refusal_message(m: str) -> str:
    with pytest.raises(Refusal) as e:
        evaluate(m)
    return e.value.message


# --- RT3-RT5: Record.FieldValues, Record.ToList ---------------------------------------------------------------------

@pytest.mark.parametrize("fn", ["Record.FieldValues", "Record.ToList"])
def test_field_values(fn):
    assert evaluate(f"{fn}([b = 2, a = 1])") == [2, 1]
    assert evaluate(f"{fn}([])") == []
    assert evaluate(f'List.Count({fn}([a = 1, b = error "x"]))') == 2
    assert evaluate(f'try {fn}([a = 1, b = error "x"]){{1}} otherwise "e"') == "e"
    assert evaluate(f"Value.Type({fn}([a = 1])) = type list") is True
    assert message(f"{fn}({{1}})") == "We cannot convert a value of type List to type Record."


# --- RT6: Record.HasFields ----------------------------------------------------------------------------------------

@pytest.mark.parametrize("fields, expected", [
    ('"a"', True), ('"A"', False), ('{"a", "b"}', True), ('{"a", "z"}', False), ("{}", True), ('""', False),
])
def test_has_fields(fields, expected):
    assert evaluate(f"Record.HasFields([a = 1, b = 2], {fields})") is expected


@pytest.mark.parametrize("fields, text", [
    ('{"zz", 1}', "We expected a FieldsSelector value."),             # every name checked before any lookup
    ("null", "We expected a FieldsSelector value."),
    ("1", "We expected a FieldsSelector value."),
    ('{"a", "a"}', "The field 'a' already exists in the record."),
])
def test_has_fields_errors(fields, text):
    assert message(f"Record.HasFields([a = 1], {fields})") == text


# --- RT7, RT8: Text.Split -----------------------------------------------------------------------------------------

@pytest.mark.parametrize("text, sep, expected", [
    ("a,,b", ",", ["a", "", "b"]), (",", ",", ["", ""]), ("", ",", [""]), ("aaa", "aa", ["", "a"]),
    ("a b", "", ["a b"]), ("aXbxc", "x", ["aXb", "c"]), ("a--b--", "--", ["a", "b", ""]),
    ("a\U0001F600b", "\ud83d", ["a", "\ude00b"]),                        # UTF-16 code units, as .NET
])
def test_text_split(text, sep, expected):
    from pbix_mcp.m.records_types import _text_split
    assert _text_split(text, sep) == expected


def test_text_split_arguments():
    assert evaluate('Text.Split("a,b", ",")') == ["a", "b"]
    assert message('Text.Split(null, ",")') == "We cannot convert the value null to type Text."
    assert message('Text.Split("a", null)') == "We cannot convert the value null to type Text."
    assert evaluate('Value.Type(Text.Split("a,b", ",")) = type list') is True


# --- RT9-RT11: Type.RecordFields, Type.IsOpenRecord -----------------------------------------------------------------

def test_record_fields():
    assert evaluate('Record.FieldNames(Type.RecordFields(type [b = text, a = number]))') == ["b", "a"]
    assert evaluate("Type.RecordFields(type [a = number, optional b])[b][Optional]") is True
    assert evaluate("Type.RecordFields(type [a = number])[a][Type] = type number") is True
    assert evaluate("Type.RecordFields(type [a])[a][Type] = type any") is True
    assert evaluate("List.Count(Record.FieldNames(Type.RecordFields(type record)))") == 0
    assert evaluate("Type.RecordFields(type nullable [a = number])[a][Type] = type number") is True
    assert evaluate("Record.FieldNames(Type.RecordFields(Value.Type([x = 1])))") == ["x"]


def test_record_fields_needs_a_record_type():
    assert message("Type.RecordFields(type table [a = number])") == "We cannot convert Type to Record type."
    assert message("Type.RecordFields(type any)") == "We cannot convert Type to Record type."
    assert message("Type.RecordFields(1)") == "We cannot convert the value 1 to type Type."


@pytest.mark.parametrize("t, expected", [
    ("type record", True), ("type [a = number, ...]", True), ("type [a = number]", False),
    ("Value.Type([a = 1])", False), ("type nullable [a = number, ...]", True),
])
def test_is_open_record(t, expected):
    assert evaluate(f"Type.IsOpenRecord({t})") is expected


# --- RT12-RT14: function types --------------------------------------------------------------------------------------

def test_function_parameters_of_a_type():
    m = "Type.FunctionParameters(type function (x as number, optional y as text) as any)"
    assert evaluate(f"Record.FieldNames({m})") == ["x", "y"]
    assert evaluate(f"{m}[x] = type number") is True
    assert evaluate(f"{m}[y] = type nullable text") is True                 # RT12: an optional is nullable
    assert evaluate(f"Type.IsNullable({m}[y])") is True
    assert evaluate("Type.FunctionRequiredParameters(type function (x as any, optional y as any) as any)") == 1
    assert message("Type.FunctionParameters(type function)") == \
        "Function.Type is abstract and has no defined parameters."
    assert message("Type.FunctionParameters(type text)") == "We cannot convert Type to Function type."


def test_an_m_functions_own_type():
    assert evaluate("Record.FieldNames(Type.FunctionParameters(Value.Type((a, optional b) => a)))") == ["a", "b"]
    assert evaluate("Type.FunctionParameters(Value.Type((x as number) => x))[x] = type number") is True
    assert evaluate("Type.FunctionParameters(Value.Type((x, optional y as text) => x))[y] = type nullable text") is True
    assert evaluate("Record.FieldNames(Type.FunctionParameters(Value.Type(each _)))") == ["_"]
    assert evaluate("Type.FunctionRequiredParameters(Value.Type((a, optional b) => a))") == 1
    # an untyped function returns `any` (RT14): the union keeps it (t2) only when its return type is unchanged
    u = "Type.Union({type function (b as any) as any, Value.Type((a) => a)})"
    assert evaluate(f"Record.FieldNames(Type.FunctionParameters({u}))") == ["a"]


def test_a_library_functions_parameters_are_refused():
    # #368: an unmeasured shape (Table.Buffer's has a ~ type) is still refused
    assert refusal_message("Type.FunctionParameters(Value.Type(Table.Buffer))") == \
        "A library function's parameters aren't known yet (#368)."


def test_a_library_functions_measured_signature():
    # #368: Desktop's signature (y368_signatures): Text.Split(text as text, separator as text) as list
    assert evaluate("Record.FieldNames(Type.FunctionParameters(Value.Type(Text.Split)))") == ["text", "separator"]
    assert evaluate("Type.FunctionRequiredParameters(Value.Type(Text.Split))") == 2
    assert evaluate("Type.Is(Type.FunctionReturn(Value.Type(Text.Split)), type list)") is True


def test_union_of_function_types():
    # TY27: min the smaller, max the larger; parameters unioned by position; names kept where both agree
    g = ("Type.Union({type function (x as number, optional y as text) as number, "
         "type function (x as number) as text})")
    assert evaluate(f"Type.FunctionRequiredParameters({g})") == 1
    # the second parameter is past both lists' common length (limit 1): UniqueParameterName gives "p1"
    assert evaluate(f"Record.FieldNames(Type.FunctionParameters({g}))") == ["x", "p1"]
    h = "Type.Union({type function (a as number) as any, type function (b as number) as any})"
    assert evaluate(f"Record.FieldNames(Type.FunctionParameters({h}))") == ["b"]     # nothing changed: t2 itself
    k = "Type.Union({type function (a as number) as number, type function (b as text) as text})"
    assert evaluate(f"Record.FieldNames(Type.FunctionParameters({k}))") == ["p0"]    # names differ within the limit
    same = "let f = type function (x as number) as any in Type.Union({f, f}) = f"
    assert evaluate(same) is True


# --- RT15: Type.IsNullable ------------------------------------------------------------------------------------------

@pytest.mark.parametrize("t, expected", [
    ("type any", True), ("type anynonnull", False), ("type null", True), ("type none", False),
    ("Int64.Type", False), ("type nullable Int64.Type", True), ("type number", False), ("type {number}", False),
    ("type nullable {number}", True), ("Guid.Type", False),
])
def test_is_nullable(t, expected):
    assert evaluate(f"Type.IsNullable({t})") is expected


# --- RT16, RT17: Value.Is -------------------------------------------------------------------------------------------

@pytest.mark.parametrize("v, t, expected", [
    ("null", "type anynonnull", False), ("null", "type null", True), ("1", "type null", False),
    ("1.5", "Int64.Type", True), ("[a = 1]", "type [b = text]", True), ("{1}", "type {text}", True),
    ("null", "type text", False), ("null", "type nullable text", True), ('"x"', "type none", False),
    ('"not a guid"', "Guid.Type", True),
])
def test_value_is(v, t, expected):
    assert evaluate(f"Value.Is({v}, {t})") is expected


def test_value_is_arguments():
    assert message("Value.Is(1, 1)") == "We cannot convert the value 1 to type Type."
    assert message('Value.Is(error "x", 1)') == "x"                          # the value first


# --- RT21: Value.RemoveMetadata -------------------------------------------------------------------------------------

def test_remove_metadata():
    assert evaluate("Value.RemoveMetadata(1)") == 1
    assert evaluate('Value.RemoveMetadata(1 meta [a = 1], {"a", "z"})') == 1
    assert evaluate("Value.Type(Value.RemoveMetadata(Value.ReplaceType(1, Int64.Type) meta [m = 1])) = Int64.Type") is True
    assert message('Value.RemoveMetadata(1, "a")') == 'We cannot convert the value "a" to type List.'
    assert message("Value.RemoveMetadata(1, [a = 1])") == "We cannot convert a value of type Record to type List."
    assert message("Value.RemoveMetadata(1, {1})") == "We expected a FieldsSelector value."


# --- RT23: Guid.Type; RT2's aside: Type.ListItem --------------------------------------------------------------------

def test_guid_type():
    assert evaluate("Guid.Type = type text") is False
    assert evaluate("Guid.Type = Guid.Type") is True
    assert evaluate("Type.Is(type text, Guid.Type)") is True
    assert evaluate("Type.Is(Guid.Type, type text)") is True
    assert evaluate('Value.Type(Value.ReplaceType("abc", Guid.Type)) = Guid.Type') is True


def test_list_item_of_another_kind():
    assert message("Type.ListItem(type text)") == "We cannot convert Type to List type."


def test_field_values_keep_errors_as_items():
    v = evaluate('Record.FieldValues([a = error "x"])')
    assert isinstance(v[0], CellError)


def test_closures_of_one_untyped_expression_share_their_type():
    assert evaluate("let g = () => (x) => x in Value.Type(g()) = Value.Type(g())") is True
    assert evaluate("let fs = List.Transform({1, 2}, (i) => (x) => x + i) in Value.Type(fs{0}) = Value.Type(fs{1})") is True
    assert evaluate("Value.Type((x) => x) = Value.Type((x) => x)") is False            # two expressions
