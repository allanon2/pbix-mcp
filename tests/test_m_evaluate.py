"""The M evaluator (pbix_mcp.m.evaluate, library, load): language semantics from the
M specification, conversions from Microsoft's function reference, and this
package's own Enter-data M evaluated back to the rows it was built from."""
import datetime as dt
import math

import pytest

from pbix_mcp.builder import _build_enter_data_m
from pbix_mcp.m import LIBRARY_NAMES, CellError, MError, Record, Refusal, Table, evaluate, force_table
from pbix_mcp.m import ticks as T
from pbix_mcp.m.library import number_from_text
from pbix_mcp.m.load import load_rows, model_value
from tests.tick_values import ticked  # #407: expected values as M's tick types


class TestLanguage:
    def test_arithmetic_and_text(self):
        assert evaluate("1 + 2 * 3") == 7
        assert evaluate('"a" & "b"') == "ab"
        assert evaluate("{1, 2} & {3}") == [1, 2, 3]
        assert evaluate("null + 1") is None
        assert evaluate("1 / 0") == float("inf")

    def test_predefined_constants_cannot_be_shadowed(self):
        # pivot-studio #355: #date, #table, #infinity... are literals, not names a #"#date" variable can rebind.
        assert evaluate('let #"#date" = (y, m, d) => 5 in #date(2020, 1, 2)') == ticked(dt.date(2020, 1, 2))
        assert evaluate('let #"#infinity" = 1 in #infinity') == ticked(float("inf"))
        assert math.isnan(evaluate('let f = (#"#nan") => #nan in f(1)'))
        assert evaluate('[#"#time" = 1, x = #time(1, 2, 3)][x]') == ticked(dt.time(1, 2, 3))
        assert evaluate('let #"#date" = 7 in #"#date"') == 7          # the quoted name is still a variable

    @pytest.mark.parametrize("word", ["#shared", "#sections"])
    def test_shared_and_sections_are_keywords_no_binding_shadows(self, word):
        # TextTokens.cs reads them as TokenType.HashShared / HashSections, and DocumentReader.cs builds their own
        # expressions (ReadSharedExpression, ReadSectionsExpression), never an identifier lookup: a #"#shared"
        # binding in scope doesn't shadow the record (#378)
        for expr in (word, f'let #"{word}" = 1 in {word}', f'[#"{word}" = 1, x = {word}][x]'):
            assert evaluate(f"({expr}) is record") is True
        assert evaluate(f'let #"{word}" = 1 in #"{word}"') == 1

    def test_a_hex_literal_wraps_at_64_bits(self):
        # pivot-studio #356: 17 hex digits wrap as Power Query's ulong accumulator does; 16 stay exact.
        # Past 2^52 a hex literal is a decimal (audit N2): its decimal exact, its double 2^64.
        assert evaluate("0xFFFFFFFFFFFFFFFF").decimal == 2 ** 64 - 1
        assert evaluate("0x1FFFFFFFFFFFFFFFF").decimal == 2 ** 64 - 1
        assert evaluate("0x1FFFFFFFFFFFFFFFF") == 2.0 ** 64
        assert evaluate("0x10000000000000000") == 0

    def test_let_is_lazy_and_unused_steps_never_run(self):
        assert evaluate('let a = error "never", b = 2 in b') == 2

    def test_a_step_that_refers_to_itself_is_an_error(self):
        with pytest.raises(MError) as e:        # #398: RecordInstruction.Force's text
            evaluate("let a = a + 1 in a")
        assert (e.value.reason, e.value.message) == ("Expression.Error", "A cyclic reference was encountered during evaluation.")

    def test_record_fields_see_each_other(self):
        assert evaluate("[a = 1, b = a + 1][b]") == 2

    def test_logical_operators_with_null(self):
        assert evaluate("null and false") is False
        assert evaluate("null and true") is None
        assert evaluate("null or true") is True
        assert evaluate("false and (error \"skipped\")") is False

    def test_functions_and_each(self):
        assert evaluate("let f = (x, optional y) => x + (y ?? 10) in f(1) + f(1, 2)") == 14
        assert evaluate("let f = each _ * 2 in f(4)") == 8
        with pytest.raises(MError, match="arguments"):
            evaluate("((x) => x)()")

    def test_if_needs_a_logical(self):
        assert evaluate('if 1 = 1 then "y" else "n"') == "y"
        with pytest.raises(MError):
            evaluate("if 1 then 2 else 3")

    def test_try(self):
        r = evaluate('try error "boom"')
        assert r["HasError"] is True and r["Error"]["Message"] == "boom"
        assert evaluate('try error "boom" otherwise 5') == 5
        assert evaluate("try 1")["Value"] == 1

    def test_lists_and_ranges(self):
        assert evaluate("{1..3, 7}") == [1, 2, 3, 7]
        assert evaluate("{1, 2}{1}") == 2
        assert evaluate("{1}{5}?") is None
        with pytest.raises(MError, match="enough elements"):
            evaluate("{1}{5}")

    def test_metadata_does_not_change_the_value(self):
        assert evaluate('"C:\\x.json" meta [IsParameterQuery = true]') == "C:\\x.json"

    def test_as_and_is(self):
        assert evaluate("1 is number") is True
        assert evaluate("null is nullable text") is True
        with pytest.raises(MError):
            evaluate('"x" as number')

    def test_unknown_names_are_errors_and_resolve_finds_queries(self):
        with pytest.raises(MError, match="wasn't recognized"):
            evaluate("Web.Page")
        assert evaluate("Other + 1", resolve=lambda name: {"Other": 41}[name]) == 42

    def test_section_documents(self):
        s = evaluate("section S; A = B + 1; shared B = 2;")
        assert isinstance(s, Record) and s["A"] == 3

    def test_tables_by_key_and_position(self):
        t = '#table({"Item", "Data"}, {{"a", 1}, {"b", 2}})'
        assert evaluate(t + '{[Item = "b"]}[Data]') == 2
        assert evaluate(t + "{0}[Item]") == "a"
        assert evaluate(t + "[Data]") == [1, 2]
        with pytest.raises(MError, match="didn't match"):
            evaluate(t + '{[Item = "z"]}')


