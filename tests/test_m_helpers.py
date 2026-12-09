"""Value.Type, Table.Schema, List.Count, List.Transform, Text.Length, Text.Upper, Character.FromNumber and the
DateTimeZone functions (pbix_mcp.m.helpers): Power Query's rules (pivot-studio #105, the helpers batch, audit rules
HL1-HL84). Every expected value is Desktop 2.157's own answer, measured on Windows (AUS Eastern Standard Time) on
2026-12-02 (pivot-studio's m-desktop fixtures h_*), or worked out by hand from the rule; none is computed by the code
under test."""
import datetime as dt
from zoneinfo import ZoneInfo

import pytest

from pbix_mcp.m import MError, Refusal, evaluate
from pbix_mcp.m import ticks as T
from pbix_mcp.m.evaluate import force_table
from pbix_mcp.m.values import CellError, Table

SYDNEY = ZoneInfo("Australia/Sydney")         # the NUC's AUS Eastern Standard Time, from 2008 on
NOW = dt.datetime(2026, 12, 2, 1, 2, 3, tzinfo=dt.timezone.utc)


def ev(expr: str, **kw):
    kw.setdefault("time_zone", SYDNEY)
    kw.setdefault("now_utc", NOW)
    return evaluate(expr, **kw)


def rows(expr: str, **kw) -> list[list]:
    t = ev(expr, **kw)
    assert isinstance(t, Table)
    return force_table(t, errors_as_null=False)


def err(expr: str, **kw) -> MError:
    with pytest.raises(MError) as e:
        v = ev(expr, **kw)
        if isinstance(v, Table):
            force_table(v, errors_as_null=False)
    return e.value


def refusal(expr: str, **kw) -> Refusal:
    with pytest.raises(Refusal) as e:
        v = ev(expr, **kw)
        if isinstance(v, Table):
            force_table(v, errors_as_null=False)
    return e.value


def schema(expr: str) -> list[tuple]:
    """Name, Position, TypeName, Kind, IsNullable, and whether the other 13 columns are all null."""
    return [(r[0], r[1], r[2], r[3], r[4], all(x is None for x in r[5:])) for r in rows(f"Table.Schema({expr})")]


# --- Table.Schema (HL13-HL25) -------------------------------------------------------------------------------------

def test_schema_of_declared_types():                                       # h_schema_types
    got = schema("#table(type table [a = Int64.Type, b = nullable text, c = any, d = Currency.Type, "
                 "e = nullable number, f = date, g = null, h = Day.Type, i = Percentage.Type, j = {number}, "
                 "k = [x = number], l = table [x = text], m = Int32.Type, n = Character.Type], {})")
    assert got == [("a", 0, "Int64.Type", "number", False, True), ("b", 1, "Text.Type", "text", True, True),
                   ("c", 2, "Any.Type", "any", True, True), ("d", 3, "Currency.Type", "number", False, True),
                   ("e", 4, "Number.Type", "number", True, True), ("f", 5, "Date.Type", "date", False, True),
                   ("g", 6, "Null.Type", "null", True, True), ("h", 7, "Number.Type", "number", False, True),
                   ("i", 8, "Percentage.Type", "number", False, True), ("j", 9, "List.Type", "list", False, True),
                   ("k", 10, "Record.Type", "record", False, True), ("l", 11, "Table.Type", "table", False, True),
                   ("m", 12, "Int32.Type", "number", False, True), ("n", 13, "Character.Type", "text", False, True)]


def test_schema_strips_nullable_before_naming():                          # h_schema_nullable_facets
    assert schema("#table(type table [a = nullable Int64.Type, b = nullable Day.Type, c = anynonnull], {})") == [
        ("a", 0, "Int64.Type", "number", True, True), ("b", 1, "Number.Type", "number", True, True),
        ("c", 2, "Any.Type", "any", False, True)]


