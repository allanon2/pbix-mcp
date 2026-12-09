"""Metadata on values (pbix_mcp.m.metadata, values, evaluate): Power Query's rules (pivot-studio #392; the rule ids
are the audit's MD1-MD38, ``audit-m-metadata.md``). Expected values marked "measured" are Desktop 2.157's answers on
Windows (pivot-studio's m-desktop fixtures p3_metadata, p3_guid, ty_probe_08); the rest are worked out by hand from
the rule cited (Desktop's code). None is computed by the code under test.

Documentation texts follow Desktop's missing-resource fallback (Description = the name, Category "", Examples {}):
Microsoft's resource strings aren't carried (pivot-studio, Ken 2026-12-06), so the field names, their order and
Documentation.Name are Desktop's and the prose isn't.
"""
import pytest

from pbix_mcp.m import evaluate
from pbix_mcp.m.evaluate import force_table
from pbix_mcp.m.values import MError, MetaLogical, MetaNull, Record, bare

N = lambda m: f"List.Count(Record.FieldNames(Value.Metadata({m})))"  # noqa: E731  (the metadata's field count)
NAMES = lambda m: f'Text.Combine(Record.FieldNames(Value.Metadata({m})), ",")'  # noqa: E731


def ev(m: str):
    return evaluate(m)


def message(m: str) -> str:
    with pytest.raises(MError) as e:
        v = evaluate(m)
        force_table(v, errors_as_null=False) if hasattr(v, "rows") else None
    return e.value.message


# --- measured (p3_metadata, p3_guid, ty_probe_08) -------------------------------------------------------------------

MEASURED = [
    ("p3-0 unannotated", N("1"), 0),
    ("p3-1 merge order", NAMES("(1 meta [a = 1, b = 2]) meta [b = 3, c = 4]"), "a,b,c"),
    ("p3-2 later wins", "Value.Metadata((1 meta [a = 1, b = 2]) meta [b = 3, c = 4])[b]", 3),
    ("p3-3 remove names", NAMES('Value.RemoveMetadata(1 meta [a = 1, b = 2], {"a", "z"})'), "b"),
    ("p3-6 null carries", "Value.Metadata(null meta [a = 1])[a]", 1),
    ("p3-7 logical carries", "Value.Metadata(true meta [a = 1])[a]", 1),
    ("p3-8 enum type documented", N("RoundingMode.Type") + " > 0", True),
    ("p3-9 library function type", N("Value.Type(Text.Split)"), 5),
    ("guid-0", "Guid.Type = type text", False),
    ("guid-1", "Type.Is(type text, Guid.Type)", True),
    ("guid-2", 'Value.Is("not a guid", Guid.Type)', True),
    ("guid-3", "Type.IsNullable(Guid.Type)", False),
    ("guid-4 documented", N("Guid.Type"), 5),
]

D = ("let d1 = type number meta [DomainValues = {1, 2}], d2 = type number meta [DomainValues = {2, 3}], "
     "r = Type.Union({type [a = (type number meta [DomainValues = {1}])], type [a = (Int64.Type meta "
     "[DomainValues = {2}])]}) in ")
MEASURED += [
    ("ty8-0 same identity: the later", D + 'Text.Combine(List.Transform(Value.Metadata(Type.Union({d1, d2}))'
                                           '[DomainValues], Text.From), ",")', "2,3"),
    ("ty8-1 none ∪ t clears", D + 'Record.HasFields(Value.Metadata(Type.Union({d1})), "DomainValues")', False),
    ("ty8-2", D + 'Record.HasFields(Value.Metadata(Type.Union({d1, type number})), "DomainValues")', False),
    ("ty8-3", D + 'Record.HasFields(Value.Metadata(Type.Union({type number, d1})), "DomainValues")', True),
    ("ty8-4 field union keeps field1", D + 'Text.Combine(List.Transform(Value.Metadata(Type.RecordFields(r)[a]'
                                           '[Type])[DomainValues], Text.From), ",")', "1"),
    ("ty8-5", D + "Type.Union({d1, d2}) = type number", True),
]


@pytest.mark.parametrize("name,m,want", MEASURED, ids=[c[0] for c in MEASURED])
def test_measured(name, m, want):
    got = ev(m)
    assert got == want and type(got) is type(want) or isinstance(want, int) and got == want


def test_measured_errors():
    assert message('Value.RemoveMetadata(1, "a")') == 'We cannot convert the value "a" to type List.'   # p3-4
    assert message("1 meta null") == "We cannot apply operator & to types Record and Null."              # p3-5


# --- the operators (MD16-MD23, MD26) --------------------------------------------------------------------------------