class TestConversions:
    """Microsoft's function reference: Number.FromText's "15", "3,423.10", "5.0E-10"; Number.From("12.3%") = 0.123;
    Int64.From and Currency.From round half to even; Logical.FromText takes "true"/"false" in any case."""

    @pytest.mark.parametrize("text, value", [
        ("15", 15), ("3,423.10", 3423.1), ("5.0E-10", 5e-10), ("12.3%", 0.123), ("-7", -7), (" 42 ", 42),
        (".5", 0.5), ("$356,981", 356981), ("1,234,567", 1234567),
    ])
    def test_number_text(self, text, value):
        assert number_from_text(text, "en-US") == pytest.approx(value)

    @pytest.mark.parametrize("text", ["abc", "1.2.3", "$", "1 234", "0x10", "(-5)", "(5", "-$-5"])
    def test_not_numbers(self, text):
        with pytest.raises(MError) as e:
            number_from_text(text, "en-US")
        assert e.value.reason == "DataFormat.Error"

    def transform(self, cells, type_, culture='"en-US"', **kw):
        m = (f'Table.TransformColumnTypes(#table({{"c"}}, {{{", ".join("{" + c + "}" for c in cells)}}}), '
             f'{{{{"c", {type_}}}}}, {culture})')
        return [row[0] for row in evaluate(m, **kw).rows]

    def test_int64_rounds_half_to_even(self):
        assert self.transform(['"2.5"', '"3.5"', '"-2.5"', '"7"'], "Int64.Type") == [2, 4, -2, 7]

    def test_currency_keeps_four_places_half_to_even(self):
        assert self.transform(['"1.23455"', '"1.23465"', '"$1,000"'], "Currency.Type") == [1.2346, 1.2346, 1000]

    def test_percentage(self):
        assert self.transform(['"10%"', '"0.25"'], "Percentage.Type") == pytest.approx([0.1, 0.25])

    def test_datetime_iso_and_en_us(self):
        assert self.transform(['"2026-09-01 00:00:00"', '"11/20/2015 10:59"', '"1/2/2024 3:04:05 PM"'],
                              "type datetime") == ticked([dt.datetime(2026, 9, 1), dt.datetime(2015, 11, 20, 10, 59),
                                                   dt.datetime(2024, 1, 2, 15, 4, 5)])

    def test_logical(self):
        assert self.transform(['"TRUE"', '"false"'], "type logical") == [True, False]

    def test_a_failed_cell_keeps_its_row(self):
        t = evaluate('Table.TransformColumnTypes(#table({"c"}, {{"1"}, {"x"}, {null}}), {{"c", Int64.Type}})')
        assert len(t.rows) == 3 and isinstance(t.rows[1][0], CellError)
        assert force_table(t, errors_as_null=True) == [[1], [None], [None]]
        with pytest.raises(MError) as e:
            force_table(t, errors_as_null=False)
        assert e.value.reason == "DataFormat.Error"

    def test_another_culture_is_an_error_not_a_guess(self):
        # the cell that needs the culture's data refuses it, and a refusal is no cell error: the step is refused (#399)
        with pytest.raises(Refusal) as e:
            self.transform(['"1,5"'], "type number", '"de-DE"')
        assert e.value.message == "Parsing a number in the culture 'de-DE' isn't supported yet."

    def test_en_au_reads_day_first(self):
        # As a Desktop refresh reads them with an explicit "en-AU" culture.
        assert self.transform(['"20/11/2015 10:59:30 pm"', '"5/1/2015"', '"20/11/15"', '"20-11-2015 10:59"',
                               '"20.11.2015"', '"2015/11/20"', '"Friday, 20 November 2015 10:59:30 AM"'],
                              "type datetime", '"en-AU"') == ticked([
            dt.datetime(2015, 11, 20, 22, 59, 30), dt.datetime(2015, 1, 5), dt.datetime(2015, 11, 20),
            dt.datetime(2015, 11, 20, 10, 59), dt.datetime(2015, 11, 20), dt.datetime(2015, 11, 20),
            dt.datetime(2015, 11, 20, 10, 59, 30)])
        assert self.transform(['"20/11/49"', '"20/11/50"'], "type date", '[Culture="en-AU"]') == ticked([
            dt.date(2049, 11, 20), dt.date(1950, 11, 20)])

    @pytest.mark.parametrize("text, culture", [("11/20/2015", "en-AU"), ("20/11/2015", "en-US"),
                                               ("Saturday, 20 November 2015", "en-AU"), ("20/11/2015 24:00", "en-AU")])
    def test_a_date_in_the_other_order_or_a_wrong_day_name_is_an_error(self, text, culture):
        [cell] = self.transform([f'"{text}"'], "type datetime", f'"{culture}"')
        assert isinstance(cell, CellError) and cell.error.reason == "DataFormat.Error"

    def test_en_us_reads_dashes_dots_and_its_long_date(self):
        assert self.transform(['"11-20-2015"', '"11.20.2015"', '"2015/11/20"', '"Friday, November 20, 2015"'],
                              "type datetime") == ticked([dt.datetime(2015, 11, 20)] * 4)

    def test_en_au_writes_day_first_with_a_two_digit_month(self):
        cells = ['#datetime(2015, 1, 5, 13, 5, 9)', '#date(5, 1, 1)', '1234.5']
        assert self.transform(cells, "type text", '"en-AU"') == ["5/01/2015 1:05:09 PM", "1/01/0005", "1234.5"]
        assert self.transform(cells, "type text") == ["1/5/2015 1:05:09 PM", "1/1/0005", "1234.5"]

    def test_en_au_reads_numbers_as_en_us(self):
        assert self.transform(['"$1,000"', '"(1,000)"', '"12.5%"'], "type number", '"en-AU"') == [1000, -1000, 0.125]

    def test_the_lenient_forms_a_refresh_reads(self):
        # Each as a Desktop refresh read it on 2026-10-24 (pivot-studio #189): a time alone is today's, a day and
        # month this year's, a month and year the 1st. "Now" is the engine's clock in its zone (17:00 in Sydney).
        from zoneinfo import ZoneInfo
        kw = dict(now_utc=dt.datetime(2026, 10, 24, 6, 0, tzinfo=dt.timezone.utc), time_zone=ZoneInfo("Australia/Sydney"))
        texts = ["20-11-15", "20.11.15", "20/11/15 10:59", "Fri, 20 Nov 2015", "Friday 20 November 2015",
                 "2015.11.20", "2015-11-20 10:59 PM", "20/11/2015 10:59:30.5", "10:59", "Nov 2015", "20 Nov"]
        assert self.transform([f'"{t}"' for t in texts], "type datetime", '"en-AU"', **kw) == ticked([
            dt.datetime(2015, 11, 20), dt.datetime(2015, 11, 20), dt.datetime(2015, 11, 20, 10, 59),
            dt.datetime(2015, 11, 20), dt.datetime(2015, 11, 20), dt.datetime(2015, 11, 20),
            dt.datetime(2015, 11, 20, 22, 59), dt.datetime(2015, 11, 20, 10, 59, 30, 500000),
            dt.datetime(2026, 10, 24, 10, 59), dt.datetime(2015, 11, 1), dt.datetime(2026, 11, 20)])
        assert self.transform(['"11-20-15"', '"Fri, Nov 20, 2015"'], "type datetime") == ticked([dt.datetime(2015, 11, 20)] * 2)
        assert self.transform(['"20 Nov"', '"20.11.15"'], "type date", '"en-AU"') == ticked([dt.date(2026, 11, 20),
                                                                                      dt.date(2015, 11, 20)])

    def test_a_time_after_a_month_name_and_a_short_year(self):
        # .NET's DateTime.TryParse (not a Desktop refresh): the date's numbers are spent once it is read, and a
        # second AM/PM after a number is skipped with that number ("10 PM,5 PM" is 22:00); a second AM/PM on its
        # own ("10:59 PM PM") fails.
        cells = self.transform(['"20/Nov/15 5 PM"', '"20 Nov 15 10:59"', '"20/11/2015 10 PM,5 PM"',
                                '"20/11/2015 10:59 PM PM"'], "type datetime", '"en-AU"')
        assert cells[:3] == ticked([dt.datetime(2015, 11, 20, 17), dt.datetime(2015, 11, 20, 10, 59),
                             dt.datetime(2015, 11, 20, 22)])
        assert isinstance(cells[3], CellError)

    def test_a_time_zone(self):
        # InstantParser.TryParseDateTime keeps a zoned text only at offset zero, as the engine zone's wall time
        # (AdjustTimeZoneToLocal; Sydney is +11:00 in November); any other offset fails (#385, CV43)
        cells = self.transform(['"2015-11-20 10:59 GMT"', '"2015-11-20T10:59:00Z"', '"20/11/2015 10:59 +10:00"'],
                               "type datetime", '"en-AU"')
        assert cells[:2] == ticked([dt.datetime(2015, 11, 20, 21, 59)] * 2)
        assert isinstance(cells[2], CellError) and cells[2].error.reason == "DataFormat.Error"

    def test_the_invariant_culture(self):
        m = 'Table.PromoteHeaders(#table(2, {{2.5, #date(2015, 1, 5)}, {1, 2}}), [PromoteAllScalars=true, Culture=""])'
        assert evaluate(m).columns == ["2.5", "01/05/2015"]           # a Desktop refresh's names (#189)
        # The invariant culture's TwoDigitYearMax is 2049 (measured on the NUC 2026-12-04, pivot-studio #381), so "15"
        # is 2015 and "50" 1950, as in en-US
        cells = self.transform(['"01/05/15"', '"01/05/49"', '"01/05/50"'], "type date", '""')
        assert cells == [dt.date(2015, 1, 5), dt.date(2049, 1, 5), dt.date(1950, 1, 5)]

    def test_a_missing_column_is_an_error(self):
        with pytest.raises(MError, match="column 'x'"):
            evaluate('Table.TransformColumnTypes(#table({"c"}, {}), {{"x", type text}})')

    def test_an_unrecognized_type_is_an_error(self):
        # CV60 (TTH 166-173): a list, record, table, function, type, null or none target; detail the kind's name
        with pytest.raises(MError, match="The type specified wasn't recognized.") as e:
            evaluate('Table.TransformColumnTypes(#table({"c"}, {}), {{"c", type list}})')
        assert e.value.detail == "List"