def test_schema_of_a_schema():                                             # h_schema_of_schema
    got = schema('Table.Schema(#table({"a"}, {}))')
    assert [(n, t, k, nl) for n, _, t, k, nl, _ in got] == [
        ("Name", "Text.Type", "text", False), ("Position", "Number.Type", "number", False),
        ("TypeName", "Text.Type", "text", False), ("Kind", "Text.Type", "text", False),
        ("IsNullable", "Logical.Type", "logical", False),
        ("NumericPrecisionBase", "Int32.Type", "number", True), ("NumericPrecision", "Int32.Type", "number", True),
        ("NumericScale", "Int32.Type", "number", True), ("IsSigned", "Logical.Type", "logical", True),
        ("DateTimePrecision", "Int32.Type", "number", True), ("MaxLength", "Int64.Type", "number", True),
        ("IsVariableLength", "Logical.Type", "logical", True), ("NativeTypeName", "Text.Type", "text", True),
        ("NativeDefaultExpression", "Text.Type", "text", True), ("NativeExpression", "Text.Type", "text", True),
        ("Description", "Text.Type", "text", True), ("IsWritable", "Logical.Type", "logical", True),
        ("FieldCaption", "Text.Type", "text", True)]


def test_schema_no_columns_and_no_rows_read():                            # h_schema_no_columns, h_schema_args
    assert rows("Table.Schema(#table({}, {}))") == []
    assert ev('Table.RowCount(Table.Schema(#table({"a"}, {{error "x"}})))') == 1
    assert err("Table.Schema(1)").message == "We cannot convert the value 1 to type Table."
    assert err("Table.Schema(null)").message == "We cannot convert the value null to type Table."
    assert err("Table.Schema({1})").message == "We cannot convert a value of type List to type Table."


def test_changed_type_columns_are_nullable():                             # HL24, h_schema_changed_type
    got = schema('Table.TransformColumnTypes(#table({"a","b","c","d","e","g","k","l","m"}, {}), {{"a", type text}, '
                 '{"b", Int64.Type}, {"c", type date}, {"d", type number}, {"e", type logical}, '
                 '{"g", Currency.Type}, {"k", type datetime}, {"l", Percentage.Type}, {"m", type any}})')
    assert [(n, t, k, nl) for n, _, t, k, nl, _ in got] == [
        ("a", "Text.Type", "text", True), ("b", "Int64.Type", "number", True), ("c", "Date.Type", "date", True),
        ("d", "Number.Type", "number", True), ("e", "Logical.Type", "logical", True),
        ("g", "Currency.Type", "number", True), ("k", "DateTime.Type", "datetime", True),
        ("l", "Percentage.Type", "number", True), ("m", "Any.Type", "any", True)]


# --- Value.Type and type equality (HL6, HL9-HL11) -----------------------------------------------------------------

@pytest.mark.parametrize("expr,expected", [                               # h_value_type, h_type_equality
    ("Value.Type(1) = type number", True), ("Value.Type(1) = Int64.Type", False),
    ("Value.Type(null) = type null", True), ('Value.Type("a") = type text', True),
    ("Value.Type({1}) = type list", True), ("Value.Type([a = 1]) = type record", False),
    ('Value.Type(#table({"a"}, {})) = type table', False), ("Value.Type(type number) = type type", True),
    ("Value.Type(#datetimezone(2024,1,1,0,0,0,1,0)) = type datetimezone", True),
    ("Value.Type(#date(2024,1,1)) = type date", True), ("Value.Type(#duration(1,0,0,0)) = type duration", True),
    ("Value.Type(true) = type logical", True), ("Value.Type(Value.Type) = type function", False),
    ("type [a = any] = type [a = any]", False), ("type nullable number = type nullable number", True),
    ("Value.Type([a = 1]) = Value.Type([a = 1])", False), ("Value.Type({}) = Value.Type({1})", True),
    ("Int64.Type = type number", False), ("type number = type number", True),
    ("let t = type [a = any] in t = t", True),
    ("let t = #table(type table [a = Int64.Type], {{1}}) in Value.Type(t{0}[a]) = type number", True),
])
def test_value_type(expr, expected):
    assert ev(expr) is expected