RULES = [
    ("MD16 left first", '(try ((error "L") meta (error "R")))[Error][Message]', "L"),
    ("MD17 empty then r", NAMES("1 meta [] meta [a = 1]"), "a"),
    ("MD17 lazy field", N('1 meta [a = error "unread"]'), 1),
    ("MD18 its record", "Value.Metadata(1 meta [a = 1])[a]", 1),
    ("MD19 null removes all", N("Value.RemoveMetadata(1 meta [a = 1], null)"), 0),
    ("MD19 annotated null too", N("Value.RemoveMetadata(1 meta [a = 1], null meta [x = 1])"), 0),
    ("MD20 replaces", NAMES("Value.ReplaceMetadata(1 meta [a = 1], [b = 2])"), "b"),
    ("MD20 null is []", N("Value.ReplaceMetadata(1 meta [a = 1], null)"), 0),
    ("MD21 null equal", "(null meta [a = 1]) = null", True),
    ("MD21 logical equal", "(true meta [a = 1]) = true", True),
    ("MD21 number equal", "(1 meta [a = 1]) = 1", True),
    ("MD21 ordered", "(1 meta [a = 1]) < 2", True),
    ("MD21 logical ordered", "(false meta [a = 1]) < true", True),
    ("MD21 list equal", "({1} meta [a = 1]) = {1}", True),
    ("MD21 function identity", "(Text.From meta [a = 1]) = Text.From", True),
    ("MD32 type identity", "let t = type [a = number] in (t meta [m = 1]) = t", True),
    ("MD22 if reads it", "if (false meta [a = 1]) then 1 else 2", 2),
    ("MD22 not is plain", N("not (true meta [a = 1])"), 0),
    ("MD22 and keeps b", N("true and (true meta [a = 1])"), 1),
    ("MD22 and drops a", N("(true meta [a = 1]) and true"), 0),
    ("MD22 false and: plain", N("(false meta [a = 1]) and true"), 0),
    ("MD22 or keeps b", N("false or (false meta [a = 1])"), 1),
    ("MD22 null and false: plain", N("null and (false meta [a = 1])"), 0),
    ("MD22 null and: null", "(null meta [a = 1]) and true", None),
    ("MD22 and null right: plain", N("true and (null meta [a = 1])"), 0),
    ("MD23 is nullable", "(null meta [a = 1]) is nullable number", True),
    ("MD17 r's own metadata dropped", N("Value.Metadata(1 meta ([a = 1] meta [z = 1]))"), 0),
    ("MD23 ?? annotated null", "(null meta [a = 1]) ?? 5", 5),
    ("MD23 ?? keeps left", N("(1 meta [a = 1]) ?? 5"), 1),
    ("MD23 as keeps", N("(1 meta [a = 1]) as number"), 1),
    ("MD23 is reads kind", "(null meta [a = 1]) is null", True),
    ("MD26 arithmetic plain", N("(1 meta [a = 1]) + 0"), 0),
    ("MD26 minus plain", N("-(1 meta [a = 1])"), 0),
    ("MD26 plus drops metadata", N("+(1 meta [a = 1])"), 0),
    ("MD26 plus keeps the type", "Value.Type(+(Value.ReplaceType(1, Int64.Type) meta [a = 1])) = Int64.Type", True),
    ("MD26 text & plain", N('("a" meta [a = 1]) & "b"'), 0),
    ("MD26 null op plain", N("(null meta [a = 1]) + 1"), 0),
    ("MD25 Value.Type plain", N("Value.Type(1 meta [a = 1])"), 0),
    ("MD25 ReplaceType keeps", N("Value.ReplaceType(1 meta [a = 1], Int64.Type)"), 1),
    ("MD25 ReplaceType list keeps", N("Value.ReplaceType({1} meta [a = 1], type {number})"), 1),
    ("MD25 ReplaceType null keeps", N("Value.ReplaceType(null meta [a = 1], type null)"), 1),
    # NullValue.New(meta, type) is the plain Instance when meta is empty and type.Equals(type null): a type's metadata
    # keeps its identity (MetaFacetsTypeValue.TypeIdentity), so only a null carrying metadata keeps an ascribed
    # type object, and NewMeta([]) drops it again (pivot-studio #402)
    ("MD25 null with metadata keeps the type",
     N("Value.Type(Value.ReplaceType(null meta [k = 1], type null meta [x = 1]))"), 1),
    ("MD25 plain null: Instance", N("Value.Type(Value.ReplaceType(null, type null meta [x = 1]))"), 0),
    ("MD25 a null's NewMeta keeps its type",
     N("Value.Type(Value.ReplaceType(null meta [k = 1], type null meta [x = 1]) meta [j = 1])"), 1),
    ("MD25 RemoveMetadata: Instance",
     N("Value.Type(Value.RemoveMetadata(Value.ReplaceType(null meta [k = 1], type null meta [x = 1])))"), 0),
    ("MD25 binary keeps the type", N("Value.Type(Value.ReplaceType(#binary({1}), type binary meta [x = 1]))"), 1),
    ("MD4 RemoveMetadata keeps the type",
     "Value.Type(Value.RemoveMetadata(Value.ReplaceType(2, Int64.Type) meta [m = 1])) = Int64.Type", True),
    ("MD6 date carries", "Value.Metadata(#date(2020, 1, 2) meta [a = 1])[a]", 1),
    ("MD6 date arithmetic plain", N("(#date(2020, 1, 2) meta [a = 1]) + #duration(1, 0, 0, 0)"), 0),
    ("MD7 duration carries", "Value.Metadata(#duration(1, 0, 0, 0) meta [a = 1])[a]", 1),
    ("MD8 binary carries", 'Value.Metadata(#binary({1}) meta [a = 1])[a]', 1),
    ("MD9 list carries", "Value.Metadata({1} meta [a = 1])[a]", 1),
    ("MD9 nothing read", 'Value.Metadata({error "x"} meta [a = 1])[a]', 1),
    ("MD9 its type", "let l = Value.ReplaceType({1}, type {number}) in Value.Type(l meta [a = 1]) = Value.Type(l)", True),
    ("MD27 List.Buffer keeps the list's", "Value.Metadata(List.Buffer({1} meta [a = 1]))[a]", 1),
    ("MD27 List.Buffer keeps its type", "let t = type {number} in Value.Type(List.Buffer(Value.ReplaceType({1}, t) meta [a = 1])) = t", True),
    ("MD10 record carries", "Value.Metadata([x = 1] meta [a = 1])[a]", 1),
    ("MD10 fields unread", 'Value.Metadata([x = error "x"] meta [a = 1])[a]', 1),
    ("MD11 table carries", 'Value.Metadata(#table({"c"}, {{1}}) meta [a = 1])[a]', 1),
    ("MD12 function carries", "Value.Metadata(Text.From meta [a = 1])[a]", 1),
    ("MD12 still invoked", '(Text.Upper meta [a = 1])("a")', "A"),
    ("MD13 type carries", "Value.Metadata(type text meta [a = 1])[a]", 1),
    ("MD35 nullable drops it", N("type nullable Int64.Type"), 0),
    ("MD35 nullable carrier drops", N("type nullable (type number meta [a = 1])"), 0),
]


