"""List item types, type identity, TypeAlgebra.Union, Type.Is, Type.ListItem, Type.Union and a facet type ascribed to a
number or a text (pbix_mcp.m.list_types, values, helpers, helpers2): Power Query's rules (pivot-studio #384, audit
rules TY1-TY35; the domains, TY21 and TY28, are tested with metadata in test_m_metadata.py). Expected values marked "measured" are Desktop 2.157's answers on
Windows (pivot-studio's m-desktop fixtures x_field_names, x_to_records, x_table_column, x_replace_type_structured,
x_replace_type_primitive); the rest are worked out by hand from the rule cited (Desktop's code, the audit's NUC probes'
expectations), "hyp" where the audit marks the rule a hypothesis or unsettled. None is computed by the code under test.
"""
import pytest

from pbix_mcp.m import MError, Refusal, evaluate
from pbix_mcp.m.values import DoubleDecimal, MType
from decimal import Decimal

T = '#table(type table [a = Int64.Type, b = number, n = nullable number], {{1, 2, 3}, {2, 2, null}})'
F = 'Record.FieldNames([a = 1, b = 2, c = 3])'


def ev(expr: str):
    return evaluate(expr)


def err(expr: str) -> MError:
    with pytest.raises(MError) as e:
        v = ev(expr)
        if isinstance(v, list):
            len(v)
    return e.value


def refusal(expr: str) -> Refusal:
    with pytest.raises(Refusal) as e:
        v = ev(expr)
        if isinstance(v, list):
            len(v)
    return e.value


def lets(body: str) -> str:
    return f'let t = {T}, f = {F}, c = Table.Column(t, "a") in {body}'