class TestTables:
    def test_promote_all_scalars_writes_in_the_query_culture(self):
        m = 'Table.PromoteHeaders(#table(2, {{#date(2015, 1, 5), 2.5}, {1, 2}}), [PromoteAllScalars=true])'
        assert evaluate(m, culture="en-AU").columns == ["5/01/2015", "2.5"]
        assert evaluate(m).columns == ["1/5/2015", "2.5"]
        assert evaluate(m.replace("=true]", '=true, Culture="en-US"]'), culture="en-AU").columns == ["1/5/2015", "2.5"]
        # Without PromoteAllScalars a date isn't promoted, so another default culture changes nothing.
        assert evaluate('Table.PromoteHeaders(#table(2, {{#date(2015, 1, 5), 2.5}}))', culture="en-GB").columns == [
            "Column1", "2.5"]

    def test_from_rows_columns_forms(self):
        assert evaluate('Table.FromRows({{1, 2}})').columns == ["Column1", "Column2"]
        assert evaluate('Table.FromRows({{1, 2}}, {"a", "b"})').columns == ["a", "b"]
        assert evaluate('Table.FromRows({{1, 2}}, type table [a = number, b = text])').columns == ["a", "b"]
        with pytest.raises(MError, match="row 0"):
            evaluate('Table.FromRows({{1}}, {"a", "b"})')

    def test_combine_unions_columns_with_nulls(self):
        t = evaluate('Table.Combine({#table({"a", "b"}, {{1, 2}}), #table({"b", "c"}, {{3, 4}})})')
        assert t.columns == ["a", "b", "c"] and t.rows == [[1, 2, None], [None, 3, 4]]

    def test_library_by_tier(self):
        from pbix_mcp.m import TIERS
        tier = lambda n: {k for k, v in TIERS.items() if v == n}  # noqa: E731
        assert tier(1) == {
            "Binary.FromText", "BinaryEncoding.Base64", "BinaryEncoding.Hex", "Binary.Decompress", "Compression.GZip",
            "Compression.Deflate", "Json.Document", "Table.FromRows", "#table", "Table.TransformColumnTypes",
            # #401: Desktop's other compression kinds and the enum types (pbix_mcp.m.metadata.ENUM_GROUPS)
            "Compression.None", "Compression.Snappy", "Compression.Brotli", "Compression.LZ4", "Compression.Zstandard",
            "BinaryEncoding.Type", "BufferMode.Type", "Compression.Type", "CsvStyle.Type", "ExtraValues.Type",
            "GroupKind.Type", "JoinAlgorithm.Type", "JoinKind.Type", "MissingField.Type", "Order.Type", "Precision.Type",
            "QuoteStyle.Type", "TextEncoding.Type",
            "Table.Combine", "Int64.Type", "Currency.Type", "Percentage.Type", "#infinity", "#nan", "#date", "#datetime",
            "#datetimezone", "#time", "#duration",
            # #105: a date table's functions (pbix_mcp.m.dates)
            "Date.Year", "Date.Month", "Date.Day", "Date.QuarterOfYear", "Date.DayOfWeek", "Date.WeekOfYear",
            "Date.StartOfWeek", "Date.EndOfWeek", "Date.ToText", "Duration.TotalDays", "List.Dates", "Text.From",
            "Text.PadStart", "Int8.Type", "Day.Sunday", "Day.Monday", "Day.Tuesday", "Day.Wednesday", "Day.Thursday",
            "Day.Friday", "Day.Saturday",
            # #105's third batch (pbix_mcp.m.lists)
            "List.Sum", "List.Numbers", "Text.ToBinary", "Precision.Double", "Precision.Decimal",
            # #105's covid batch (audit W)
            "Date.From", "DateTime.LocalNow", "DateTime.FixedLocalNow", "Duration.Days",
            # #407 (pbix_mcp.m.dates): TimeSpan's parts and constant text, Time.Hour, the custom-format ToTexts
            "Duration.Hours", "Duration.Minutes", "Duration.Seconds", "Duration.TotalHours", "Duration.TotalMinutes",
            "Duration.TotalSeconds", "Duration.ToText", "Time.Hour", "Time.ToText", "DateTime.ToText",
            # #105's covid batch (pbix_mcp.m.covid_lists)
            "List.Contains", "List.First", "List.Select", "Table.TransformColumns", "Table.TransformColumnNames",
            # #105's covid batch (pbix_mcp.m.text)
            "Text.Combine", "Text.Start", "Text.Trim", "Text.Contains", "Text.Replace", "Replacer.ReplaceText",
            "Comparer.Ordinal", "Comparer.OrdinalIgnoreCase", "Comparer.FromCulture",
            "Comparer.Equals", "Replacer.ReplaceValue", "Table.ReplaceValue",
            # #105's helpers batch (pbix_mcp.m.helpers)
            "Value.Type", "Table.Schema", "List.Count", "List.Transform", "Text.Length", "Text.Upper",
            "Character.FromNumber", "Character.Type", "Int32.Type", "Day.Type", "DateTimeZone.Type",
            "DateTimeZone.ToRecord", "DateTimeZone.ZoneHours", "DateTimeZone.ZoneMinutes", "DateTimeZone.ToUtc",
            "DateTimeZone.RemoveZone", "DateTimeZone.SwitchZone", "DateTimeZone.ToLocal", "DateTimeZone.From",
            "DateTimeZone.FromText", "DateTimeZone.ToText", "DateTimeZone.UtcNow", "DateTimeZone.FixedUtcNow",
            "DateTimeZone.LocalNow", "DateTimeZone.FixedLocalNow",
            # #105's conversions (pbix_mcp.m.conversions, audit CV)
            "Number.From", "Number.FromText", "Int64.From", "Int32.From", "Int16.From", "Int8.From", "Byte.From",
            "Single.From", "Double.From", "Decimal.From", "Currency.From", "Percentage.From", "Logical.From",
            "Logical.FromText", "Binary.From", "Duration.From", "Duration.FromText", "DateTime.From", "Time.From", "Date.FromText", "DateTime.FromText", "Time.FromText",
            "RoundingMode.Up", "RoundingMode.Down", "RoundingMode.AwayFromZero", "RoundingMode.TowardZero",
            "RoundingMode.ToEven", "RoundingMode.Type", "Byte.Type", "Int16.Type", "Single.Type", "Double.Type",
            "Decimal.Type",
            # #105's sixth batch (pbix_mcp.m.helpers2, audit HX)
            "Record.FieldNames", "Number.NaN", "Number.PositiveInfinity", "Number.NegativeInfinity", "Number.Epsilon",
            "List.Distinct", "List.Union", "Table.ToRecords", "Table.Column", "Value.ReplaceType", "Number.Random",
            "Number.RandomBetween", "DateTimeZone.FromFileTime", "DateTime.FromFileTime", "Number.IntegerDivide",
            "Date.AddDays",
            # #384 (pbix_mcp.m.helpers3, audit TB; pbix_mcp.m.list_types, audit TY)
            "Number.IsNaN", "Number.ToText", "Table.ColumnCount", "#binary", "Type.Is", "Type.ListItem", "Type.Union",
            # #390 (pbix_mcp.m.list_slices, audit LX)
            "List.Buffer", "List.Sort", "List.Reverse", "List.FirstN", "List.LastN", "List.Skip", "List.RemoveFirstN",
            "List.Range", "List.RemoveLastN", "List.Alternate", "List.Split", "List.Combine",
            # #390 (pbix_mcp.m.records_types, audit RT)
            "Record.FieldValues", "Record.ToList", "Record.HasFields", "Text.Split", "Type.RecordFields",
            # #105y: probe support (Record.Field, FieldCount, FieldOrDefault, Type.NonNullable) and Culture.Current
            "Record.Field", "Record.FieldCount", "Record.FieldOrDefault", "Type.NonNullable", "Culture.Current",
            "Type.IsOpenRecord", "Type.FunctionParameters", "Type.FunctionRequiredParameters", "Type.FunctionReturn", "Type.IsNullable",
            "Value.Is", "Value.As", "Value.RemoveMetadata", "Guid.Type",
            "Value.Metadata", "Value.ReplaceMetadata"}
        assert {"Table.RenameColumns", "Table.RemoveColumns", "Table.SelectColumns", "Table.AddColumn",
                "Table.PromoteHeaders", "Text.BeforeDelimiter", "Table.FromList", "Splitter.SplitByNothing",
                "ExtraValues.List", "ExtraValues.Error", "ExtraValues.Ignore", "Table.SelectRows", "Table.Group",
                "Table.FromColumns", "GroupKind.Local", "GroupKind.Global"} <= tier(2)
        assert {"File.Contents", "Csv.Document", "Excel.Workbook", "Parquet.Document"} <= tier(3)
        assert LIBRARY_NAMES == set(TIERS)
        # The enumerations' values, from Microsoft's reference pages.
        assert [evaluate(x) for x in ("BinaryEncoding.Base64", "BinaryEncoding.Hex", "Compression.GZip",
                                      "Compression.Deflate")] == [0, 1, 0, 1]