def test_value_type_of_an_error_and_through_schema():                    # h_value_type, h_value_type_cells
    assert err('Value.Type(error "e")').message == "e"
    assert ev('let t = #table(type table [a = Int64.Type], {{1}}) in '
              'Table.Schema(#table(Value.Type(t), {})){0}[TypeName]') == "Int64.Type"
    assert ev('Table.Schema(Table.AddColumn(#table({"x"}, {}), "v", each null, Value.Type([p = 1]))){1}'
              '[TypeName]') == "Record.Type"


# --- List.Count, List.Transform (HL26-HL38) ------------------------------------------------------------------------

def test_list_count():                                                    # h_list_count
    assert ev('List.Count({error "x", 1})') == 2
    assert ev('List.Count(List.Transform({1, 2}, each error "y"))') == 2
    assert ev("List.Count({})") == 0
    assert ev("List.Count(List.Select({1, 2, 3}, each _ > 1))") == 2
    assert err("List.Count(null)").message == "We cannot convert the value null to type List."
    assert err('List.Count(List.Select({error "x"}, each true))').message == "x"
    assert err("List.Count(#table({}, {}))").message == "We cannot convert a value of type Table to type List."


def test_list_transform():                                                # h_list_transform
    assert err('List.Transform({error "x"}, each 1){0}').message == "x"
    assert ev('List.Transform({1, error "x", 3}, each _ * 2){2}') == 6
    assert err('List.Transform({1, error "x", 3}, each _ * 2){1}').message == "x"
    assert err("List.Transform(null, each _)").message == "We cannot convert the value null to type List."
    assert err("List.Transform({1}, 1)").message == "We cannot convert the value 1 to type Function."
    assert err("List.Transform({1}, (a, b) => a){0}").message == "1 arguments were passed to a function which expects 2."
    assert ev("List.Sum(List.Transform({1, 2, 3}, each _ * 10))") == 60
    assert ev('List.Transform({"a", "b"}, Text.Upper){1}') == "B"
    assert err('List.Count(List.Transform(List.Select({1, error "x"}, each _ > 0), each _))').message == "x"
    assert list(ev("List.Transform({}, each _ + 1)")) == []


def test_list_transform_errors_stay_per_item():                          # h_list_transform_table
    t = ev('Table.FromList(List.Transform({1, 0, 2}, each 10 / _ + (if _ = 0 then error "z" else 0)), '
           'Splitter.SplitByNothing())')
    cells = [r[0] for r in t.rows]
    assert cells[0] == 10 and cells[2] == 5
    assert isinstance(cells[1], CellError) and cells[1].error.message == "z"


def test_list_transform_runs_nothing_at_the_call():                       # HL31
    assert ev('let l = List.Transform({1}, each error "never read") in 1') == 1


def test_group_accumulation_counts_and_transforms():                     # HL28, HL38; mr_select_null (MR8)
    kv = '#table({"k", "v"}, {{1, 1}, {1, 2}, {2, "x"}})'
    assert rows(f'Table.Group({kv}, {{"k"}}, {{{{"n", each List.Count([v])}}}})') == [[1, 2], [2, 1]]
    assert rows(f'Table.Group({kv}, {{"k"}}, {{{{"n", each List.Count(List.Transform([v], each error "y"))}}}})') \
        == [[1, 2], [2, 1]]
    t = ev(f'Table.Group({kv}, {{"k"}}, {{{{"n", each List.Sum(List.Transform([v], each _ * 10))}}}})')
    got = [r[1] for r in t.rows]
    assert got[0] == 30                                                   # read when summed: "x" * 10 fails
    assert isinstance(got[1], CellError) and got[1].error.message == \
        "We cannot apply operator * to types Text and Number."
    with pytest.raises(MError):
        rows(f'Table.Group({kv}, {{"k"}}, {{{{"n", each List.Count(List.Select([v], (x) => null))}}}})')