CASES = [
    # TY1: a list's type is `type list` unless its class gives one
    ("TY1-literal", 'Value.Type({1}) = type list', True),
    ("TY1-numbers", 'Value.Type(List.Numbers(1, 3)) = type list', True),
    ("TY1-dates", 'Value.Type(List.Dates(#date(2024, 1, 1), 2, #duration(1, 0, 0, 0))) = type list', True),
    # TY2, TY3: the shared static {text}
    ("TY2-measured", 'Value.Type(Record.FieldNames([a = 1])) = type list', False),
    ("TY2-shared", 'Value.Type(Record.FieldNames([a = 1])) = Value.Type(Record.FieldNames([b = 2]))', True),
    ("TY2-not-a-literal", 'Value.Type(Record.FieldNames([a = 1])) = type {text}', False),
    ("TY2-item", 'Type.ListItem(Value.Type(Record.FieldNames([a = 1]))) = type text', True),
    ("TY3-column-names", lets('Value.Type(Table.ColumnNames(t)) = Value.Type(f)'), True),
    ("TY2-items", F, ["a", "b", "c"]),
    # TY4: Table.ToRecords, a new {row type}; the row is the table type's own
    ("TY4-measured", lets('Value.Type(Table.ToRecords(t)) = type list'), False),
    ("TY4-new-each-call", lets('Value.Type(Table.ToRecords(t)) = Value.Type(Table.ToRecords(t))'), False),
    ("TY4-same-row", lets('Type.ListItem(Value.Type(Table.ToRecords(t))) = '
                          'Type.ListItem(Value.Type(Table.ToRecords(t)))'), True),
    # TY5: Table.Column and t[c], a new {column type} per list
    ("TY5-measured", lets('Value.Type(c) = type list'), False),
    ("TY5-new-each-list", lets('Value.Type(Table.Column(t, "a")) = Value.Type(Table.Column(t, "a"))'), False),
    ("TY5-item", lets('Type.ListItem(Value.Type(c)) = Int64.Type'), True),
    ("TY5-field-access", lets('Type.ListItem(Value.Type(t[b])) = type number'), True),
    ("TY5-field-access-new", lets('Value.Type(t[a]) = Value.Type(t[a])'), False),
    ("TY5-any-column-hyp", 'Value.Type(Table.Column(#table({"a"}, {{1}}), "a")) = type list', True),
    ("TY5-items", lets('t[a] & c'), [1, 2, 1, 2]),
    # TY6: Value.ReplaceType on a list: the type object given
    ("TY6-measured", 'Value.Type(Value.ReplaceType({1}, type {text})) = type list', False),
    ("TY6-object", 'let x = type {text} in Value.Type(Value.ReplaceType({1}, x)) = x', True),
    ("TY6-nullable", 'Value.Type(Value.ReplaceType({1}, type nullable list)) = type nullable list', True),
    ("TY6-lazy-items", 'let l = Value.ReplaceType(List.Select({1, 2, 3}, each _ > 1), type {number}) in '
                       '{List.Count(l), l{0}, Type.ListItem(Value.Type(l)) = type number}', [2, 2, True]),
    ("TY6-transform-item-error", 'let l = Value.ReplaceType(List.Transform({1, 0}, each if _ = 0 then error "e" '
                                 'else _), type {number}) in {List.Count(l), l{0}, try l{1} otherwise "caught"}',
     [2, 1, "caught"]),
    ("TY6-cast-is-not-a-column", lets('Value.Type(List.Select(Value.ReplaceType(c, type {number}), each true)) '
                                      '= type list'), True),
    # TY7: meta keeps the type object
    ("TY6-lazy-cast-is-not-a-column", lets('Value.Type(List.Select(Value.ReplaceType(List.Select(c, each true), '
                                           'type {number}), each true)) = type list'), True),
    ("TY7-meta", lets('Value.Type(f meta [m = 1]) = Value.Type(f)'), True),
    # TY8: List.Distinct passes the source's type object
    ("TY8-distinct", lets('Value.Type(List.Distinct(f)) = Value.Type(f)'), True),
    ("TY8-distinct-criteria", lets('Value.Type(List.Distinct(f, Comparer.OrdinalIgnoreCase)) = Value.Type(f)'), True),
    ("TY8-distinct-column-selector", lets('Value.Type(List.Distinct(c, each _)) = Value.Type(c)'), True),
    # TY9: List.Select, List.Transform build `type list` from a plain list
    ("TY9-select", lets('Value.Type(List.Select(f, each true)) = type list'), True),
    ("TY9-transform", lets('Value.Type(List.Transform(f, each _)) = type list'), True),
    # TY10: a column list folds: a new {column type}
    ("TY10-select", lets('Type.ListItem(Value.Type(List.Select(c, each _ > 1))) = Int64.Type'), True),
    ("TY10-select-new", lets('Value.Type(List.Select(c, each true)) = Value.Type(c)'), False),
    ("TY10-select-chained", lets('Type.ListItem(Value.Type(List.Select(List.Select(c, each true), each true))) '
                                 '= Int64.Type'), True),
    ("TY10-distinct", lets('Type.ListItem(Value.Type(List.Distinct(c))) = Int64.Type'), True),
    ("TY10-distinct-new", lets('Value.Type(List.Distinct(c)) = Value.Type(c)'), False),
    ("TY14-open-record-is-record", 'type [...] = type record', True),
    ("TY15-open-record-takes-any-record", 'Type.Is(type [a = number], type [...])', True),
    ("TY14-closed-record-is-not-record", 'type [a = number] = type record', False),
    ("TY14-closed-empty-record-is-not-record", 'type [] = type record', False),
    # outside review 2026-12-05 (Neon): AnyNonNull.Nullable is Any, None.Nullable is Null
    ("TY20-nullable-anynonnull-is-any", 'type nullable anynonnull = type any', True),
    ("TY20-nullable-none-is-null", 'type nullable none = type null', True),
    ("TY15-nullable-none-is-nullable-text", 'Type.Is(type nullable none, type nullable text)', True),
    ("TY18-union-nullable-anynonnull", 'Type.Union({type nullable anynonnull, type text}) = type any', True),
    # outside review 2026-12-05 (Opus): K44 unions Value.Type of the new value, an ascribed type included
    ("TY31-replace-value-keeps-facet", 'let t = #table(type table [a = Int64.Type], {{0}}), r = Table.ReplaceValue('
     't, 0, Value.ReplaceType(5, Int64.Type), Replacer.ReplaceValue, {"a"}) in Table.Schema(r){0}[TypeName]',
     "Int64.Type"),
    ("TY31-replace-value-plain-number", 'let t = #table(type table [a = Int64.Type], {{0}}), r = Table.ReplaceValue('
     't, 0, 5, Replacer.ReplaceValue, {"a"}) in Table.Schema(r){0}[TypeName]', "Number.Type"),
    # TY10 over a column list (#389): `each _` is renamed back to the column (AddColumnsQuery.SelectColumns 759),
    # measured false, false on the NUC (ty_probe_03 cells 5-6); another body is typed by its ReturnType
    ("TY10-transform-type", lets('Value.Type(List.Transform(c, each _)) = type list'), False),
    ("TY10-select-after-transform", lets('Value.Type(List.Select(List.Transform(c, each _), each true)) = type list'),
     False),
    ("TY10-transform-item", lets('Type.ListItem(Value.Type(List.Transform(c, (x) as text => "v"))) = type text'),
     True),
    ("TY10-values", lets('{List.Select(c, each _ > 1){0}, List.Count(List.Transform(c, each _ * 2))}'), [2, 2]),
    # TY11: & is typed by the union of the item types, at the first read
    ("TY11-plain", 'Value.Type({1} & {2}) = type list', True),
    ("TY11-text-any", lets('Value.Type(f & {1}) = type list'), True),
    ("TY11-text-text", lets('Type.ListItem(Value.Type(f & f)) = type text'), True),
    ("TY11-new-type", lets('Value.Type(f & f) = Value.Type(f)'), False),
    ("TY11-int64", lets('Type.ListItem(Value.Type(c & c)) = Int64.Type'), True),
    ("TY11-int64-number", lets('Type.ListItem(Value.Type(c & t[b])) = type number'), True),
    ("TY11-nullable", lets('Type.ListItem(Value.Type(c & t[n])) = type nullable number'), True),
    ("TY11-mixed", lets('Value.Type(f & c) = type list'), True),
    ("TY11-count", lets('List.Count(f & f)'), 6),
    ("TY11-computed-once", lets('let x = f & f in Value.Type(x) = Value.Type(x)'), True),
    # TY12, TY14: `type {T}` is a new object; identity equality
    ("TY12-any", 'type {any} = type list', True),
    ("TY12-two-objects", 'type {text} = type {text}', False),
    ("TY12-same-object", 'let x = type {text} in x = x', True),
    ("TY12-nullable-list", 'type nullable list = type nullable list', True),
    ("TY14-nullable-not-list", 'type nullable list = type list', False),
    ("TY12-nullable-any", 'type nullable {any} = type nullable list', True),
    ("TY14-nullable-item", 'type nullable {text} = type {text}', False),
    ("TY14-meta", '((type list) meta [a = 1]) = type list', True),
    ("TY14-item-not-list", 'type {text} = type list', False),
    # TY15: Type.Is
    ("TY15-list", 'Type.Is(type {text}, type list)', True),
    ("TY15-list-reverse", 'Type.Is(type list, type {text})', False),
    ("TY15-two-objects", 'Type.Is(type {text}, type {text})', False),
    ("TY15-same-object", 'let x = type {text} in Type.Is(x, x)', True),
    ("TY15-nullable-list", 'Type.Is(type {text}, type nullable list)', True),
    ("TY15-nullable-item-list", 'Type.Is(type nullable {text}, type list)', True),
    ("TY15-any", 'Type.Is(type {text}, type any)', True),
    ("TY15-text-list", 'Type.Is(type text, type list)', False),
    ("TY30-facet-number", 'Type.Is(Int64.Type, type number)', True),
    ("TY30-number-facet", 'Type.Is(type number, Int64.Type)', True),
    ("TY15-nullable-primitive", 'Type.Is(type nullable number, type number)', False),
    ("TY15-into-nullable", 'Type.Is(type number, type nullable number)', True),
    ("TY15-null-nullable", 'Type.Is(type null, type nullable text)', True),
    ("TY15-null-text", 'Type.Is(type null, type text)', False),
    ("TY15-any-anynonnull", 'Type.Is(type any, type anynonnull)', False),
    ("TY15-anynonnull-any", 'Type.Is(type anynonnull, type any)', True),
    ("TY15-none", 'Type.Is(type none, type text)', False),
    ("TY15-none-none", 'Type.Is(type none, type none)', True),
    ("TY15-kinds", 'Type.Is(type text, type number)', False),
    ("TY15-record", 'Type.Is(type [a = number], type record)', True),
    ("TY15-record-reverse", 'Type.Is(type record, type [a = number])', False),
    ("TY15-table-nullable", 'Type.Is(type table [a = number], type nullable table)', True),
    # TY17: Type.ListItem
    ("TY17-list", 'Type.ListItem(type list) = type any', True),
    ("TY17-nullable", 'Type.ListItem(type nullable {text}) = type text', True),
    ("TY17-facet", 'Type.ListItem(type {Int64.Type}) = Int64.Type', True),
    ("TY17-object", 'let x = type [a = number] in Type.ListItem(type {x}) = x', True),
    # TY18-TY23, TY29: Type.Union (the NUC's probe 6, expected by the code reading)
    ("TY18-same", 'Type.Union({Int64.Type, Int64.Type}) = Int64.Type', True),
    ("TY22-facet-number", 'Type.Union({Int64.Type, type number}) = type number', True),
    ("TY22-two-facets", 'Type.Union({Int64.Type, Int32.Type}) = type number', True),
    ("TY22-two-facets-lost", 'Type.Union({Int64.Type, Int32.Type}) = Int64.Type', False),
    ("TY22-character", 'Type.Union({type text, Character.Type}) = type text', True),
    ("TY22-kinds", 'Type.Union({type text, type number}) = type any', True),
    ("TY20-null-text", 'Type.Union({type null, type text}) = type nullable text', True),
    ("TY20-nullable-facet", 'Type.Union({type nullable number, Int64.Type}) = type nullable number', True),
    ("TY29-empty", 'Type.Union({}) = type none', True),
    ("TY22-anynonnull", 'Type.Union({type anynonnull, type text}) = type anynonnull', True),
    ("TY20-any", 'Type.Union({type any, type text}) = type any', True),
    ("TY20-number-null", 'Type.Union({type number, type null}) = type nullable number', True),
    ("TY20-nullable-form-cached", 'let r = type [a = number] in Type.Union({type null, r}) = Type.Union({type null, r})',
     True),
    ("TY20-nullable-record-t1", 'let r = type [a = number], n = Type.Union({type null, r}) in Type.Union({n, r}) = n',
     True),
    ("TY23-same-item", 'let a = type {text} in Type.Union({a, type {text}}) = a', True),
    ("TY23-kinds", 'Type.Union({type {text}, type {number}}) = type list', True),
    ("TY23-t1", 'let a = type {number} in Type.Union({a, type {Int64.Type}}) = a', True),
    ("TY23-t2", 'let a = type {number}, b = type {Int64.Type}, u = Type.Union({b, a}) in {u = a, u = b}',
     [True, False]),
    ("TY20-nullable-list", 'let a = type {text} in Type.Union({type nullable list, a}) = type nullable list', True),
    ("TY23-new", 'let a = type {Int64.Type}, b = type {Int32.Type}, u = Type.Union({a, b}) in '
                 '{u = a, u = b, Type.ListItem(u) = type number}', [False, False, True]),
    # TY24, TY25, TY27, TY29: tables, records, functions (the NUC's probe 7)
    ("TY24-t1", 'let ta = type table [a = number] in Type.Union({ta, type table [a = Int64.Type]}) = ta', True),
    ("TY24-optional-fields", 'Type.Union({type table [a = number], type table [b = text]}) = type table', True),
    ("TY25-records-prefer-t2", 'let r = type [a = number], s = type [a = number] in '
                               '{Type.Union({r, s}) = s, Type.Union({r, s}) = r}', [True, False]),
    ("TY25-depth-2-unchanged", 'let s = type [a = [b = number]] in Type.Union({type [a = [b = number]], s}) = s', True),
    ("TY25-depth-3-new", 'let s = type [a = [b = [c = number]]] in '
                         'Type.Union({type [a = [b = [c = number]]], s}) = s', False),
    # one loop alone at depth 3: an empty open record on one side (its missing field is optional any, TY25)
    ("TY25-depth-3-t1-open", 'let s = type [a = [b = [...]]] in Type.Union({s, type [a = [b = [c = number]]]}) = s',
     False),
    ("TY25-depth-3-t2-open", 'let t = type [a = [b = [...]]] in Type.Union({type [a = [b = [c = number]]], t}) = t',
     False),
    ("TY25-depth-2-t1-open", 'let s = type [a = [...]] in Type.Union({s, type [a = [c = number]]}) = s', True),
    ("TY27-abstract", 'let g = type function (x as number) as number in Type.Union({type function, g}) = g', True),
    ("TY27-abstract-second", 'let g = type function (x as number) as number in Type.Union({g, type function}) = g',
     True),
    # TY30: facet types are their own objects; enum types share number's
    ("TY30-int64-number", 'Int64.Type = type number', False),
    ("TY30-int64-int32", 'Int64.Type = Int32.Type', False),
    ("TY30-character", 'Character.Type = type text', False),
    ("TY30-enum", 'Day.Type = type number', True),
    # TY31: the number wrapper
    ("TY31-measured-type", 'Value.Type(Value.ReplaceType(1, Int64.Type)) = Int64.Type', True),
    ("TY31-measured-fraction", 'Value.ReplaceType(1.5, Int64.Type)', 1.5),
    ("TY31-measured-range", 'Value.ReplaceType(1000, Int8.Type)', 1000),
    ("TY31-measured-equal", 'Value.ReplaceType(1, Int64.Type) = 1', True),
    ("TY31-not-number", 'Value.Type(Value.ReplaceType(1, Int64.Type)) = type number', False),
    ("TY31-back-to-number", 'let x = Value.ReplaceType(1, Int64.Type) in '
                            'Value.Type(Value.ReplaceType(x, type number)) = type number', True),
    ("TY31-rewrap", 'let x = Value.ReplaceType(1, Int64.Type) in '
                    '{Value.Type(Value.ReplaceType(x, Int8.Type)) = Int8.Type, '
                    'Value.Type(Value.ReplaceType(x, Int8.Type)) = Int64.Type}', [True, False]),
    ("TY31-enum", 'Value.Type(Value.ReplaceType(1, Day.Type)) = type number', True),
    # TY32: what keeps it
    ("TY32-compare", 'let x = Value.ReplaceType(1, Int64.Type) in {x = 1, x < 2, x <> 1, 1 = x}',
     [True, True, False, True]),
    ("TY32-meta", 'let x = Value.ReplaceType(1, Int64.Type) in Value.Type(x meta [m = 1]) = Int64.Type', True),
    ("TY32-list-item-hyp", 'let x = Value.ReplaceType(1, Int64.Type) in Value.Type({x}{0}) = Int64.Type', True),
    ("TY32-field-hyp", 'let x = Value.ReplaceType(1, Int64.Type) in Value.Type([a = x][a]) = Int64.Type', True),
    ("TY32-cell-hyp", 'let x = Value.ReplaceType(1, Int64.Type) in '
                      'Value.Type(#table({"a"}, {{x}}){0}[a]) = Int64.Type', True),
    ("TY32-distinct", 'let x = Value.ReplaceType(1, Int64.Type) in List.Count(List.Distinct({x, 1, 1.0}))', 1),
    ("TY32-contains", 'let x = Value.ReplaceType(2, Int64.Type) in List.Contains({1, 2}, x)', True),
    # TY33: what drops it
    ("TY33-add", 'let x = Value.ReplaceType(1, Int64.Type) in Value.Type(x + 0) = type number', True),
    ("TY33-negate", 'let x = Value.ReplaceType(1, Int64.Type) in Value.Type(-x) = type number', True),
    ("TY33-multiply", 'let x = Value.ReplaceType(1.5, Int64.Type) in Value.Type(x * 1) = type number', True),
    ("TY33-divide", 'let x = Value.ReplaceType(3, Int64.Type) in Value.Type(x / 1) = type number', True),
    ("TY33-subtract", 'let x = Value.ReplaceType(3, Int64.Type) in Value.Type(x - 0) = type number', True),
    ("TY33-integer-divide", 'let x = Value.ReplaceType(7, Int64.Type) in '
                            '{Number.IntegerDivide(x, 2), Value.Type(Number.IntegerDivide(x, 1)) = type number}',
     [3, True]),
    ("TY33-text", 'let x = Value.ReplaceType(1, Int64.Type) in {Text.From(x), Number.ToText(x)}', ["1", "1"]),
    ("TY33-values", 'let x = Value.ReplaceType(7, Int64.Type) in {x + 1, x * 2, -x, x / 2}', [8, 14, -7, 3.5]),
    # TY34: the text wrapper (re-ascription to `type text` unsettled: the code reading)
    ("TY34-type", 'Value.Type(Value.ReplaceType("a", Character.Type)) = Character.Type', True),
    ("TY34-keeps-hyp", 'let c = Value.ReplaceType("a", Character.Type) in '
                       'Value.Type(Value.ReplaceType(c, type text)) = Character.Type', True),
    ("TY34-no-check", 'let c = Value.ReplaceType("abc", Character.Type) in {c, Value.Type(c) = Character.Type}',
     ["abc", True]),
    ("TY34-concatenate", 'let c = Value.ReplaceType("a", Character.Type) in Value.Type(c & "") = type text', True),
    ("TY34-equal", 'let c = Value.ReplaceType("a", Character.Type) in {c = "a", c < "b"}', [True, True]),
    ("TY34-text-plain", 'Value.Type(Value.ReplaceType("a", type text)) = type text', True),
    # TY35: no alias types
    ("TY35-logical", 'let v = Value.ReplaceType(true, type logical) in {v, Value.Type(v) = type logical}',
     [True, True]),
    ("TY35-date", 'Value.ReplaceType(#date(2024, 1, 2), type date)', __import__("datetime").date(2024, 1, 2)),
]