class TestEnterData:
    """The builder writes Desktop's Enter-data M; evaluating it gives back the typed rows it was built from."""

    COLUMNS = [{"name": "ID", "data_type": "Int64"}, {"name": "Name", "data_type": "String"},
               {"name": "Amount", "data_type": "Double"}, {"name": "Price", "data_type": "Decimal"},
               {"name": "When", "data_type": "DateTime"}, {"name": "Flag", "data_type": "Boolean"},
               {"name": 'Quote "x"', "data_type": "String"}]
    ROWS = [{"ID": 1, "Name": "a", "Amount": 1.5, "Price": 2.25, "When": "2024-01-02 03:04:05", "Flag": True,
             'Quote "x"': 'say "hi"'},
            {"ID": 2, "Name": None, "Amount": -3.0, "Price": 1000, "When": None, "Flag": False, 'Quote "x"': ""}]

    def test_round_trip(self):
        t = evaluate(_build_enter_data_m(self.COLUMNS, self.ROWS))
        assert isinstance(t, Table) and t.columns == ticked([c["name"] for c in self.COLUMNS])
        assert [ty.facet or ty.kind for ty in t.types] == ticked(["Int64.Type", "text", "number", "Currency.Type",
                                                            "datetime", "logical", "text"])
        assert force_table(t, errors_as_null=False) == ticked([
            [1, "a", 1.5, 2.25, dt.datetime(2024, 1, 2, 3, 4, 5), True, 'say "hi"'],
            [2, None, -3, 1000, None, False, ""]])