# --- Text.Length, Text.Upper, Character.FromNumber (HL40-HL49) ---------------------------------------------------

def test_text_length():                                                   # h_text_length
    assert ev("Text.Length(Character.FromNumber(128512))") == 2
    assert ev('Text.Length("e" & Character.FromNumber(769))') == 2
    assert ev('Text.Length("")') == 0
    assert ev("Text.Length(null)") is None
    assert err("Text.Length(1)").message == "We cannot convert the value 1 to type Text."
    assert ev("Text.Length(Text.Start(Character.FromNumber(128512), 1))") == 1


@pytest.mark.parametrize("expr,expected", [                               # h_text_upper (measured)
    ('Text.Upper("straße")', "STRAßE"), ('Text.Upper("i", "tr-TR")', "İ"),
    ('Text.Upper("i", "az")', "İ"), ('Text.Upper("i", "tr")', "İ"),
    ("Text.Upper(Character.FromNumber(305))", "I"), ("Text.Upper(Character.FromNumber(454))", "Ǆ"),
    ("Text.Upper(Character.FromNumber(453))", "Ǆ"), ("Text.Upper(Character.FromNumber(181))", "Μ"),
    ("Text.Upper(Character.FromNumber(962))", "Σ"), ("Text.Upper(Character.FromNumber(64257))", "ﬁ"),
    ("Text.Upper(Character.FromNumber(66600))", "\U00010400"), ("Text.Upper(Character.FromNumber(4304))", "ა"),
    ('Text.Upper(null, "xx-bogus")', None), ('Text.Upper("i")', "I"), ('Text.Upper("abc", "en-US")', "ABC"),
    ('Text.Upper("i", null)', "I"),
])
def test_text_upper(expr, expected):
    assert ev(expr) == expected


def test_text_upper_errors():
    e = err('Text.Upper("a", "xx-bogus")')
    assert (e.reason, e.message) == ("DataFormat.Error", "The specified culture is not supported.")
    assert err('Text.Upper("a", 1)').message == "We cannot convert the value 1 to type Text."
    assert err("Text.Upper(1)").message == "We cannot convert the value 1 to type Text."


def test_text_upper_invariant_keeps_its_own_table():
    assert ev("Text.Upper(Character.FromNumber(181))", culture="") == "µ"   # µ: not in the invariant table


def test_character_from_number():
    assert ev("Character.FromNumber(65)") == "A"
    assert ev("Character.FromNumber(null)") is None
    assert err("Character.FromNumber(55296)").message == "We couldn't convert to Character."
    assert err("Character.FromNumber(1114112)").message == "We couldn't convert to Character."


# --- DateTimeZone (HL51-HL84) ----------------------------------------------------------------------------------------

def dtz(*parts, h=0, m=0, us=0, t=0):
    """A datetimezone as M holds it (100 ns ticks, #407): ``us`` microseconds, ``t`` more ticks."""
    return T.MDateTimeZone(T.MDateTime.from_py(dt.datetime(*parts, us)).ticks + t, h * 60 + m)