@pytest.mark.parametrize("expr,expected", [c[1:] for c in CASES], ids=[c[0] for c in CASES])
def test_types(expr, expected):
    got = ev(expr)
    if isinstance(got, list):
        got = list(got)
    assert got == expected
    if isinstance(expected, bool):
        assert isinstance(got, bool)


ERRORS = [
    ("TY17-not-a-list", 'Type.ListItem(type text)', "We cannot convert Type to List type."),   # RT2 (#390)
    ("TY17-not-a-type", 'Type.ListItem(1)', "We cannot convert the value 1 to type Type."),
    ("TY15-not-a-type", 'Type.Is(type text, null)', "We cannot convert the value null to type Type."),
    ("TY29-not-a-list", 'Type.Union(null)', "We cannot convert the value null to type List."),
    ("TY29-item-not-a-type", 'Type.Union({type text, 1})', "We cannot convert the value 1 to type Type."),
    ("HX35-nullable", 'Value.ReplaceType(1, type nullable number)',
     "We cannot convert the specified value to the specified type."),
    ("HX35-kind", 'Value.ReplaceType(1, Character.Type)', "We cannot convert the value 1 to type Text."),
]


@pytest.mark.parametrize("expr,message", [c[1:] for c in ERRORS], ids=[c[0] for c in ERRORS])
def test_type_errors(expr, message):
    e = err(expr)
    assert (e.reason, e.message) == ("Expression.Error", message)