@pytest.mark.parametrize("name,m,want", RULES, ids=[c[0] for c in RULES])
def test_rules(name, m, want):
    got = ev(m)
    if want is None:
        assert got is None
    else:
        assert got == want


def test_error_texts():
    assert message("1 meta 2") == "We cannot apply operator & to types Record and Number."             # MD16
    assert message("Value.RemoveMetadata(1, [a = 1])") == "We cannot convert a value of type Record to type List."
    assert message("Value.ReplaceMetadata(1, 2)") == "We cannot convert the value 2 to type Record."  # MD20
    assert message("Value.ReplaceMetadata(1, {})") == "We cannot convert a value of type List to type Record."
    assert message("Value.RemoveMetadata(1, {1})") == "We expected a FieldsSelector value."              # MD19, RT6
    assert message("Value.RemoveMetadata(1, {\"a\", \"a\"})") == "The field 'a' already exists in the record."


# --- what keeps and what drops (MD24, MD27, MD37) ------------------------------------------------------------------

X = {"null": "(null meta [k = 1])", "true": "(true meta [k = 1])", "num": "(7 meta [k = 1])"}
KEEP = [
    ("List.First item", "List.First({X})", "null true num"),
    ("List.First default", "List.First({}, X)", "null true num"),
    ("List.LastN item", "List.LastN({0, X}, 1){0}", "null true num"),
    ("List.LastN by condition", "List.LastN({0, X}, each true){1}", "null true num"),
    ("Table.Group List.Transform result",
     'Table.Group(#table({"g", "v"}, {{1, 0}}), {"g"}, {{"t", each List.First(List.Transform([v], (x) => X))}}){0}[t]',
     "null true num"),
    ("List.Buffer item", "List.Buffer({X}){0}", "null true num"),
    ("List.FirstN item", "List.FirstN({X, 1}, 1){0}", "null true num"),
    ("List.Skip item", "List.Skip({0, X}, 1){0}", "null true num"),
    ("List.Range item", "List.Range({0, X}, 1, 1){0}", "null true num"),
    ("List.RemoveFirstN item", "List.RemoveFirstN({0, X}, 1){0}", "null true num"),
    ("List.RemoveLastN item", "List.RemoveLastN({X, 0}, 1){0}", "null true num"),
    ("List.Reverse item", "List.Reverse({X, 0}){1}", "null true num"),
    ("List.Sort item", "List.Sort({X}){0}", "null true num"),
    ("List.Distinct item", "List.Distinct({X}){0}", "null true num"),
    ("List.Select item", "List.Select({X}, each true){0}", "true num"),
    ("List.Combine item", "List.Combine({{X}, {0}}){0}", "null true num"),
    ("List.Split item", "List.Split({X, 0}, 1){0}{0}", "null true num"),
    ("List.Alternate item", "List.Alternate({X, 0}, 1, 1, 1){0}", "null true num"),
    ("List.Transform result", "List.Transform({0}, each X){0}", "null true num"),
    ("item access", "{X}{0}", "null true num"),
    ("field access", "[a = X][a]", "null true num"),
    ("Record.FieldValues item", "Record.FieldValues([a = X]){0}", "null true num"),
    ("Record.ToList item", "Record.ToList([a = X]){0}", "null true num"),
    ("#table cell", '#table({"a"}, {{X}}){0}[a]', "null true num"),
    ("Table.FromRows cell", 'Table.FromRows({{X}}, {"a"}){0}[a]', "null true num"),
    ("Table.FromColumns cell", 'Table.FromColumns({{X}}, {"a"}){0}[a]', "null true num"),
    ("Table.Buffer cell", 'Table.Buffer(#table({"a"}, {{X}})){0}[a]', "null true num"),
    ("Table.ToRecords cell", 'Table.ToRecords(#table({"a"}, {{X}})){0}[a]', "null true num"),
    ("Table.Column cell", 'Table.Column(#table({"a"}, {{X}}), "a"){0}', "null true num"),
    ("Table.AddIndexColumn cell", 'Table.AddIndexColumn(#table({"a"}, {{X}}), "i"){0}[a]', "null true num"),
    ("Table.AddIndexColumn initial, row 0", 'Table.AddIndexColumn(#table({"a"}, {{0}}), "i", X){0}[i]', "num"),
    ("Table.SelectRows cell", 'Table.SelectRows(#table({"a"}, {{X}}), each true){0}[a]', "null true num"),
    ("Table.ExpandRecordColumn cell",
     'Table.ExpandRecordColumn(#table({"r"}, {{[a = X]}}), "r", {"a"}){0}[a]', "null true num"),
    ("Table.FromList item", 'Table.FromList({X}, each {_}, {"a"}){0}[a]', "null true num"),
    ("Table.AddColumn result", 'Table.AddColumn(#table({"a"}, {{0}}), "b", each X){0}[b]', "null true num"),
    ("Table.ReplaceValue new",
     'Table.ReplaceValue(#table({"a"}, {{0}}), 0, X, Replacer.ReplaceValue, {"a"}){0}[a]', "null true num"),
    ("Replacer.ReplaceValue value", "Replacer.ReplaceValue(X, 5, 6)", "null true num"),
    ("Replacer.ReplaceValue new", "Replacer.ReplaceValue(0, 0, X)", "null true num"),
    ("Splitter.SplitByNothing", "Splitter.SplitByNothing()(X){0}", "null true num"),
    ("Number.From a number", "Number.From(X)", "num"),
    ("Logical.From a logical", "Logical.From(X)", "true"),
    ("let", "let v = X in v", "null true num"),
    ("try's Value", "(try X)[Value]", "null true num"),
    ("M function result", "((x) => x)(X)", "null true num"),
]
KEEP_CASES = [(f"{n} [{k}]", m.replace("X", X[k])) for n, m, kinds in KEEP for k in kinds.split()]
DROP = [
    ("Text.From of a text", 'Text.From("a" meta [k = 1])'),                       # MD37: SubtractMetaValue
    ("Text.Replace replacing", 'Text.Replace("ab" meta [k = 1], "a", "c")'),
    ("Text.Replace not found", 'Text.Replace("ab" meta [k = 1], "z", "c")'),
    ("Text.Start cut", 'Text.Start("abc" meta [k = 1], 1)'),
    ("Text.PadStart, no padding", 'Text.PadStart("ab" meta [k = 1], 1)'),              # measured (md_p4f 6)
    ("Text.BeforeDelimiter, not found", 'Text.BeforeDelimiter("ab" meta [k = 1], ",")'),  # measured (md_p4f 7)
    ("Table.AddIndexColumn row 1", 'Table.AddIndexColumn(#table({"a"}, {{0}, {0}}), "i", 7 meta [k = 1]){1}[i]'),
]