def test_parts():                                                         # h_dtz_parts
    rec = ev("DateTimeZone.ToRecord(#datetimezone(2011,12,31,11,56,2.5,-3,-30))")
    assert list(rec.fields) == ["Year", "Month", "Day", "Hour", "Minute", "Second", "ZoneHours", "ZoneMinutes"]
    assert (rec["Second"], rec["ZoneHours"], rec["ZoneMinutes"], rec["Hour"]) == (2.5, -3, -30, 11)
    assert ev("DateTimeZone.ZoneHours(#datetimezone(2024,1,1,0,0,0,-3,-30))") == -3
    assert ev("DateTimeZone.ZoneMinutes(#datetimezone(2024,1,1,0,0,0,-3,-30))") == -30
    assert ev("DateTimeZone.ZoneMinutes(#datetimezone(2024,1,1,0,0,0,0,-30))") == -30
    assert ev("DateTimeZone.ZoneHours(#datetimezone(2024,1,1,0,0,0,0,-30))") == 0
    assert ev("DateTimeZone.ZoneHours(null)") is None
    assert err("DateTimeZone.ToRecord(null)").message == "We cannot convert the value null to type DateTimeZone."
    assert err("DateTimeZone.ZoneHours(#datetime(2024,1,1,0,0,0))").message == \
        "We cannot convert the value #datetime(2024, 1, 1, 0, 0, 0) to type DateTimeZone."


Z = "#datetimezone(2010,12,31,11,56,2,7,30)"


@pytest.mark.parametrize("expr,expected", [                               # h_dtz_switch
    (f"DateTimeZone.SwitchZone({Z}, 8)", dtz(2010, 12, 31, 12, 26, 2, h=8)),
    (f"DateTimeZone.SwitchZone({Z}, 0, -30)", dtz(2010, 12, 31, 3, 56, 2, m=-30)),
    (f"DateTimeZone.SwitchZone({Z}, 5.5)", dtz(2010, 12, 31, 9, 56, 2, h=5, m=30)),
    (f"DateTimeZone.SwitchZone({Z}, -5.75)", dtz(2010, 12, 30, 22, 41, 2, h=-5, m=-45)),
    (f"DateTimeZone.SwitchZone({Z}, 1, 90)", dtz(2010, 12, 31, 6, 56, 2, h=2, m=30)),
    ("DateTimeZone.SwitchZone(null, 1)", None),
    (f"DateTimeZone.ToUtc({Z})", dtz(2010, 12, 31, 4, 26, 2)),
    (f"DateTimeZone.RemoveZone({Z})", T.of_py(dt.datetime(2010, 12, 31, 11, 56, 2))),
    (f"DateTimeZone.ToLocal({Z})", dtz(2010, 12, 31, 15, 26, 2, h=11)),
    ("DateTimeZone.ToLocal(#datetimezone(2024,4,6,15,30,0,0,0))", dtz(2024, 4, 7, 2, 30, 0, h=11)),
    ("DateTimeZone.ToLocal(#datetimezone(2024,4,6,16,30,0,0,0))", dtz(2024, 4, 7, 2, 30, 0, h=10)),
    ("DateTimeZone.ToUtc(null)", None), ("DateTimeZone.RemoveZone(null)", None),
])
def test_switch_and_convert(expr, expected):
    got = ev(expr)
    assert got == expected and getattr(got, "offset_minutes", None) == getattr(expected, "offset_minutes", None)


def test_switch_errors():
    assert err(f"DateTimeZone.SwitchZone({Z}, 15)").message.startswith("The DateTimeZone operation failed")
    assert err(f"DateTimeZone.SwitchZone({Z}, 1, 0.5)").message == "The number is out of range of a 32 bit integer value."
    assert err("DateTimeZone.SwitchZone(null, null)").message == "We cannot convert the value null to type Number."


@pytest.mark.parametrize("expr,expected", [                               # h_dtz_from
    ("DateTimeZone.From(#datetime(2024,7,1,12,0,0))", dtz(2024, 7, 1, 12, 0, 0, h=10)),
    ("DateTimeZone.From(#date(2024,1,1))", dtz(2024, 1, 1, 0, 0, 0, h=11)),
    ("DateTimeZone.From(#datetime(2024,4,7,2,30,0))", dtz(2024, 4, 7, 2, 30, 0, h=10)),   # repeated: standard
    ("DateTimeZone.From(#datetime(2024,10,6,2,30,0))", dtz(2024, 10, 6, 2, 30, 0, h=10)),  # skipped: standard
    ("DateTimeZone.From(45658.5)", dtz(2025, 1, 1, 12, 0, 0, h=11)),
    ('DateTimeZone.From("  ")', None), ("DateTimeZone.From(null)", None),
    (f"DateTimeZone.From({Z})", dtz(2010, 12, 31, 11, 56, 2, h=7, m=30)),
    ('DateTimeZone.From("2020-10-30T01:30:00-08:00")', dtz(2020, 10, 30, 1, 30, 0, h=-8)),
])
def test_from(expr, expected):
    got = ev(expr)
    assert got == expected and getattr(got, "offset_minutes", None) == getattr(expected, "offset_minutes", None)