# --- the union's results, read from the type objects (Type.RecordFields isn't registered) ----------------------------

def _fields(t: MType) -> dict:
    return {name: (ty.kind, ty.facet, name in t.optional) for name, ty in t.fields}


def test_ty25_new_record_fields_in_order():
    u = ev('Type.Union({type [a = number, b = text], type [a = Int64.Type]})')
    assert [n for n, _ in u.fields] == ["a", "b"]
    assert _fields(u) == {"a": ("number", None, False), "b": ("text", None, True)}
    assert not u.open


def test_ty25_open_side_missing_field_is_optional_any():
    w = ev('Type.Union({type [a = number], type [a = text, ...]})')
    assert w.open
    assert _fields(w) == {"a": ("any", None, False)}
    v = ev('Type.Union({type [a = number, ...], type [b = text]})')
    assert v.open
    # t2's field b against t1's open side: optional any; t1's field a against t2's closed side: optional none
    assert _fields(v) == {"a": ("number", None, True), "b": ("any", None, True)}


def test_ty25_t2_fields_follow_t1s():
    u = ev('Type.Union({type [b = number], type [a = text, b = text]})')
    assert [n for n, _ in u.fields] == ["b", "a"]


def test_ty19_a_type_being_unioned_is_any():
    u = ev('let r = type [x = number], t1 = type [a = r] in Type.Union({t1, type [a = t1]})')
    assert _fields(u) == {"a": ("any", None, False)}


