"""Record.FieldNames, the Number constants, List.Distinct, Table.ToRecords, Table.Column, Value.ReplaceType,
Number.Random(Between), DateTimeZone/DateTime.FromFileTime, Number.IntegerDivide and Date.AddDays
(pbix_mcp.m.helpers2): Power Query's rules (pivot-studio #105, the sixth batch, audit rules HX1-HX66). Expected values
are Desktop 2.157's answers measured on Windows (AUS Eastern Standard Time) on 2026-12-03 (pivot-studio's m-desktop
fixtures x_*), or worked out by hand from the rule; none is computed by the code under test."""
import datetime as dt
import math
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest

from pbix_mcp.m import MError, evaluate
from pbix_mcp.m import ticks as TK
from pbix_mcp.m.evaluate import force_table
from pbix_mcp.m.values import DoubleDecimal, Table
from tests.tick_values import ticked  # #407: expected values as M's tick types

SYDNEY = ZoneInfo("Australia/Sydney")
NOW = dt.datetime(2026, 12, 3, 1, 2, 3, tzinfo=dt.timezone.utc)


def ev(expr: str, **kw):
    kw.setdefault("time_zone", SYDNEY)
    kw.setdefault("now_utc", NOW)
    return evaluate(expr, **kw)


def err(expr: str, **kw) -> MError:
    with pytest.raises(MError) as e:
        v = ev(expr, **kw)
        if isinstance(v, Table):
            force_table(v, errors_as_null=False)
        elif isinstance(v, list):
            len(v)
    return e.value


# --- Record.FieldNames ----------------------------------------------------------------------------------------------

def test_hx2_field_names_in_order_reading_no_value():
    assert ev('Record.FieldNames([b = 1, a = error "x"])') == ["b", "a"]


def test_hx1_field_names_not_nullable():
    assert err("Record.FieldNames(null)").message == "We cannot convert the value null to type Record."
    assert err("Record.FieldNames({})").message == "We cannot convert a value of type List to type Record."


def test_hx3_field_names_past_the_end():
    assert "enough elements" in err("Record.FieldNames([a = 1]){1}").message


# --- the constants --------------------------------------------------------------------------------------------------

def test_hx6_constants():
    assert ev("Number.NaN = Number.NaN") is False
    assert ev("Number.PositiveInfinity") == math.inf and ev("Number.NegativeInfinity") == -math.inf
    assert ev("Number.Epsilon") == 5e-324 and ev("Number.Epsilon / 2") == 0


# --- List.Distinct --------------------------------------------------------------------------------------------------

def test_hx10_distinct_default_equality_kinds_never_equal():
    assert ev('List.Distinct({1, 1.0, "1", true, null, null, "a", "A"})') == [1, "1", True, None, "a", "A"]


def test_hx15_first_occurrence_in_source_order():
    assert ev('List.Distinct({"b", "a", "b", "c", "a"})') == ["b", "a", "c"]


def test_hx18_every_nan_kept_negative_zero_merges():
    assert ev("List.Count(List.Distinct({Number.NaN, Number.NaN, 0}))") == 3
    assert ev("let nz = -1 / Number.PositiveInfinity in 1 / List.Distinct({nz, 0}){0}") == -math.inf
    assert ev("let nz = -1 / Number.PositiveInfinity in List.Count(List.Distinct({nz, 0}))") == 1


def test_hx10_records_by_name_in_any_order_lists_item_by_item():
    assert ev("List.Count(List.Distinct({{1, 2}, {1, 2}, [a = 1, b = 2], [b = 2, a = 1]}))") == 2


def test_hx11_key_selector_first_kept():
    assert ev('List.Distinct({[k = 1, v = "x"], [k = 1, v = "y"]}, each [k]){0}[v]') == "x"


def test_hx12_library_comparer():
    assert ev('List.Distinct({"a", "A", "b"}, Comparer.OrdinalIgnoreCase)') == ["a", "b"]
    assert ev('List.Count(List.Distinct({"a", "A"}, {each _, Comparer.OrdinalIgnoreCase}))') == 1


def test_hx13_custom_comparer_refused_at_the_call():
    for expr in ("List.Distinct({1}, (x, y) => x = y)", "List.Distinct({1}, {each _, (x, y) => x = y})",
                 "List.Distinct({1, 2}, () => 1)"):
        assert err(expr).message == "A custom comparer cannot be used in this context.", expr