class TestLoad:
    def test_a_number_into_a_datetime_column_is_an_ole_date(self):
        # Microsoft's Revenue Opportunities sample stores Int64 41679 in a dateTime column as 2014-02-09.
        assert model_value(41679, "dateTime") == dt.datetime(2014, 2, 9)
        assert model_value(dt.date(2024, 1, 2), "dateTime") == dt.datetime(2024, 1, 2)

    def test_other_pairings_are_errors(self):
        with pytest.raises(MError, match="can't be loaded"):
            model_value("x", "int64")
        for v, ty in ((1e300, "int64"), (5, "string"), (dt.date(2015, 11, 20), "string"), ("2015-11-20", "dateTime"),
                      ("1", "decimal"), (True, "double")):
            with pytest.raises(MError):
                model_value(v, ty)

    def test_load_rows_maps_columns_and_errors(self):
        t = evaluate('Table.TransformColumnTypes(#table({"a", "b"}, {{"1", "x"}, {"y", "z"}}), {{"a", Int64.Type}})')
        assert load_rows(t, [("b", "string"), ("a", "double")], errors_as_null=True) == [["x", 1.0], ["z", None]]


class TestReviewFindings:
    """Cases from an independent review against the specification and the function reference."""

    def test_lists_are_lazy(self):
        # The specification: { error "a", 1, error "c"}{1} is 1.
        assert evaluate('{ error "a", 1, error "c"}{1}') == 1
        with pytest.raises(MError, match="a"):
            evaluate('{ error "a", 1}{0}')
        assert evaluate('#table({"a"}, {{error "x"}, {1}}){1}[a]') == 1
        t = evaluate('#table({"a"}, {{error "x"}, {1}})')
        assert force_table(t, errors_as_null=True) == [[None], [1]]

    def test_projections(self):
        r = evaluate("[A = 1, B = 2][[B], [C]]?")
        assert list(r.fields) == ["B", "C"] and r["C"] is None
        assert evaluate('[A = error "x", B = 1][[B]][B]') == 1
        with pytest.raises(MError, match="'C'"):
            evaluate("[A = 1][[C]]")

    def test_parameter_and_return_types_are_checked(self):
        with pytest.raises(MError, match='the value "a" to type Number'):      # Value.As's text (#393)
            evaluate('((x as number) => x)("a")')
        with pytest.raises(MError, match='the value "a" to type Number'):
            evaluate('(() as number => "a")()')
        assert evaluate("((optional x as number) => x)()") is None
        assert evaluate("((x as nullable number) => x)(null)") is None

    def test_table_equality_ignores_column_order(self):
        assert evaluate('#table({"A","B"},{{1,2}}) = #table({"B","A"},{{2,1}})') is True
        assert evaluate('#table({"A","B"},{{1,2}}) = #table({"A","B"},{{2,1}})') is False

    def test_error_records(self):
        e = evaluate('try error [Message = "m"]')["Error"]
        assert e["Reason"] is None and e["Message"] == "m" and e["ErrorCode"] is None
        e = evaluate('try error [Reason = "R", Message.Format = "v #{0} #{1}", Message.Parameters = {"z", 2}]')["Error"]
        assert e["Reason"] == "R" and e["Message"] == "v z 2"
        assert evaluate('try error "x" catch (e) => e[Reason]') == "Expression.Error"
        assert evaluate('try error "x" catch () => 3') == 3

    def test_ieee_division_and_nan(self):
        assert evaluate("1 / -0.0") == float("-inf")
        assert evaluate("-1 / 0") == float("-inf")
        assert math.isnan(evaluate("(0/0) / 0"))
        assert evaluate("#nan = #nan") is False

    def test_null_with_operators_of_the_wrong_kind(self):
        assert evaluate('"a" & null') is None
        with pytest.raises(MError):
            evaluate("{1} & null")
        with pytest.raises(MError):
            evaluate("null < {1}")
        assert evaluate("null < 1") is None

    def test_key_lookups(self):
        t = '#table({"A", "B"}, {{1, 1}, {2, 1}})'
        assert evaluate(t + "{[A = 3]}?") is None
        with pytest.raises(MError, match="more than one"):
            evaluate(t + "{[B = 1]}?")
        with pytest.raises(MError, match="column 'Z'"):
            evaluate(t + "{[Z = 1]}?")

    def test_combine_with_a_table_type_and_without_a_count(self):
        # The reference's Example 3: the type projects the result.
        t = evaluate('Table.Combine({#table({"a", "b"}, {{"x", 1}})}, type table [a = text])')
        assert t.columns == ["a"] and t.rows == [["x"]] and t.types[0].kind == "text"
        with pytest.raises(MError):
            evaluate('Table.Combine({#table({"a"}, {{1}})}, 1)')

    def test_transform_single_pair(self):
        # The reference's Example 1 passes one {column, type} pair.
        t = evaluate('Table.TransformColumnTypes(#table({"a"}, {{"1"}}), {"a", type number})')
        assert t.rows == [[1]]

    def test_no_python_exception_escapes(self):
        for m in ('Table.TransformColumnTypes(#table({"c"}, {{1/0}, {0/0}}), {{"c", Currency.Type}})',
                  'Table.TransformColumnTypes(#table({"c"}, {{1e10}}), {{"c", type datetime}})',
                  'Table.TransformColumnTypes(#table({"c"}, {{"1e400"}}), {{"c", Int64.Type}})'):
            t = evaluate(m)
            assert all(isinstance(r[0], CellError) for r in t.rows), m
        with pytest.raises(MError, match="nested too deeply"):
            evaluate("let f = (n) => @f(n) in f(1)")
        for v, ty in ((1e10, "dateTime"), (1e30, "decimal"), (float("nan"), "decimal")):
            with pytest.raises(MError):
                model_value(v, ty)

    def test_binary_and_json_inputs(self):
        assert evaluate('Binary.FromText("QUJD")') == b"ABC"
        assert evaluate('Binary.FromText("QU JD")') == b"ABC"
        assert evaluate('Binary.FromText("414243", BinaryEncoding.Hex)') == b"ABC"
        for m in ('Binary.FromText("QU!!JD")', 'Binary.FromText("QUJD", false)', 'Json.Document("NaN")',
                  'Binary.Decompress(Binary.FromText("QUJD"), true)'):
            with pytest.raises(MError):
                evaluate(m)
        r = evaluate('Json.Document("{""a"": [1, 2.5, true, null, ""x""]}")')
        assert r["a"] == [1, 2.5, True, None, "x"]

    def test_int64_and_currency_take_a_logical_through_number_from(self):
        # CV25 (L 3851-3857): FromIntType and Currency.From call Number.From first, which reads a logical as 1 or 0
        t = evaluate('Table.TransformColumnTypes(#table({"c", "d"}, {{true, false}}), {{"c", Int64.Type}, '
                     '{"d", Currency.Type}})')
        assert t.rows == [[1, 0]]

    def test_ole_dates(self):
        assert model_value(-1.25, "dateTime") == dt.datetime(1899, 12, 29, 6)
        assert model_value(0.5, "dateTime") == dt.datetime(1899, 12, 30, 12)
        from pbix_mcp.m.library import datetime_to_ole
        for d in (dt.datetime(1899, 12, 29, 6), dt.datetime(2014, 2, 9, 18)):
            assert model_value(datetime_to_ole(d), "dateTime") == d

    def test_text_from_refuses_what_no_source_shows(self):
        t = evaluate('Table.TransformColumnTypes(#table({"c"}, {{3}, {1.2345678901234567e19 + 0}}), {{"c", type text}})')
        # a whole double past a long writes (decimal)double's 15 digits (N9, measured 2026-12-01, review x3)
        assert t.rows[0][0] == "3" and t.rows[1][0] == "12345678901234600000"
        # an infinity is Number.ConvertToText's: the culture's symbol (.NET Framework's, measured: pivot-studio #388)
        t = evaluate('Table.TransformColumnTypes(#table({"c"}, {{#infinity}, {-#infinity}}), {{"c", type text}})')
        assert [r[0] for r in t.rows] == ["\u221e", "-\u221e"]
        # what no source shows is refused, and a refusal is no cell error: the whole step is refused (#399)
        for cell in ("#datetime(2015, 11, 20, 10, 59, 0.5)", "#time(1, 2, 3)"):
            with pytest.raises(Refusal, match="to text isn't supported yet"):
                evaluate(f'Table.TransformColumnTypes(#table({{"c"}}, {{{{3}}, {{{cell}}}}}), {{{{"c", type text}}}})').rows