def test_ty24_closed_required_row_is_a_new_table_type():
    u = ev('Type.Union({type table [a = number], type table [a = text]})')
    assert u.kind == "table" and [(n, t.kind) for n, t in u.fields] == [("a", "any")]


def test_ty24_optional_row_is_type_table():
    u = ev('Type.Union({type table [a = number], type table [b = text]})')
    assert u.kind == "table" and u.fields is None


def test_ty11_combine_empty_is_list_of_none():
    from pbix_mcp.m.list_types import CombinedList, list_type_of
    t = list_type_of(CombinedList([], ()))
    assert t.kind == "list" and t.item.kind == "none"


def test_ty31_wrappers_never_nest_and_type_number_unwraps():
    x = ev('Value.ReplaceType(Value.ReplaceType(1, Int64.Type), Int8.Type)')
    assert type(x).__name__ == "AscribedInt" and x._m_type.facet == "Int8.Type" and int(x) == 1
    assert type(ev('Value.ReplaceType(Value.ReplaceType(1, Int64.Type), type number)')) is int
    assert type(ev('Value.ReplaceType(1.5, Int64.Type)')).__name__ == "AscribedFloat"


def test_ty31_decimal_keeps_its_decimal():
    from pbix_mcp.m.values import ascribe_number, unascribed
    d = DoubleDecimal(0.1, Decimal("0.1"))
    a = ascribe_number(d, MType("number", facet="Int64.Type"))
    assert isinstance(a, DoubleDecimal) and a.decimal == Decimal("0.1") and a._m_type.facet == "Int64.Type"
    back = unascribed(a)
    assert type(back) is DoubleDecimal and back.decimal == Decimal("0.1")


