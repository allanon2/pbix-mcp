"""#shared and #sections (pivot-studio #378): the section's members in creation order, then the library in Power BI
Desktop's order. Expected values are Desktop 2.157's refresh of pivot-studio's probe model (y378_shared_order,
y378_sections, z378_members: a section Item, Zeta, Alpha, Text.Upper and the case's own table), never this code's."""
from pbix_mcp.m import MError, evaluate

MEMBERS = ["Item", "Zeta", "Alpha", "Text.Upper", "P"]
QUERIES = {"Zeta": "1", "Alpha": "2", "Text.Upper": '"mine"'}


def ev(m: str, members=MEMBERS):
    def resolve(name):
        if name not in QUERIES:
            raise MError("Expression.Error", f"The name '{name}' wasn't recognized.")
        return evaluate(QUERIES[name], resolve=resolve, members=members)
    return evaluate(m, resolve=resolve, members=members)


def test_members_first_then_the_library_in_desktops_order():
    # z378 "first", y378_shared_order rows 0-4
    assert ev('Text.Combine(List.FirstN(Record.FieldNames(#shared), 6), ",")') == \
        "Item,Zeta,Alpha,Text.Upper,P,Value.ResourceExpression"
    assert ev('List.FirstN(Record.FieldNames(#shared), 5)', ["Item", "P"]) == \
        ["Item", "P", "Value.ResourceExpression", "Resource.Access", "appFigures.Tables"]


def test_counts():
    assert ev("Record.FieldCount(#shared)", ["Item", "P"]) == 1135          # y378 "count": 2 members, 1,133 exports
    assert ev("Record.FieldCount(#shared)") == 1137                         # z378: Text.Upper once, at the member's place


def test_a_member_named_like_an_export():
    assert ev('List.Count(List.FirstN(Record.FieldNames(#shared), each _ <> "Text.Upper"))') == 3   # z378 "position"
    r = ev("try (#shared[Text.Upper] is text)")                                                  # z378 "value"
    assert (r["Error"]["Reason"], r["Error"]["Message"]) == \
        ("Expression.Error", "The export Text.Upper was exported multiple times.")
    assert ev("Text.Upper") == "mine"                                                            # z378 "call"


def test_sections():
    assert ev('Text.Combine(Record.FieldNames(#sections), ",")') == "Section1"                    # y378 "sections"
    assert ev('Text.Combine(Record.FieldNames(#sections[Section1]), ",")') == "Item,Zeta,Alpha,Text.Upper,P"
    assert ev("Value.Is(#sections[Section1], type record)") is True                             # "sections_type"


def test_the_record_itself():
    # y378: a closed record, no metadata, the library's own function values, no Section1 field
    assert ev("Type.IsOpenRecord(Value.Type(#shared))") is False
    assert ev("Record.FieldCount(Value.Metadata(#shared))") == 0
    assert ev("#shared[Text.Combine] = Text.Combine") is True
    assert ev('let x = #shared in Record.HasFields(x, "Section1")') is False