@pytest.mark.parametrize("name,m", KEEP_CASES, ids=[c[0] for c in KEEP_CASES])
def test_kept(name, m):
    assert ev(N(m)) == 1


@pytest.mark.parametrize("name,m", DROP, ids=[c[0] for c in DROP])
def test_dropped(name, m):
    assert ev(N(m)) == 0


def test_text_start_whole_and_replace_of_empty_keep():
    assert ev(N('Text.Start("abc" meta [k = 1], 5)')) == 1                       # MD37: count ≥ length
    assert ev(N('Text.Replace("ab" meta [k = 1], "", "c")')) == 1                # old "": the text itself


# --- a carrier read as data is its plain value (consumers) -----------------------------------------------------------

def test_consumers_read_the_plain_value():
    assert ev("List.Select({null meta [a = 1], 1}, each _ <> null)") == [1]
    assert ev('Text.Combine({"a", null meta [a = 1], "b"}, "-")') == "a-b"
    assert ev("List.Sum({null meta [a = 1], 2})") == 2
    assert ev("List.Count(List.Select({1, 2}, each true meta [a = 1]))") == 2
    assert ev('Table.RowCount(Table.SelectRows(#table({"a"}, {{1}, {2}}), each false meta [a = 1]))') == 0
    assert isinstance(ev("Logical.From(null meta [a = 1])"), MetaNull)            # the argument object (Library.cs)
    assert ev('Text.From(true meta [a = 1])') == "true"
    assert ev("List.Contains({null}, null meta [a = 1])") is True
    assert isinstance(ev("Number.From(null meta [a = 1])"), MetaNull)
    t = ev('Table.ExpandRecordColumn(#table({"r"}, {{null meta [k = 1]}}), "r", {"a"})')
    assert force_table(t, errors_as_null=False) == [[None]]                        # an annotated null cell
    t = ev('Table.TransformColumnTypes(#table({"a"}, {{"1"}}), {{"a", type number}}, [Culture = null meta [k = 1]])')
    assert force_table(t, errors_as_null=False) == [[1]]                           # an option field read plain
    t = ev('Csv.Document(Text.ToBinary("a,b"), [Delimiter = ",", QuoteStyle = null meta [k = 1]])')
    assert force_table(t, errors_as_null=False) == [["a", "b"]]                    # null: the default style
    assert message('(true meta [a = 1]){0}') == "We cannot convert the value true to type List."   # written plain