class TestDesktopRefresh:
    """Rules a Desktop 2.157 refresh shows where Microsoft's reference is silent or says otherwise: Enter-data and
    #table values refreshed by Desktop and read back over its model (pivot-studio #104's probes)."""

    transform = TestConversions.transform

    def test_number_text(self):
        cases = {"1,23": 123, "(5)": -5, "(1,000)": -1000, "$-5": -5, "-$5": -5, "1,234.5": 1234.5, "+3": 3,
                 "5.": 5, " 12 ": 12}
        for text, value in cases.items():
            assert number_from_text(text, "en-US") == value, text
        assert number_from_text("1e400", "en-US") == float("inf")

    def test_empty_text_is_null(self):
        for ty in ("Int64.Type", "type number", "Currency.Type", "Percentage.Type", "type datetime", "type date",
                   "type logical"):
            assert self.transform(['""'], ty) == [None], ty

    def test_int64_and_currency_take_percent(self):
        assert self.transform(['"10%"'], "Int64.Type") == [0]
        assert self.transform(['"10%"'], "Currency.Type") == [0.1]
        assert self.transform(['"1,23"', '"(5)"', '" 7 "'], "Int64.Type") == [123, -5, 7]

    def test_datetime_text(self):
        assert self.transform(['"Nov 20, 2015"', '"11/20/15"', '"11/20/2015 12:00 AM"'], "type datetime") == ticked([
            dt.datetime(2015, 11, 20)] * 3)
        for text in ('"20/11/2015"', '"11/20/2015 24:00"'):
            assert isinstance(self.transform([text], "type datetime")[0], CellError), text

    def test_date_text_with_a_time_is_an_error(self):
        out = self.transform(['"11/20/2015 10:59"', '"2015-11-20"', '"11/20/2015"'], "type date")
        assert isinstance(out[0], CellError) and out[1:] == [dt.date(2015, 11, 20)] * 2

    def test_text_from(self):
        cells = ["0.1", "1e21", "1e15", "1e-5", "1e-4", "-0.0", "true", "#date(2015, 11, 20)",
                 "#datetime(2015, 11, 20, 10, 59, 0)", "1/3", "123456789.125", "-2.5", "#datetime(2015, 11, 20, 22, 5, 9)"]
        assert self.transform(cells, "type text") == [
            "0.1", "1000000000000000000000", "1000000000000000", "1E-05", "0.0001", "0", "true", "11/20/2015",
            "11/20/2015 10:59:00 AM", "0.33333333333333331", "123456789.125", "-2.5", "11/20/2015 10:05:09 PM"]

    def test_constructors(self):
        assert evaluate("#date(2015, 11, 20)") == ticked(dt.date(2015, 11, 20))
        assert evaluate("#datetime(2015, 11, 20, 10, 59, 30.25)") == ticked(dt.datetime(2015, 11, 20, 10, 59, 30, 250000))
        assert evaluate("#datetimezone(2015, 11, 20, 10, 59, 0, -5, 0)").utcoffset() == (dt.timedelta(hours=-5))
        assert evaluate("#time(10, 59, 30)") == ticked(dt.time(10, 59, 30))
        assert evaluate("#duration(1, 2, 0, 0)") == ticked(dt.timedelta(days=1, hours=2))
        assert evaluate("#time(24, 0, 0)") == T.MTime(864_000_000_000)     # 24:00 is its own value (#407, P1)                     # as a Desktop refresh gives it
        for m in ("#date(2015, 2, 30)", "#time(24, 0, 1)", "#datetime(2015, 1, 1, 0, 0, 60)", "#date(2015.5, 1, 1)"):
            with pytest.raises(MError):
                evaluate(m)