def test_ty32_ascribed_number_as_an_option():
    # an option enum given as an ascribed number is the number (Desktop: a NumberValue either way)
    assert ev('Binary.FromText("AQI=", Value.ReplaceType(0, Int64.Type))') == b"\x01\x02"
    assert ev('Binary.FromText("0102", Value.ReplaceType(1, Int64.Type))') == b"\x01\x02"


def test_ty32_ascribed_numbers_at_the_other_option_sites():
    one = 'Value.ReplaceType(1, Int64.Type)'
    # Text.BeforeDelimiter's {index, RelativePosition.FromEnd}: the second delimiter from the end
    assert ev(f'Text.BeforeDelimiter("a-b-c", "-", {{{one}, {one}}})') == "a"
    # MissingField.Ignore (1) given ascribed
    t = ev(f'Table.SelectColumns(#table({{"a"}}, {{{{1}}}}), {{"a", "x"}}, {one})')
    assert t.columns == ["a"]


def test_ty19_ty20_a_stripped_nullable_form_is_its_own_type():
    # n is t1's nullable form; within the union of t1 and [x = n], n's non-nullable form is t1 itself, which is being
    # unioned further up: any (TY19), so field x is any; a copy of t1 would instead union as a record
    u = ev('let t1 = type [x = [z = text]], n = Type.Union({type null, t1}) in Type.Union({t1, type [x = n]})')
    assert _fields(u) == {"x": ("any", None, False)}


# a refusal, never an M error: no try absorbs it (#399)
REFUSALS = [
]


def test_ty10_transform_library_unheld_return_is_refused(monkeypatch):
    # TY10 over a column list with a library function neither measured (#368: Table.Buffer's shape is unmeasured) nor
    # declared (#389): its ReturnType isn't held
    from pbix_mcp.m import covid_lists
    monkeypatch.delitem(covid_lists.DECLARED_RETURNS, "Table.Buffer")
    e = refusal(lets('Value.Type(List.Transform(c, Table.Buffer)) = type list'))
    assert (e.reason, e.message) == ("Expression.Error", "The type of a List.Transform over a table column's list "
                                     "with Table.Buffer isn't supported yet (its return type isn't held).")


def test_ty10_transform_library_measured_return():
    # #368: Python.Execute's measured signature returns table (y368_signatures), so TY10's list is of tables
    assert ev(lets('Type.Is(Type.ListItem(Value.Type(List.Transform(c, Python.Execute))), type table)')) is True


@pytest.mark.parametrize("expr,message", [c[1:] for c in REFUSALS], ids=[c[0] for c in REFUSALS])
def test_type_refusals(expr, message):
    e = refusal(expr)
    assert (e.reason, e.message) == ("Expression.Error", message)