def test_a_carrier_is_its_kind():
    assert isinstance(ev("null meta [a = 1]"), MetaNull)
    assert isinstance(ev("true meta [a = 1]"), MetaLogical)
    assert ev("null meta []") is None                                             # NewMeta([]): the plain value
    assert ev("true meta []") is True
    assert ev("Value.RemoveMetadata(true meta [a = 1])") is True


# --- documentation on exports (MD14, MD29-MD31, MD38) ----------------------------------------------------------------

def test_documentation():
    doc = ev("Value.Metadata(Guid.Type)")
    assert isinstance(doc, Record)
    assert list(doc.fields) == ["Documentation.Name", "Documentation.Description", "Documentation.LongDescription",
                                "Documentation.Category", "Documentation.Examples"]                   # MD30
    assert doc["Documentation.Name"] == "Guid.Type"
    assert ev('Value.Metadata(Value.Type(Text.Split))[Documentation.Name]') == "Text.Split"
    assert ev(N("Text.Split")) == 0                                               # MD29: the function's own is []
    assert ev(N("type number")) == 0                                             # a literal, not an export
    if "Number.Type" in _library():
        assert ev(N("Number.Type")) == 5
    assert ev(N("Int64.Type")) == 5
    assert ev(N("Number.NaN")) == 0 and ev(N("Value.Type(Number.NaN)")) == 5   # MD38: a plain constant
    assert ev("Value.Type(Number.NaN) = type number") is True
    assert ev(N("Value.Type(#nan)")) == 0                                         # MD38: a literal
    assert ev('Value.Metadata(JoinKind.Inner)[Documentation.Name]') == "JoinKind.Inner"          # MD31, MD38
    assert ev('Text.Combine(Record.FieldNames(Value.Metadata(JoinKind.Inner)), ",")') == \
        "Documentation.Name,Documentation.Description"                              # measured (Day.Sunday, RoundingMode.Down)
    assert ev(N("RelativePosition.FromEnd")) == 1                               # an M literal: its Name only
    assert ev(N("Value.Type(JoinKind.Inner)")) == 5
    assert ev("JoinKind.Inner = 0") is True
    assert ev(N("JoinKind.Inner + 0")) == 0
    enum = ev("Value.Metadata(RoundingMode.Type)")
    assert list(enum.fields) == ["Documentation.Name", "Documentation.Description", "Documentation.LongDescription",
                                 "Documentation.AllowedValues", "Documentation.Category"]             # MD14
    assert ev("Value.Metadata(RoundingMode.Type)[Documentation.AllowedValues]") == [0, 1, 2, 3, 4]
    assert ev(N("Value.RemoveMetadata(RoundingMode.Type)")) == 5                 # MD14: NewMeta concatenates
    assert ev(N("Value.ReplaceMetadata(RoundingMode.Type, [])")) == 5
    assert ev(N("type nullable RoundingMode.Type")) == 5                          # MD35: an enum's keeps it
    assert ev(N("Value.Type(Value.ReplaceType(\"a\", Guid.Type))")) == 5


def _library():
    from pbix_mcp.m.library import LIBRARY
    return LIBRARY


# --- Table.Schema reads the documentation (MD34) ---------------------------------------------------------------------

def test_table_schema_reads_the_documentation():
    t = ev('Table.Schema(Value.ReplaceType(#table({"a", "b", "c"}, {{1, 2, 3}}), type table ['
           'a = (type number meta [Documentation.FieldDescription = "da", Documentation.IsWritable = true, '
           'Documentation.FieldCaption = "Ca"]), b = (type number meta [Documentation.FieldCaption = "own"]), '
           'c = (type number meta [Documentation.FieldCaption = 5])] '
           'meta [Documentation.FieldCaption = [b = "Cb", c = null]]))')
    rows = force_table(t, errors_as_null=False)
    assert [r[-3:] for r in rows] == [["da", True, "Ca"], [None, None, "Cb"], [None, None, None]]


# --- domains (MD33) ---------------------------------------------------------------------------------------------------

def test_a_domain_merge_is_list_union():
    # two field types of different identity, each with a domain, and a merged type equal to neither: List.Union (#400;
    # md_p4e_domains_schema row 0 measured "1,2|1")
    m = ('let r = Type.Union({type [a = (Int64.Type meta [DomainValues = {1}])], '
         'type [a = (Int32.Type meta [DomainValues = {2}])]}) in Type.RecordFields(r)[a][Type]')
    t = ev(m)
    assert t.kind == "number"
    assert list(ev(f"Value.Metadata({m})[DomainValues]")) == [1, 2]
    assert ev(f"Record.FieldNames(Value.Metadata({m}))") == ["DomainValues"]