def test_from_errors():
    for expr in ("DateTimeZone.From(true)", "DateTimeZone.From(-700000)", "DateTimeZone.From(#duration(1,0,0,0))"):
        e = err(expr)
        assert (e.reason, e.message) == ("DataFormat.Error", "We couldn't convert to DateTimeZone."), expr
    for expr in ('DateTimeZone.From(#date(2024,1,1), "xx-bogus")', 'DateTimeZone.From(null, "xx-bogus")'):
        assert err(expr).message == "The specified culture is not supported."
    # Windows applies a zone's earliest rule to every earlier date: 1950-01-01 is +11:00 on the NUC (HL53, #380), held
    # for every zone Windows names; a zone it can't name (one read from a file has no name) is refused before 2008
    sydney = ZoneInfo("Australia/Sydney")
    assert ev("DateTimeZone.From(#datetime(1950,1,1,0,0,0))", time_zone=sydney) == dtz(1950, 1, 1, 0, 0, 0, h=11)
    assert ev("DateTimeZone.From(#datetime(1950,7,1,0,0,0))", time_zone=sydney) == dtz(1950, 7, 1, 0, 0, 0, h=10)
    from tests.test_m_zones import unnamed_zone
    unnamed = unnamed_zone("Australia/Sydney")
    assert "Windows' own zone rules" in refusal("DateTimeZone.From(#datetime(1950,1,1,0,0,0))", time_zone=unnamed).message
    assert ev("DateTimeZone.From(#datetime(1950,1,1,0,0,0))", time_zone=dt.timezone(dt.timedelta(hours=10))) == \
        dtz(1950, 1, 1, 0, 0, 0, h=10)


def test_now():                                                           # h_dtz_now
    assert ev("DateTimeZone.ZoneHours(DateTimeZone.FixedUtcNow())") == 0
    assert ev("DateTimeZone.FixedUtcNow() = DateTimeZone.FixedLocalNow()") is True
    assert ev("DateTimeZone.RemoveZone(DateTimeZone.FixedLocalNow()) = DateTime.FixedLocalNow()") is True
    assert ev("DateTimeZone.LocalNow() >= DateTimeZone.FixedLocalNow()") is True
    assert ev("DateTimeZone.FixedLocalNow()") == dtz(2026, 12, 2, 12, 2, 3, h=11)
    assert err("DateTimeZone.UtcNow()", throw_on_volatile_functions=True).message == \
        "We don't support volatile functions in this context."