def test_hx14_comparer_formats():
    for expr in ('List.Distinct({1}, "x")', "List.Distinct({1}, {each _})", "List.Distinct({1}, {each _, null})"):
        assert err(expr).message == "The specified comparer doesn't have the correct format.", expr
    assert err("List.Distinct({1}, {each _, 1})").message == "We cannot convert the value 1 to type Function."


def test_hx14_pair_selector_whatever_its_parameter_count():
    assert "arguments were passed" in err('List.Count(List.Distinct({"a", "b"}, {(x, y) => 1, Comparer.Ordinal}))').message


def test_hx16_an_error_item_ends_the_enumeration():
    assert ev('List.Distinct({1, error "x"}){0}') == 1
    assert err('List.Count(List.Distinct({1, error "x"}))').message == "x"


def test_hx19_hashing_reads_nested_items():
    assert err('List.Count(List.Distinct({{1}, {2, error "e"}}))').message == "e"
    assert err('List.Count(List.Distinct({[a = 1], [a = 2, b = error "e"]}))').message == "e"


def test_hx16_key_selector_reads_only_the_key():
    assert ev('List.Count(List.Distinct({[k = 1, v = error "e"], [k = 1, v = 2]}, each [k]))') == 1


def test_hx8_distinct_not_nullable():
    assert err("List.Distinct(null)").message == "We cannot convert the value null to type List."


# --- Table.ToRecords, Table.Column ----------------------------------------------------------------------------------

T = '#table({"a", "b"}, {{1, error "x"}, {2, 3}})'


def test_hx24_to_records_rows_in_order():
    assert ev(f"List.Count(Table.ToRecords({T}))") == 2
    assert ev(f"Table.ToRecords({T}){{1}}[b]") == 3


def test_hx25_an_error_cell_fails_only_its_field():
    assert ev(f"Table.ToRecords({T}){{0}}[a]") == 1
    assert err(f"Table.ToRecords({T}){{0}}[b]").message == "x"


def test_hx23_to_records_not_nullable():
    assert err("Table.ToRecords(null)").message == "We cannot convert the value null to type Table."


def test_hx30_column_missing_at_the_call_with_its_name():
    e = err(f'Table.Column({T}, "z")')
    assert (e.message, e.detail) == ("The column 'z' of the table wasn't found.", "z")
    assert err(f'Table.Column({T}, "A")').message == "The column 'A' of the table wasn't found."


def test_hx31_column_items_error_per_cell():
    assert ev(f'Table.Column({T}, "a")') == [1, 2]
    assert err(f'Table.Column({T}, "b"){{0}}').message == "x"
    assert ev(f'List.Count(Table.Column({T}, "b"))') == 2


def test_hx28_column_arguments():
    assert err(f"Table.Column({T}, 1)").message == "We cannot convert the value 1 to type Text."
    assert err('Table.Column(null, "a")').message == "We cannot convert the value null to type Table."


# --- Value.ReplaceType ----------------------------------------------------------------------------------------------

SAME = "We cannot convert the specified value to the specified type."


def test_hx34_any_fails_for_every_value():
    assert err("Value.ReplaceType(1, type any)").message == "We cannot convert the value 1 to type Any."
    assert err("Value.ReplaceType({1}, type any)").message == "We cannot convert a value of type List to type Any."


def test_hx35_primitives():
    assert err("Value.ReplaceType(1, type nullable number)").message == SAME
    assert err("Value.ReplaceType(1, type text)").message == "We cannot convert the value 1 to type Text."
    assert err("Value.ReplaceType(null, type nullable number)").message == \
        "We cannot convert the value null to type Number."
    assert ev("Value.ReplaceType(null, type null)") is None
    assert ev("Value.ReplaceType(2, type number)") == 2


def test_hx35_a_facet_type_is_carried_ty31():
    # was refused until the value could carry its type; now it does (TY31, measured: x_replace_type_primitive)
    assert ev("Value.Type(Value.ReplaceType(1, Int64.Type)) = Int64.Type") is True


def test_hx41_type_value_text():
    assert err("Value.ReplaceType(type number, type text)").message == "We cannot convert Type to Text type."
    assert ev("Value.ReplaceType(type number, type type) = type number") is True


def test_hx37_record_renamed_by_position_values_unread():
    assert ev("Record.FieldNames(Value.ReplaceType([a = 1, b = 2], type [x = number, y = text]))") == ["x", "y"]
    assert ev('Value.ReplaceType([a = error "e", b = 2], type [x = number, y = number])[y]') == 2