class TestDesktopLoad:
    """How Desktop's model stores M values (#104's load probes); see pbix_mcp.m.load."""

    def load(self, m, columns):
        return load_rows(evaluate(m), columns, errors_as_null=True)

    def test_a_value_not_of_its_column_type_is_a_failed_cell(self):
        assert self.load('#table(type table [v = Int64.Type], {{2.5}, {"5"}, {3}, {true}})',
                         [("v", "int64")]) == [[None], [None], [3], [None]]
        assert self.load('#table(type table [v = text], {{5}, {"x"}})', [("v", "string")]) == [[None], ["x"]]

    def test_int64(self):
        assert self.load('#table(type table [v = number], {{2.5}, {3.5}, {-2.5}, {2.4}, {2.6}, {-3.5}, {0.5}})',
                         [("v", "int64")]) == [[3], [4], [-3], [2], [3], [-4], [1]]
        assert [model_value(v, "int64") for v in (True, False, "2.5", " 7 ", "-3", "")] == [-1, 0, 3, 7, -3, 0]
        for v in ("1,234", "1e3", "$5", "(5)", "abc", 1e300, float("inf")):
            with pytest.raises(MError):
                model_value(v, "int64")

    def test_double(self):
        assert [model_value(v, "double") for v in ("2.5", "1,234", "1e3", "$5", " 7 ", "-0.5")] == [
            2.5, 1234, 1000, 5, 7, -0.5]
        assert model_value(float("inf"), "double") == float("inf")
        for v in ("10%", "", "abc"):
            with pytest.raises(MError):
                model_value(v, "double")

    def test_decimal_rounds_the_exact_binary_value_half_to_even(self):
        values = [1.23455, 1.23465, 0.00005, -0.00005, 1.00005, 2.00005, 0.00015, 0.00025, 0.00035, 123.45675,
                  0.03125, 0.09375, 0.15625, -0.03125]
        assert [model_value(v, "decimal") for v in values] == [
            1.2346, 1.2347, 0.0001, -0.0001, 1.0001, 2.0, 0.0001, 0.0003, 0.0003, 123.4567,
            0.0312, 0.0938, 0.1562, -0.0312]

    def test_a_currency_column_rounds_its_digits(self):
        assert self.load('#table(type table [v = Currency.Type], {{1.23455}, {1.23465}, {0.00005}, {-0.00005}, '
                         '{1.00015}, {0.00025}})', [("v", "decimal")]) == [
            [1.2346], [1.2346], [0.0], [0.0], [1.0002], [0.0002]]

    def test_boolean(self):
        assert [model_value(v, "boolean") for v in ("true", "True", "FALSE", "1", "0", 2.5, -1, 0)] == [
            True, True, False, True, False, True, True, False]
        for v in ("yes", ""):
            with pytest.raises(MError):
                model_value(v, "boolean")

    def test_strings_lose_trailing_spaces_and_fold_ascii_case(self):
        assert self.load('#table({"v"}, {{"a"}, {"A"}, {"x "}, {"x"}, {"B"}, {"b "}, {" "}, {" y"}, {"z#(tab)"}, '
                         '{"w#(00A0)"}, {"É"}, {"é"}, {"ß"}, {"SS"}, {"Ä"}, {"ä "}})', [("v", "string")]) == [
            ["a"], ["a"], ["x"], ["x"], ["B"], ["B"], [""], [" y"], ["z"], ["w\u00a0"], ["É"], ["é"], ["ß"], ["SS"],
            ["Ä"], ["ä"]]
        assert model_value(True, "string") == "TRUE" and model_value(False, "string") == "FALSE"

    def test_datetime(self):
        assert model_value(True, "dateTime") == (dt.datetime(1899, 12, 29))
        assert model_value(evaluate("#datetimezone(2015, 11, 20, 23, 59, 0, -5, 0)"), "dateTime") == \
            (dt.datetime(2015, 11, 20, 23, 59))
        assert model_value(ticked(dt.time(10, 59, 30)), "dateTime") == (dt.datetime(1899, 12, 30, 10, 59, 30))
        assert model_value(ticked(dt.timedelta(days=1, hours=2)), "dateTime") == (dt.datetime(1899, 12, 31, 2))
        assert model_value(60, "dateTime") == (dt.datetime(1900, 2, 28))


class TestSecondReview:
    """The review's cases, each answered by a Desktop refresh (pivot-studio #104) or refused."""

    def test_number_text_edges(self):
        assert number_from_text("($5)", "en-US") == -5 and number_from_text("(1e3)", "en-US") == -1000
        assert number_from_text("9007199254740993", "en-US") == 9007199254740993
        assert number_from_text("1e99999", "en-US") == float("inf")
        assert number_from_text("-1e99999", "en-US") == float("-inf") and number_from_text("1e-99999", "en-US") == 0
        assert number_from_text("1e" + "9" * 5000, "en-US") == float("inf")
        assert number_from_text("9" * 5000, "en-US") == float("inf")
        for text in ("(5%)", "٥", "５"):
            with pytest.raises(MError):
                number_from_text(text, "en-US")

    def test_dates(self):
        t = TestConversions.transform
        assert t(self, ['"11/20/30"', '"11/20/49"', '"11/20/50"', '"11/20/99"', '"nov 20, 2015"',
                        '"November 20, 2015"', '"20 Nov 2015"'], "type datetime") == ticked([
            dt.datetime(2030, 11, 20), dt.datetime(2049, 11, 20), dt.datetime(1950, 11, 20), dt.datetime(1999, 11, 20)
        ] + [dt.datetime(2015, 11, 20)] * 3)
        assert t(self, ["#date(5, 1, 1)", "12345678901234567890", "2e21"], "type text") == ticked([
            "1/1/0005", "12345678901234567890", "2000000000000000000000"])

    def test_datetime_columns_keep_three_hundredths(self):
        def at(seconds):
            return dt.datetime(2015, 11, 20, 10, 59) + dt.timedelta(seconds=seconds)
        cases = {0.0029: 1, 0.0099: 3, 0.0234: 7, 0.7777: 233, 0.0017: 0, 0.0049: 1, 0.005: 2, 59.9999: 18000}
        for seconds, ticks in cases.items():
            want = dt.datetime(2015, 11, 20, 10, 59) + dt.timedelta(microseconds=round(ticks * 1_000_000 / 300))
            assert model_value(ticked(at(seconds)), "dateTime") == (want), seconds
        assert model_value(1e-7, "dateTime") == (dt.datetime(1899, 12, 30, 0, 0, 0, 10000))
        assert model_value(42328.00000005, "dateTime") == (dt.datetime(2015, 11, 20, 0, 0, 0, 3333))
        assert model_value(-1.25, "dateTime") == (dt.datetime(1899, 12, 29, 6))

    def test_load_text(self):
        assert [model_value(v, "int64") for v in ("+5", ".5", "   ", "5\n", "0.5", "-0.5")] == [5, 1, 0, 5, 1, -1]
        assert [model_value(v, "double") for v in ("-$5", "$-5", "1.", ".5", "+5")] == [-5, -5, 1, 0.5, 5]
        assert [model_value(v, "boolean") for v in ("2.5", "-1", " 1 ", float("nan"), float("inf"))] == [True] * 5
        for v, ty in (("1.", "int64"), ("\u2155", "int64"), ("\U0001d7d3", "int64"), ("\u00b9", "int64"),
                      ("\uff15e2", "int64"), ("1e400", "double"), ("\uff15", "double"), ("\u0665", "boolean"),
                      (" TRUE ", "boolean")):
            with pytest.raises(MError):
                model_value(v, ty)
        assert [model_value(v, "string") for v in ("a\r", "b\n", "c　", "d\x0b")] == ["a", "b", "c　", "d"]

    def test_constructor_fractions_keep_their_microseconds(self):
        assert evaluate("#time(10, 59, 59.9999999)") == T.MTime(395_999_999_999)       # all 7 digits (#407, P2)
        assert evaluate("#datetimezone(2015, 1, 1, 0, 0, 0, 0, 120)").utcoffset() == (dt.timedelta(hours=2))

    def test_int64_reads_any_decimal_digit_as_its_code_less_zeros(self):
        # Desktop's refresh (pivot-studio #104): "５" is U+FF15, 65301 - 48.
        cases = {"\uff15": 65253, "\u0665": 1589, "\uff11\uff12": 717740, "1\uff15": 65263, "\uff15.\uff15": 65254,
                 "-\uff15": -65253, " \uff15 ": 65253, "\u0967": 2359, "\u00b2": 130,
                 "\uff15" + "\uff10" * 14: 7250277777777770528}
        assert {v: model_value(v, "int64") for v in cases} == cases