@pytest.mark.parametrize("text,expected", [                               # h_dtz_fromtext
    ("2010-12-31T01:30:00-08:00", dtz(2010, 12, 31, 1, 30, 0, h=-8)),
    ("2010-12-31T01:30:00Z", dtz(2010, 12, 31, 1, 30, 0)),
    ("20101231T0130+0530", dtz(2010, 12, 31, 1, 30, 0, h=5, m=30)),
    ("2010-12-31T01:30:00,5+01", dtz(2010, 12, 31, 1, 30, 0, h=1, us=500000)),
    ("2010-12-31T01:30:00", dtz(2010, 12, 31, 1, 30, 0, h=11)),
    ("2024-01-01", dtz(2024, 1, 1, 0, 0, 0, h=11)),
    ("2024-01-01 10:00:00Z", dtz(2024, 1, 1, 10, 0, 0, h=11)),          # HL73: the 'Z' is a literal
    ("Fri, 31 Dec 2010 01:30:00 GMT", dtz(2010, 12, 31, 1, 30, 0, h=11)),
    ("  ", None),
    ("2010-12-31T01:30:00.1234567+05:45", dtz(2010, 12, 31, 1, 30, 0, h=5, m=45, t=1234567)),   # all 7 (#407)
    ("2010-12-31T01:30-0330", dtz(2010, 12, 31, 1, 30, 0, h=-3, m=-30)),
])
def test_from_text(text, expected):
    got = ev(f'DateTimeZone.FromText("{text}")')
    assert got == expected and getattr(got, "offset_minutes", None) == getattr(expected, "offset_minutes", None)


def test_from_text_errors():
    e = err('DateTimeZone.FromText("x")')
    assert (e.reason, e.message) == ("DataFormat.Error", "We couldn't parse the input provided as a DateTimeZone value.")
    e = err('DateTimeZone.FromText("a", [Format = "yyyy", Other = 1])')
    assert (e.reason, e.message) == ("Parameter.Error", "We don't support the option 'Other'.")
    assert ev("DateTimeZone.FromText(null)") is None


ZT = "#datetimezone(2010,12,31,1,30,25,2,0)"


@pytest.mark.parametrize("expr,expected", [                               # h_dtz_totext
    (f"DateTimeZone.ToText({ZT})", "12/31/2010 1:30:25 AM +02:00"),
    (f'DateTimeZone.ToText({ZT}, null, "en-AU")', "31/12/2010 1:30:25 AM +02:00"),
    (f'DateTimeZone.ToText({ZT}, [Format = "O", Culture = "en-US"])', "2010-12-31T01:30:25.0000000+02:00"),
    (f'DateTimeZone.ToText({ZT}, "YYYY-MM-DDThh:mm:ss+hh:mm")', "2010-12-31T01:30:25+02:00"),
    (f'DateTimeZone.ToText({ZT}, "YYYY-MM-DDThh:mm:ssZ")', "2010-12-31T01:30:25+02:00"),
    ("DateTimeZone.ToText(null)", None),
    (f"Text.From({ZT})", "12/31/2010 1:30:25 AM +02:00"),
    (f'DateTimeZone.ToText({ZT}, [Format = "yyyy-MM-dd HH:mm zzz"])', "2010-12-31 01:30 +02:00"),
    (f'DateTimeZone.ToText({ZT}, "o")', "2010-12-31T01:30:25.0000000+02:00"),
    (f'DateTimeZone.ToText({ZT}, "D", "en-US")', "Friday, December 31, 2010"),
])
def test_to_text(expr, expected):
    assert ev(expr) == expected


def test_to_text_errors():
    e = err(f'DateTimeZone.ToText({ZT}, "%")')
    assert (e.reason, e.message) == ("Expression.Error", "The output DateTimeZone format specified isn't supported.")
    e = err(f'DateTimeZone.ToText({ZT}, [Format = "yyyy", Culture = "en-US"], "en-US")')
    assert e.reason == "Parameter.Error" and e.message.startswith("Two cultures were passed")
    assert err("DateTimeZone.ToText(#datetime(2024,1,1,0,0,0))").message == \
        "We cannot convert the value #datetime(2024, 1, 1, 0, 0, 0) to type DateTimeZone."


def test_a_select_sources_failure_ends_the_transformed_list():           # HL37 (code): not an item's error
    with pytest.raises(MError) as e:
        t = ev('Table.FromList(List.Transform(List.Select({1, error "x", 2}, each _ > 0), each _), '
               'Splitter.SplitByNothing())')
        force_table(t, errors_as_null=False)
    assert e.value.message == "x"