def test_hx37_record_type_must_be_closed_same_count_none_optional():
    for t in ("type [x = number, y = number]", "type [x = number, ...]", "type [optional x = number]", "type record"):
        assert err(f"Value.ReplaceType([a = 1], {t})").message == SAME, t


def test_hx42_record_type_is_the_given_object():
    assert ev("let ty = type [x = number] in Value.Type(Value.ReplaceType([a = 1], ty)) = ty") is True


def test_hx38_table_renamed_and_retyped():
    assert ev('Table.ColumnNames(Value.ReplaceType(#table({"a", "b"}, {{1, 2}}), type table [p = text, q = text]))') \
        == ["p", "q"]
    assert ev('Table.Schema(Value.ReplaceType(#table({"a"}, {{1}}), type table [p = text])){0}[TypeName]') == "Text.Type"
    assert err('Value.ReplaceType(#table({"a"}, {{1}}), type table)').message == SAME


def test_hx39_functions():
    assert err("Value.ReplaceType((x) => x, type function)").message == \
        "Function.Type is abstract and has no defined parameters."
    assert err("Value.ReplaceType((x) => x, type function (a as any, b as any) as any)").message == SAME
    assert err("Value.ReplaceType((x, optional y) => x, type function (a as any, b as any) as any)").message == SAME


def test_hx33_type_not_nullable():
    assert err("Value.ReplaceType(1, null)").message == "We cannot convert the value null to type Type."


# --- Number.Random ----------------------------------------------------------------------------------------------

def test_hx43_random_in_unit_interval():
    assert all(0 <= ev("Number.Random()") < 1 for _ in range(50))


def test_hx45_random_between():
    assert ev("Number.RandomBetween(3, 3)") == 3
    e = err("Number.RandomBetween(10, 5)")
    assert (e.message, e.detail) == ("The 'top' argument cannot be less than 'bottom'.", 5)
    assert err("Number.RandomBetween(null, 5)").message == "We cannot convert the value null to type Number."


def test_hx43_volatile_guard():
    assert "volatile" in err("Number.Random()", throw_on_volatile_functions=True).message


# --- FromFileTime ---------------------------------------------------------------------------------------------------

def test_hx50_from_file_time_local_with_true_offset():
    v = ev("DateTimeZone.FromFileTime(133541100000000000)")
    assert v == ticked(dt.datetime(2024, 3, 5, 22, 0, tzinfo=dt.timezone(dt.timedelta(hours=11))))
    a = ev("DateTimeZone.FromFileTime(133568910000000000)")       # the repeated hour: daylight, then standard
    b = ev("DateTimeZone.FromFileTime(133568946000000000)")
    assert (a.utcoffset(), b.utcoffset()) == ((dt.timedelta(hours=11), dt.timedelta(hours=10)))
    assert a.clock == b.clock == ticked(dt.datetime(2024, 4, 7, 2, 30))


def test_hx48_from_file_time_exact_int64():
    assert err("DateTimeZone.FromFileTime(1.5)").message == "The number is out of range of a 64 bit integer value."
    v = ev("DateTimeZone.FromFileTime(129876402529842245)")          # a decimal-kind literal, exact
    assert v.clock == TK.MDateTime(ticked(dt.datetime(2012, 7, 25, 7, 50, 52, 984224)).ticks + 5)     # every tick (#407, TK35)


def test_hx49_from_file_time_range():
    for n in ("-1", "2650467744000000000"):
        e = err(f"DateTimeZone.FromFileTime({n})")
        assert (e.reason, e.message) == ("DataFormat.Error", "We couldn't convert to DateTimeZone.")
    assert err("DateTime.FromFileTime(-1)").message == "We couldn't convert to DateTime."
    assert ev("DateTimeZone.FromFileTime(null)") is None


def test_hx52_datetime_from_file_time_is_the_wall_time():
    assert ev("DateTime.FromFileTime(133541100000000000)") == ticked(dt.datetime(2024, 3, 5, 22, 0))


# --- Number.IntegerDivide -------------------------------------------------------------------------------------------

def test_hx56_truncates_toward_zero():
    assert [ev(f"Number.IntegerDivide({a}, {b})") for a, b in ((7, 2), (-7, 2), (7, -2), (7.5, 2), (7, 2.5))] == \
        [3, -3, -3, 3, 2]