# --- the load (MD28) -------------------------------------------------------------------------------------------------

def test_a_carrier_loads_as_its_plain_value():
    from pbix_mcp.m.load import model_value
    assert model_value(ev("true meta [a = 1]"), "boolean") is True
    assert model_value(ev("true meta [a = 1]"), "string") == "TRUE"
    assert model_value(ev("true meta [a = 1]"), "int64") == -1
    assert model_value(ev("null meta [a = 1]"), "string") is None
    assert model_value(ev("7 meta [a = 1]"), "int64") == 7
    assert model_value(ev('"x " meta [a = 1]'), "string") == "x"


# --- a table built from a table type has that type (measured: md_p4e_domains_schema row 4) ---------------------------

T = '(type table [c = (type text meta [Documentation.FieldCaption = "own"])] meta [Documentation.FieldCaption = [c = "tbl"]])'


@pytest.mark.parametrize("m", [f"#table({T}, {{}})", f"Table.FromRows({{}}, {T})", f"Table.FromColumns({{{{}}}}, {T})"])
def test_the_given_table_type_is_kept(m):
    assert ev(f"Table.Schema({m})[FieldCaption]{{0}}") == "tbl"              # the table type's caption first (MD34)


def test_the_given_table_type_is_the_type():
    assert ev("let t = type table [c = text] in Value.Type(#table(t, {})) = t") is True   # ToTable(tableTypeValue)


# --- the fresh review's findings (Desktop's code: Library.cs null pass-throughs, NumberValue/TextValue/LogicalValue/
# DateValue.New keeping a non-plain type, DelegatingTableValue.Type, IntEnumTypeValue.Nullable and NewEnumValue,
# Type.TableSchema's per-cell caption) --------------------------------------------------------------------------

REVIEW = [
    ("4 date: meta keeps the type", "List.Count(Record.FieldNames(Value.Metadata(Value.Type(Value.ReplaceType(#date(2020,1,1), type date meta [x=1]) meta [k=1]))))", 1),
    ("4 logical: meta keeps the type", "List.Count(Record.FieldNames(Value.Metadata(Value.Type(Value.ReplaceType(true, type logical meta [x=1]) meta [k=1]))))", 1),
    ("2 List.Buffer", "List.Count(Record.FieldNames(Value.Metadata(List.Buffer({1} meta [a=1]))))", 1),
    ("3 Text.From null", "List.Count(Record.FieldNames(Value.Metadata(Text.From(null meta [a=1]))))", 1),
    ("3 Number.From null", "List.Count(Record.FieldNames(Value.Metadata(Number.From(null meta [a=1]))))", 1),
    ("3 Logical.From null", "List.Count(Record.FieldNames(Value.Metadata(Logical.From(null meta [a=1]))))", 1),
    ("3 Text.Replace null", 'List.Count(Record.FieldNames(Value.Metadata(Text.Replace(null meta [a=1], "a", "b"))))', 1),
    ("4 ReplaceType type meta", "List.Count(Record.FieldNames(Value.Metadata(Value.Type(Value.ReplaceType(1, type number meta [x=1])))))", 1),
    ("4 ReplaceType text meta", 'List.Count(Record.FieldNames(Value.Metadata(Value.Type(Value.ReplaceType("a", type text meta [x=1])))))', 1),
    ("4 ReplaceType datetimezone doc", "List.Count(Record.FieldNames(Value.Metadata(Value.Type(Value.ReplaceType(DateTimeZone.FixedUtcNow(), DateTimeZone.Type)))))", 5),
    ("4 ReplaceType date meta", "List.Count(Record.FieldNames(Value.Metadata(Value.Type(Value.ReplaceType(#date(2020,1,1), type date meta [x=1])))))", 1),
    ("4 ReplaceType logical meta", "List.Count(Record.FieldNames(Value.Metadata(Value.Type(Value.ReplaceType(true, type logical meta [x=1])))))", 1),
    ("4 date plain type plain", "Value.Type(Value.ReplaceType(#date(2020,1,1), type date)) = type date", True),
    ("4 logical keeps value", "Value.ReplaceType(true, type logical meta [x=1]) and true", True),
    ("6 nullable enum keeps doc", "List.Count(Record.FieldNames(Value.Metadata(type nullable RoundingMode.Type)))", 5),
    ("6 nullable enum is nullable", "Type.IsNullable(type nullable RoundingMode.Type)", True),
    ("9 allowed values named", "Value.Metadata(Value.Metadata(RoundingMode.Type)[Documentation.AllowedValues]{0})[Documentation.Name]", "RoundingMode.Up"),
    ("3 Int64.From null plain", "List.Count(Record.FieldNames(Value.Metadata(Int64.From(null meta [a=1]))))", 0),
    ("3 Text.From text drops", "List.Count(Record.FieldNames(Value.Metadata(Text.From(\"a\" meta [a=1]))))", 0),
    ("5 table carrier type", 'let t = #table({"a"},{{1}}), c = t meta [m=1] in Value.Type(c) = Value.Type(t)', True),
    ("6 nullable enum removed", "List.Count(Record.FieldNames(Value.Metadata(Value.RemoveMetadata(type nullable RoundingMode.Type))))", 0),
    ("7 #table type meta", "let tt = type table [a = number] meta [x=1] in List.Count(Record.FieldNames(Value.Metadata(Value.Type(#table(tt, {})))))", 1),
    ("8 schema lazy caption", 'let tt = type table [a = number] meta [Documentation.FieldCaption = error "e"], t = Value.ReplaceType(#table({"a"},{{1}}), tt) in Table.Schema(t){0}[Name]', "a"),
    ("9 allowed values plain", "List.Count(Record.FieldNames(Value.Metadata(Value.Type(Value.Metadata(RoundingMode.Type)[Documentation.AllowedValues]{0}))))", 0),
]