def test_switch_zone_truncates_the_scaled_hours():                       # HL82 (code): (int)(hours × 60) + minutes
    assert ev(f"DateTimeZone.ZoneMinutes(DateTimeZone.SwitchZone({Z}, 0.01))") == 0          # 0.6 minutes
    assert ev(f"DateTimeZone.ZoneMinutes(DateTimeZone.SwitchZone({Z}, -0.025, 0))") == -1    # -1.5 minutes


@pytest.mark.parametrize("fmt,expected", [                                # HL75 (.NET): u and r are written in UTC
    ("u", "2010-12-30 23:30:25Z"), ("r", "Thu, 30 Dec 2010 23:30:25 GMT"), ("s", "2010-12-31T01:30:25"),
    ("%z", "+2"), ("zz", "+02"), ("zzz", "+02:00"), ("%K", "+02:00"),
])
def test_to_text_standard_and_offset_formats(fmt, expected):
    assert ev(f'DateTimeZone.ToText({ZT}, "{fmt}")') == expected


def test_a_lone_k_is_no_standard_format():                                # .NET: one letter is a standard format
    assert err(f'DateTimeZone.ToText({ZT}, "K")').message == "The output DateTimeZone format specified isn't supported."


# --- the outside review's fixes (2026-12-02) ------------------------------------------------------------------------

def test_a_tables_and_a_functions_type_is_their_own():                   # TableValue.Type: one object per value
    assert ev('let t = #table({"a"}, {{1}}) in Value.Type(t) = Value.Type(t)') is True
    assert ev("let f = (x) => x in Value.Type(f) = Value.Type(f)") is True
    assert ev('Value.Type(#table({"a"}, {})) = Value.Type(#table({"a"}, {}))') is False


def test_nested_transform_reads_only_the_item_asked():                   # HL36
    assert ev("let f = (x) => if x = 0 then @f(x) else x in List.Transform(List.Transform({0, 1}, f), "
              "each _ * 2){1}") == 2
    assert err('List.Transform(List.Transform({1, 2}, each if _ = 2 then error "y" else _), each _){1}').message == "y"


def test_to_local_past_the_calendar_is_refused():
    e = refusal("DateTimeZone.ToLocal(#datetimezone(9999,12,31,23,30,0,0,0))", time_zone=dt.timezone(dt.timedelta(hours=1)))
    assert "isn't supported yet" in e.message


def test_to_text_record_without_format_takes_its_culture_as_given():     # HL76: case-insensitive, unresolved
    assert ev(f'DateTimeZone.ToText({ZT}, [Culture = "en-au"])') == "31/12/2010 1:30:25 AM +02:00"
    assert ev(f'DateTimeZone.ToText({ZT}, [], "EN-AU")') == "31/12/2010 1:30:25 AM +02:00"
    assert "process culture" in refusal(f'DateTimeZone.ToText({ZT}, [Culture = "xx-bogus"])').message


def test_capital_u_is_no_datetimezone_format():                          # .NET: DateTimeOffset has no "U"
    assert err(f'DateTimeZone.ToText({ZT}, "U")').message == "The output DateTimeZone format specified isn't supported."


def test_the_machines_zone_from_a_copied_localtime(monkeypatch, tmp_path):
    import os

    from pbix_mcp.m import helpers
    copy = tmp_path / "localtime"
    copy.write_bytes(open("/usr/share/zoneinfo/Australia/Sydney", "rb").read())
    real_realpath, real_open = os.path.realpath, open
    monkeypatch.setattr(os.path, "realpath", lambda p: str(copy) if p == "/etc/localtime" else real_realpath(p))
    monkeypatch.setattr("builtins.open", lambda p, *a, **k: real_open(copy if p == "/etc/localtime" else p, *a, **k))
    zone = helpers._local_zone()
    assert dt.datetime(2024, 7, 1, 12, tzinfo=zone).utcoffset() == dt.timedelta(hours=10)   # winter, not today's