def test_hx56_double_floating_error_and_edges():
    assert ev("Number.IntegerDivide(0.3, 0.1)") == 2
    assert ev("1 / Number.IntegerDivide(1, -2)") == -math.inf
    assert math.isnan(ev("Number.IntegerDivide(5, 0)"))
    assert math.isnan(ev("Number.IntegerDivide(Number.PositiveInfinity, 1)"))
    assert ev("Number.IntegerDivide(5, Number.PositiveInfinity)") == 0


def test_hx57_decimal_is_exact():
    v = ev("Number.IntegerDivide(0.3, 0.1, Precision.Decimal)")
    assert isinstance(v, DoubleDecimal) and v == 3
    assert ev("Number.IntegerDivide(-7, 2, Precision.Decimal)") == -3
    assert math.isnan(ev("Number.IntegerDivide(5, 0, Precision.Decimal)"))
    assert ev("Number.IntegerDivide(79000000000000000000000000000, 0.5, Precision.Decimal)") == math.inf
    assert err("Number.IntegerDivide(Number.NaN, 2, Precision.Decimal)").message == \
        "The number is out of range of a decimal value."


def test_hx54_null_before_the_enum_check():
    assert ev("Number.IntegerDivide(null, 2, 7)") is None
    assert "Precision.Type" in err("Number.IntegerDivide(5, 2, 7)").message
    assert ev("Number.IntegerDivide(7, 2, 1.0)") == 3


# --- Date.AddDays ---------------------------------------------------------------------------------------------------

def test_hx62_add_days_keeps_kind_and_offset():
    assert ev("Date.AddDays(#date(2024,2,28), 1)") == ticked(dt.date(2024, 2, 29))
    assert ev("Date.AddDays(#datetime(2024,2,28,23,30,15), 1)") == ticked(dt.datetime(2024, 2, 29, 23, 30, 15))
    v = ev("Date.AddDays(#datetimezone(2024,4,6,12,0,0,11,0), 1)")   # across the DST change: no re-zoning
    assert v == ticked(dt.datetime(2024, 4, 7, 12, tzinfo=dt.timezone(dt.timedelta(hours=11))))
    assert v.utcoffset() == (dt.timedelta(hours=11))


def test_hx59_day_count_converted_even_for_a_null_date():
    assert ev("Date.AddDays(null, 1)") is None
    assert err("Date.AddDays(null, null)").message == "We cannot convert the value null to type Number."
    assert err("Date.AddDays(#date(2024,1,1), 1.5)").message == "The number is out of range of a 32 bit integer value."


def test_hx63_out_of_range_texts():
    assert err("Date.AddDays(#date(9999,12,31), 1)").message.startswith("The Date operation failed")
    assert err("Date.AddDays(#datetime(1,1,1,0,0,0), -1)").message.startswith("The DateTime operation failed")
    assert err("Date.AddDays(#datetimezone(9999,12,31,0,0,0,0,0), 1)").message.startswith("The Date operation failed")


def test_hx65_other_kinds():
    for v in ("#time(1,0,0)", '"2024-01-01"', "1"):
        assert err(f"Date.AddDays({v}, 1)").message == "The Date value must contain the Date component.", v


def test_hx16_an_enumeration_failure_fails_table_from_list():
    """Measured 2026-12-03 (x_distinct_errors row 7): the error ends the enumeration, so the table fails; the same
    for List.Select (M20); List.Transform's error is one item's (HL32), a row of its own."""
    for lst in ('List.Distinct({1, error "x", 2})', 'List.Select({1, error "x", 2}, each true)'):
        assert err(f"Table.RowCount(Table.FromList({lst}, Splitter.SplitByNothing()))").message == "x", lst
    # h_list_transform row 6 (measured 2026-12-02): List.Transform's item errors fail it too, each as its row's
    assert err('Table.RowCount(Table.FromList(List.Transform({1, 0}, each 1 / _ + (error "z")), '
               'Splitter.SplitByNothing()))').message == "z"
    assert ev('Table.RowCount(Table.FromList(List.Transform({1, 2}, each _), Splitter.SplitByNothing()))') == 2


def test_review_2026_12_03_findings():
    # Value.ReplaceType keeps a library Comparer's settings (Opus): OrdinalIgnoreCase stays case-blind
    assert ev('List.Count(List.Distinct({"a", "A"}, Value.ReplaceType(Comparer.OrdinalIgnoreCase, '
              'type function (x as any, y as any) as number)))') == 1
    # a 29-digit decimal quotient isn't rounded to Python's default 28 digits (Sol)
    assert ev('Number.IntegerDivide(12345678901234567890123456789, 1, Precision.Decimal)').decimal == \
        Decimal("12345678901234567890123456789")