@pytest.mark.parametrize("name,m,want", REVIEW, ids=[c[0] for c in REVIEW])
def test_review(name, m, want):
    got = ev(m)
    assert got == want and type(bare(got)) is type(want)


def test_load_conforms_reads_the_plain_value():
    from pbix_mcp.m.load import conforms
    from pbix_mcp.m.values import MType
    assert conforms(ev("null meta [a = 1]"), MType("number", True)) is True
    assert conforms(ev("true meta [a = 1]"), MType("logical")) is True


# --- the outside review's findings (Sol, Neon, Opus) ------------------------------------------------------------

OUTSIDE = [
    ("1/7 binary ReplaceType", "Value.ReplaceType(#binary({1}), type binary) = #binary({1})", True),
    ("2 lazy list cast keeps type", "let t = type {number}, l = List.Transform({1}, each _) meta [k = 1] in Value.Type(Value.ReplaceType(l, t)) = t", True),
    ("8 select list cast keeps type", "let t = type {number}, s = List.Select({1, 2}, each true) meta [m = 1] in Value.Type(Value.ReplaceType(s, t)) = t", True),
    ("2b cast keeps meta", "let t = type {number}, s = List.Select({1, 2}, each true) meta [m = 1] in Value.Metadata(Value.ReplaceType(s, t))[m]", 1),
    ("3/12 domain not read later", "Type.Union({Int64.Type meta [DomainValues={1}], Int32.Type meta [DomainValues={2}], type text}) is type", True),
    ("3 field case", 'let r = Type.Union({type [a = (Int64.Type meta [DomainValues = {1}])], type [a = (Int32.Type meta [DomainValues = {2}])]}) in Type.Union({r, type [a = text]}) is type', True),
    ("4 IsWritable text", 'Table.Schema(#table(type table [c = (type text meta [Documentation.IsWritable = "true"])], {}))[IsWritable]{0}', True),
    ("4b IsWritable number", "Table.Schema(#table(type table [c = (type text meta [Documentation.IsWritable = 0])], {}))[IsWritable]{0}", False),
    ("4c Description logical", "Table.Schema(#table(type table [c = (type text meta [Documentation.FieldDescription = true])], {}))[Description]{0}", "true"),
    ("3c merged twice", "let r = Type.Union({type [a = (Int64.Type meta [DomainValues = {1}])], type [a = (Int32.Type meta [DomainValues = {2}])]}), u = Type.Union({r, type [a = (Int16.Type meta [DomainValues = {3}])]}) in Text.Combine(List.Transform(Value.Metadata(Type.RecordFields(u)[a][Type])[DomainValues], Text.From), \",\")", "1,2"),   # UnionFieldsImmediate keeps field1
    ("9b non_nullable meta dropped", "List.Count(Record.FieldNames(Value.Metadata(Type.Union({type [a = number], Type.Union({type [a = number], type null}) meta [m = 1]}))))", 1),
    ("5 FromList default logical", 'Value.Metadata(Table.FromList({1}, each {_}, {"a", "b"}, true meta [k = 1]){0}[b])[k]', 1),
    ("5b FromList default null", 'Value.Metadata(Table.FromList({1}, each {_}, {"a", "b"}, null meta [k = 1]){0}[b])[k]', 1),
    ("9 non_nullable carrier", "let r = type [a = number], n = Type.Union({r, type null}) meta [m = 1] in Type.Union({r, n}) = n", True),
    ("10 grouped sum of MetaNull", 'Table.Group(#table({"g","v"},{{1,0}}), {"g"}, {{"s", each List.Sum(List.Transform([v], each null meta [a=1]))}}){0}[s]', None),
    ("11 grouped List.First keeps", 'Value.Metadata(Table.Group(#table({"g","v"},{{1, true meta [k=1]}}), {"g"}, {{"f", each List.First([v])}}){0}[f])[k]', 1),
]


@pytest.mark.parametrize("name,m,want", OUTSIDE, ids=[c[0] for c in OUTSIDE])
def test_outside_review(name, m, want):
    got = ev(m)
    assert bare(got) == want and (want is None) == (bare(got) is None)