class TestDuplicateNames:
    """A duplicate name is a source error: Desktop's evaluator (SimpleDocumentEvaluator.GetResult) compiles the
    query's partition and throws its first duplicate before evaluating anything, as Expression.Error with
    "The name '{0}' is defined more than once." for every kind (SourceError.TryGetErrorReason; #354)."""

    @staticmethod
    def _error(text):
        with pytest.raises(MError) as e:
            evaluate(text)
        return e.value.reason, e.value.message

    @pytest.mark.parametrize("text, name", [
        ("let a = 1, a = 2 in a", "a"),
        ("((a, a) => a)(1, 2)", "a"),
        ("[a = 1, a = 2][a]", "a"),
        ('[a = 1, #"a" = 2][a]', "a"),
        ("let x = 1, y = 2, x = 3 in y", "x"),
    ])
    def test_each_kind_is_an_expression_error(self, text, name):
        assert self._error(text) == ("Expression.Error", f"The name '{name}' is defined more than once.")

    def test_found_before_evaluation_even_where_laziness_would_skip_it(self):
        assert self._error("let a = 1, a = 2, b = 3 in b")[1] == "The name 'a' is defined more than once."
        assert self._error("let f = (x) => let y = 1, y = 2 in y in 1")[1] == "The name 'y' is defined more than once."
        assert self._error('let r = [p = 1, p = 2], b = 3 in b')[1] == "The name 'p' is defined more than once."

    def test_the_first_in_the_checks_order_outermost_first(self):
        assert self._error("let b = (x, x) => x, a = 1, a = 2 in 1")[1] == "The name 'a' is defined more than once."
        assert self._error("let a = (x, x) => x, b = [q = 1, q = 2] in 1")[1] == "The name 'x' is defined more than once."

    def test_a_verbatim_literal_is_not_a_source_error(self):
        assert evaluate('let a = #!"x", b = 1 in b') == 1

    def test_distinct_names_still_evaluate(self):
        assert evaluate("let a = 1, b = 2 in a + b") == 3
        assert evaluate("((a, b) => a + b)(1, 2)") == 3

    def test_parse_document_still_reads_it(self):
        from pbix_mcp.m import parse_document
        assert parse_document("let a = 1, a = 2 in a") is not None


class TestReferencedDuplicates:
    """A query another reads keeps its tree with each duplicate rewritten into an error raised where it is read
    (AstCheckingRewriter; Desktop raises only the evaluated query's own source errors, #354)."""

    @staticmethod
    def _value(text):
        from pbix_mcp.m import referenced_document
        return evaluate(referenced_document(text))

    def _error(self, text):
        with pytest.raises(MError) as e:
            self._value(text)
        return e.value.reason, e.value.message

    def test_what_isnt_read_still_evaluates(self):
        assert self._value("let a = 1, a = 2, b = 3 in b") == 3
        assert self._value("let a = 1, b = 2, a = 3 in b") == 2
        assert self._value("let f = (x, x) => x, b = 1 in b") == 1
        assert self._value("let r = [q = 1, q = 2], b = 1 in b") == 1
        assert self._value("let t = type [q = number, q = text], b = 1 in b") == 1
        assert self._value("let a = 1, b = let c = 1, c = 2 in 5 in b") == 5

    def test_a_read_duplicate_raises_its_semantic_error(self):
        assert self._error("let a = 1, a = 2 in a") == ("Expression.Error", "Duplicate initializer named 'a'.")
        assert self._error("let f = (x, y, x) => x in f(1, 2, 3)") == ("Expression.Error", "Duplicate parameter named 'x'.")
        assert self._error("[q = 1, q = 2][q]") == ("Expression.Error", "Duplicate field named 'q'.")
        assert self._error("type [q = number, q = text]") == ("Expression.Error", "Duplicate field named 'q'.")
        assert self._error("type function (x as number, x as text) as any") == (
            "Expression.Error", "Duplicate parameter named 'x'.")

    def test_one_slot_at_the_first_place(self):
        # the duplicated variable keeps its first place: b, defined between, still reads its own value
        assert self._value("let a = 1, b = 10, a = 2, c = b + 1 in c") == 11

    def test_no_duplicate_is_the_parse_tree_unchanged(self):
        from pbix_mcp.m import parse_document, referenced_document
        assert referenced_document("let a = 1, b = [c = 2] in b") == parse_document("let a = 1, b = [c = 2] in b")