def test_schema_conversion_errors_stay_in_their_cell():
    t = ev('Table.Schema(#table(type table [c = (type text meta [Documentation.IsWritable = "maybe"])], {}))')
    assert ev('Table.Schema(#table(type table [c = (type text meta [Documentation.IsWritable = "maybe"])], {}))[Name]{0}') == "c"
    with pytest.raises(MError):
        force_table(t, errors_as_null=False)


def test_strip_meta_deep_reaches_nested_lists():
    from pbix_mcp.m.metadata import strip_meta_deep
    assert type(strip_meta_deep(ev("{{true meta [k = 1]}}"))[0][0]) is bool


def test_non_nullable_of_a_carrier_drops_its_metadata():
    from pbix_mcp.m.helpers import non_nullable
    t = ev("type nullable number meta [m = 1]")
    out = non_nullable(t)
    assert out.nullable is False and out.meta is None                     # TypeValue.NonNullable: no metadata


# --- the second outside review (Sol, Opus) --------------------------------------------------------------------------

SECOND = [
    ("binary keeps an ascribed type", "Value.Metadata(Value.Type(Value.ReplaceType(#binary({1}), type binary meta [tag = 1])))[tag]", 1),
    ("binary plain type plain", "Value.Type(Value.ReplaceType(#binary({1}), type binary)) = type binary", True),
    ("binary: meta keeps the type", "Value.Metadata(Value.Type(Value.ReplaceType(#binary({1}), type binary meta [tag = 1]) meta [k = 1]))[tag]", 1),
    ("binary value kept", "Value.ReplaceType(#binary({1}), type binary meta [tag = 1]) = #binary({1})", True),
    ("Description text drops meta", 'List.Count(Record.FieldNames(Value.Metadata(Table.Schema(#table(type table [c = (type text meta [Documentation.FieldDescription = ("label" meta [tag = 1])])], {}))[Description]{0})))', 0),
    ("IsWritable logical keeps the object", 'Value.Metadata(Table.Schema(#table(type table [c = (type text meta [Documentation.IsWritable = (true meta [tag = 1])])], {}))[IsWritable]{0})[tag]', 1),
    ("cast error Detail holds the object", "Value.Metadata((try ((true meta [tag = 1]){0}))[Error][Detail][Value])[tag]", 1),
    ("cast error message plain", "(try ((true meta [tag = 1]){0}))[Error][Message]", "We cannot convert the value true to type List."),
    ("domain after a read", "let r = Type.Union({type [a = (Int64.Type meta [DomainValues = {1}])], type [a = (Int32.Type meta [DomainValues = {2}])]}), f = Type.RecordFields(r)[a][Type], n = List.Count(Value.Metadata(f)[DomainValues]) in (Type.Union({f, Int16.Type meta [DomainValues = {3}]}) is type) and n = 2", True),   # Union(none, f) clears f's domain
    ("Description null carrier kept", 'Value.Metadata(Table.Schema(#table(type table [c = (type text meta [Documentation.FieldDescription = (null meta [tag = 1])])], {}))[Description]{0})[tag]', 1),
    ("ReplaceType error Detail holds the object", "Value.Metadata((try Value.ReplaceType(1 meta [tag = 1], type text))[Error][Detail][Value])[tag]", 1),
    ("ReplaceType nullable error Detail", "Value.Metadata((try Value.ReplaceType(1 meta [tag = 1], type nullable number))[Error][Detail][Value])[tag]", 1),
    ("ReplaceType null error Detail", "Value.Metadata((try Value.ReplaceType(null meta [tag = 1], type text))[Error][Detail][Value])[tag]", 1),
    ("FromList keeps the table type", 'let tt = type table [c = text] meta [Documentation.FieldCaption = [c = "tbl"]] in Table.Schema(Table.FromList({"x"}, Splitter.SplitByNothing(), tt))[FieldCaption]{0}', "tbl"),
    ("FromList type identity", "let tt = type table [c = text] in Value.Type(Table.FromList({}, Splitter.SplitByNothing(), tt)) = tt", True),
]


@pytest.mark.parametrize("name,m,want", SECOND, ids=[c[0] for c in SECOND])
def test_second_review(name, m, want):
    got = ev(m)
    assert bare(got) == want and type(bare(got)) is type(want)


def test_strip_meta_deep_reaches_table_cells():
    from pbix_mcp.m.metadata import strip_meta_deep
    t = strip_meta_deep(ev('#table({"a"}, {{{true meta [tag = 1]}}})'))
    assert type(force_table(t, errors_as_null=False)[0][0][0]) is bool


def test_strip_meta_deep_reaches_nested_tables():
    from pbix_mcp.m.metadata import strip_meta_deep
    v = strip_meta_deep(ev('{#table({"a"}, {{true meta [k = 1]}})}'))
    assert type(force_table(v[0], errors_as_null=False)[0][0]) is bool
    t = strip_meta_deep(ev('#table({"t"}, {{#table({"a"}, {{true meta [k = 1]}})}})'))
    assert type(force_table(force_table(t, errors_as_null=False)[0][0], errors_as_null=False)[0][0]) is bool
