"""List.Contains, List.First, List.Select, Table.TransformColumns, Table.TransformColumnNames and the item access
``x{i}`` / ``x{i}?`` (pbix_mcp.m.covid_lists, evaluate): Power Query's rules (pivot-studio #105, the covid batch,
audit rules M1-M54). Each expected value is worked out by hand from the rule, never computed by the code under test."""
import pytest

from pbix_mcp.m import MError, Refusal, evaluate
from pbix_mcp.m.library import LIBRARY
from pbix_mcp.m.covid_lists import _transform_column_names
from pbix_mcp.m.evaluate import force_table
from pbix_mcp.m.values import ANY, Function, MType, Record, Table


def rows(expr: str) -> list[list]:
    t = evaluate(expr)
    assert isinstance(t, Table)
    return force_table(t, errors_as_null=False)


def err(expr: str) -> MError:
    with pytest.raises(MError) as e:
        v = evaluate(expr)
        if isinstance(v, Table):
            force_table(v, errors_as_null=False)
    return e.value


def refusal(expr: str) -> Refusal:
    with pytest.raises(Refusal) as e:
        v = evaluate(expr)
        if isinstance(v, Table):
            force_table(v, errors_as_null=False)
    return e.value


def names(expr: str) -> list[str]:
    return evaluate(f"Table.ColumnNames({expr})")


@pytest.fixture
def comparers(monkeypatch):
    """Comparer.Ordinal and Comparer.OrdinalIgnoreCase as the library holds them (another branch defines them): a
    library function by that name, its body never called for equality."""
    def never(*_):
        raise AssertionError("a comparer's equality is not its 3-way call")
    for name in ("Comparer.Ordinal", "Comparer.OrdinalIgnoreCase"):
        monkeypatch.setitem(LIBRARY, name, Function(name, never, 2, 2))


ABS = "each if _ < 0 then -_ else _"


class TestListContains:
    def test_m1_a_non_list_is_a_cast_error(self):
        assert err("List.Contains(null, 1)").message == "We cannot convert the value null to type List."

    def test_m2_bad_criteria_fail_even_for_an_empty_list(self):
        e = err("List.Contains({}, 1, 5)")
        assert (e.reason, e.message, e.detail) == ("Expression.Error",
                                                   "The specified comparer doesn't have the correct format.", 5)

    @pytest.mark.parametrize("expr, expected", [
        ('List.Contains({1}, "1")', False),
        ("List.Contains({true}, 1)", False),
        ('List.Contains({"a"}, "A")', False),
        ("List.Contains({1}, 1.0)", True),
        ("List.Contains({#nan}, #nan)", False),
        ("List.Contains({null}, null)", True),
        ("List.Contains({2, null}, null)", True),
        ("List.Contains({}, 1)", False),
        ("List.Contains({1, 2}, 3)", False),
    ])
    def test_m3_m11_default_equality(self, expr, expected):
        assert evaluate(expr) is expected

    def test_m4_a_one_parameter_function_selects_keys_of_both(self):
        assert evaluate(f"List.Contains({{1, 2}}, -2, {ABS})") is True
        assert evaluate("List.Contains({1, 2}, -2)") is False

    def test_m5_a_comparer_compares_text_without_case(self, comparers):
        assert evaluate('List.Contains({"a", "B"}, "b", Comparer.OrdinalIgnoreCase)') is True
        assert evaluate('List.Contains({1}, "1", Comparer.OrdinalIgnoreCase)') is False
        assert evaluate('List.Contains({"a"}, "A", Comparer.Ordinal)') is False
        assert evaluate('List.Contains({"a"}, "a", Comparer.Ordinal)') is True

    def test_m6_another_function_is_called_item_first_and_must_be_logical(self):
        assert err("List.Contains({1, 2}, 2, (x, y) => x - y)").message == \
            "We cannot convert the value -1 to type Logical."
        assert evaluate("List.Contains({1}, 3, (x, y) => x > y)") is False
        assert evaluate("List.Contains({5}, 3, (x, y) => x > y)") is True
        assert err("List.Contains({1}, 3, (x, y) => null)").message == \
            "We cannot convert the value null to type Logical."

    def test_m7_a_key_selector_and_comparer_pair(self, comparers):
        assert evaluate(f"List.Contains({{1, 2}}, -2, {{{ABS}, (x, y) => x = y}})") is True
        assert evaluate(f"List.Contains({{1, 2}}, -3, {{{ABS}, (x, y) => x = y}})") is False
        assert evaluate('List.Contains({"ab"}, "AB", {each _ & "", Comparer.OrdinalIgnoreCase})') is True
        assert err("List.Contains({1}, 1, {each _, 5})").message == "We cannot convert the value 5 to type Function."
        assert err("List.Contains({1}, 1, {5, (x, y) => true})").message == \
            "We cannot convert the value 5 to type Function."
        err("List.Contains({1}, 1, {(x, y) => x, (x, y) => true})")      # a 2-parameter key selector: an arity error

    @pytest.mark.parametrize("criteria", ["{each _}", "{each _, null}", '"x"', "[a = 1]", "{each _, each _, each _}"])
    def test_m8_any_other_criteria_is_a_format_error(self, criteria):
        e = err(f"List.Contains({{1}}, 1, {criteria})")
        assert e.message == "The specified comparer doesn't have the correct format."

    def test_m10_stops_at_the_first_match(self):
        assert evaluate('List.Contains({1, error "x"}, 1)') is True
        assert err('List.Contains({error "x", 1}, 1)').message == "x"


def test_m5_a_function_reporting_its_culture_and_case(monkeypatch):
    mine = Function("Mine", lambda *_: 1 / 0, 2, 2)
    mine.culture_case = (None, True)
    monkeypatch.setitem(LIBRARY, "Mine", mine)
    assert evaluate('List.Contains({"a"}, "A", Mine)') is True
    cultured = Function("Cultured", lambda *_: 1 / 0, 2, 2)
    cultured.culture_case = ("en-US", False)
    monkeypatch.setitem(LIBRARY, "Cultured", cultured)
    assert refusal('List.Contains({"a"}, "A", Cultured)').message == "A culture comparer (en-US) isn't supported yet."
    assert refusal('Table.TransformColumnNames(#table({"a"}, {{1}}), each _, [Comparer = Cultured])').message == \
        "A culture comparer (en-US) isn't supported yet."


class TestListFirst:
    def test_m12_a_non_list_is_a_cast_error(self):
        assert err("List.First(null)").message == "We cannot convert the value null to type List."

    def test_m13_m14_empty_gives_the_default(self):
        assert evaluate('List.First({}, "d")') == "d"
        assert evaluate("List.First({})") is None
        assert evaluate("List.First({7, 8}, 0)") == 7

    def test_m14_only_the_first_item_is_read(self):
        assert err('List.First({error "e", 1}, 0)').message == "e"
        assert evaluate('List.First({1, error "x"})') == 1

    def test_m16_an_unused_default_is_still_evaluated(self):
        assert err('List.First({1}, error "d")').message == "d"     # hypothesis: NUC probe 8

    def test_m17_inside_a_group(self):
        expr = ('Table.Group(#table({"k", "v"}, {{1, 5}, {1, 6}, {2, 7}}), {"k"}, '
                '{{"f", each List.First([v]), type number}})')
        assert rows(expr) == [[1, 5], [2, 7]]

    def test_m15_over_a_select_later_items_are_never_tested(self):
        assert evaluate('List.First(List.Select({1, 2, "x"}, each _ > 1))') == 2
        assert evaluate('List.First(List.Select({1, 2, "x"}, each _ > 1), 0)') == 2


class TestListSelect:
    def test_m18_arguments(self):
        assert err("List.Select(null, each true)").message == "We cannot convert the value null to type List."
        assert err("List.Select({1}, 1)").message == "We cannot convert the value 1 to type Function."

    def test_m21_null_drops_and_true_keeps(self):
        assert evaluate("List.Select({1, null, 2}, each if _ = 1 then null else true)") == [None, 2]
        assert evaluate("List.Select({1, 2, 3}, each _ > 1)") == [2, 3]

    def test_m21_another_value_fails_when_read(self):
        assert err("List.First(List.Select({1}, each 1))").message == "We cannot convert the value 1 to type Logical."
        assert err("List.First(List.Select({1, 2}, each if _ = 1 then false else 1))").message == \
            "We cannot convert the value 1 to type Logical."

    def test_m20_an_error_item_raises_when_read_not_at_the_call(self):
        assert evaluate('let s = List.Select({error "x"}, each true) in 1') == 1
        assert err('List.First(List.Select({error "x"}, each true), 0)').message == "x"
        assert err('List.Select({1, error "x"}, each true){1}').message == "x"
        s = evaluate('List.Select({error "x", 2}, each true)')     # the enumeration ends at the failure
        got = [x for x in s]
        assert len(got) == 1 and got[0].error.message == "x"
        with pytest.raises(MError):
            len(s)

    def test_m19_reading_past_the_kept_items_meets_the_failure(self):
        assert err('List.Select({1, "x", 3}, each _ > 1){5}?').message == \
            "We cannot apply operator < to types Number and Text."
        assert err('List.Select({"x"}, each _ > 1){0}?').message == \
            "We cannot apply operator < to types Number and Text."
        assert evaluate("List.Select({1, 2}, each _ > 1){5}?") is None
        assert err('List.Select({"x"}, each _ > 1) = {}').message == \
            "We cannot apply operator < to types Number and Text."
        assert err('{} = List.Select({"x"}, each _ > 1)').message == \
            "We cannot apply operator < to types Number and Text."
        assert evaluate("List.Select({1, 2}, each _ > 1) = {2}") is True

    def test_m19_each_read_runs_the_predicate_again(self, monkeypatch):
        calls = []

        def tick(v):                     # true on the 1st, 3rd, 5th ... call: a predicate whose answer moves
            calls.append(v)
            return len(calls) % 2 == 1
        monkeypatch.setitem(LIBRARY, "Tick", Function("Tick", tick, 1, 1))
        s = evaluate("List.Select({10, 20, 30}, each Tick(_))")
        assert calls == []                                       # nothing runs at the call
        assert [x for x in s] == [10, 30] and calls == [10, 20, 30]
        assert [x for x in s] == [20] and calls == [10, 20, 30, 10, 20, 30]

    def test_m19_list_first_and_item_access_read_only_as_far_as_they_need(self, monkeypatch):
        calls = []

        def tick(v):
            calls.append(v)
            return len(calls) % 2 == 1
        monkeypatch.setitem(LIBRARY, "Tick", Function("Tick", tick, 1, 1))
        # 1st List.First: call 1 (10) true -> 10. 2nd: call 2 (10) false, call 3 (20) true -> 20.
        assert evaluate("let s = List.Select({10, 20, 30}, each Tick(_)) in {List.First(s), List.First(s)}") \
            == [10, 20]
        assert calls == [10, 10, 20]
        calls.clear()
        # {1}: calls 1-3 (10 T, 20 F, 30 T) -> the second kept item is 30.
        assert evaluate("List.Select({10, 20, 30}, each Tick(_)){1}") == 30 and calls == [10, 20, 30]
        calls.clear()
        assert evaluate('List.Contains(List.Select({10, 20, 30}, each Tick(_)), 10)') is True and calls == [10]

    def test_m23_kept_items_keep_their_order(self):
        assert evaluate("List.Select({3, 1, 2}, each _ <> 1)") == [3, 2]


T2 = '#table({"a", "b"}, {{1, "t"}, {2, "u"}})'
TYPED = 'Table.TransformColumnTypes(#table({"a", "b"}, {{1, "t"}}), {{"a", type number}, {"b", type text}})'


class TestTransformColumns:
    def test_m25_arguments(self):
        assert err("Table.TransformColumns(null, {})").message == "We cannot convert the value null to type Table."
        assert err(f"Table.TransformColumns({T2}, {{}}, 5)").message == \
            "We cannot convert the value 5 to type Function."

    def test_a_single_pair(self):
        assert rows(f'Table.TransformColumns({T2}, {{"a", each _ + 1}})') == [[2, "t"], [3, "u"]]
        assert names(f'Table.TransformColumns({T2}, {{"a", each _ + 1}})') == ["a", "b"]

    def test_m26_one_text_item_is_a_list_of_operations(self):
        assert err(f'Table.TransformColumns({T2}, {{"a"}})').message == \
            'We cannot convert the value "a" to type List.'

    def test_m27_an_operation(self):
        e = err(f'Table.TransformColumns({T2}, {{{{"a"}}}})')
        assert e.message == "There weren't enough elements in the enumeration to complete the operation."
        assert err(f"Table.TransformColumns({T2}, {{{{1, each _}}}})").message == \
            "We cannot convert the value 1 to type Text."
        assert err(f'Table.TransformColumns({T2}, {{{{"a", 1}}}})').message == \
            "We cannot convert the value 1 to type Function."

    def test_m28_the_type(self):
        def types(op: str) -> list:
            return evaluate(f"Table.TransformColumns({TYPED}, {op})").types
        assert [t.kind for t in evaluate(TYPED).types] == ["number", "text"]
        assert types('{"a", each _ + 1}') == [ANY, evaluate(TYPED).types[1]]
        assert types('{"a", each _, type text}')[0].kind == "text"
        assert types('{"a", each 1, type text, 9}')[0] == ANY
        assert types('{"a", (x) as text => "x"}')[0].kind == "text"

    def test_m28_a_library_function_s_declared_type(self):
        t = evaluate(f'Table.TransformColumns({TYPED}, {{"b", Text.PadStart}})')
        assert t.types[1] == MType("text", True)
        t = evaluate(f'Table.TransformColumns({TYPED}, {{"b", List.First}})')
        assert t.types[1] == ANY
        t = evaluate(f'Table.TransformColumns({TYPED}, {{"a", Date.Year}})')
        assert t.columns == ["a", "b"] and t.types[0] == MType("number", True, facet="Int32.Type")
        t = evaluate(f'Table.TransformColumns({TYPED}, {{"a", Python.Execute}})')
        assert t.columns == ["a", "b"]
        with pytest.raises(Refusal) as e:
            t.types
        assert e.value.message == "The column type of a transform by Python.Execute isn't known yet; give its type."
        assert evaluate(f'Table.TransformColumns({TYPED}, {{"a", Date.Year, type number}})').types[0].kind == "number"

    def test_m28_every_library_function_has_its_declared_type(self):
        from pbix_mcp.m.covid_lists import DECLARED_RETURNS, NOT_DECLARED
        functions = {k for k, v in LIBRARY.items()
                     if isinstance(v, Function) or callable(v) and not isinstance(v, MType)}
        assert functions - NOT_DECLARED == set(DECLARED_RETURNS)
        assert NOT_DECLARED <= functions
        assert DECLARED_RETURNS["Date.Year"] == MType("number", True, facet="Int32.Type")
        assert DECLARED_RETURNS["Date.ToText"] == MType("text", True)
        assert DECLARED_RETURNS["Table.RowCount"] == MType("number")
        assert DECLARED_RETURNS["#table"] == ANY

    def test_m28_the_type_is_read_lazily(self):
        t = evaluate(f'Table.TransformColumns({TYPED}, {{"a", each _, 5}})')
        assert force_table(t, errors_as_null=False) == [[1, "t"]]
        with pytest.raises(MError) as e:
            t.types
        assert e.value.message == "We cannot convert the value 5 to type Type."

    def test_m29_a_column_named_twice(self):
        e = err(f'Table.TransformColumns({T2}, {{{{"a", each _}}, {{"a", each _}}}})')
        assert e.message == "The field 'a' already exists in the record."
        assert isinstance(e.detail, Record) and e.detail["Name"] == "a" and e.detail["Value"] is None
        e = err(f'Table.TransformColumns({T2}, {{{{"z", each _}}, {{"z", each _}}}}, null, MissingField.Ignore)')
        assert e.message == "The field 'z' already exists in the record."

    def test_m30_the_default_transformation(self):
        t = evaluate(f"Table.TransformColumns({TYPED}, {{}}, each 0)")
        assert force_table(t, errors_as_null=False) == [[0, 0]] and t.types == [ANY, ANY]
        assert rows(f'Table.TransformColumns({T2}, {{"a", each _ + 1}}, each 0)') == [[2, 0], [3, 0]]
        t = evaluate(f'Table.TransformColumns({TYPED}, {{"a", each _}})')
        assert t.types[1].kind == "text"

    def test_m31_m32_names_match_exactly_and_a_missing_one_fails_the_call(self):
        e = err(f'Table.TransformColumns({T2}, {{"A", each _}})')
        assert (e.message, e.detail) == ("The column 'A' of the table wasn't found.", "A")
        e = err(f'Table.TransformColumns({T2}, {{{{"y", each 1}}, {{"x", each 1}}}})')
        assert e.message == "The column 'y' of the table wasn't found."
        assert rows(f'Table.TransformColumns({T2}, {{"y", each 1}}, null, MissingField.Ignore)') == \
            [[1, "t"], [2, "u"]]

    def test_m32_use_null_appends_untransformed_null_columns(self):
        expr = ('Table.TransformColumns(#table({"a", "c"}, {{1, 9}}), {{"y", each 1}, {"a", each 2}, {"x", each 3}}, '
                "null, MissingField.UseNull)")
        assert names(expr) == ["a", "c", "y", "x"]
        assert rows(expr) == [[2, 9, None, None]]
        t = evaluate(expr)
        assert [ty.kind for ty in t.types[2:]] == ["null", "null"]

    def test_m32_a_bad_missing_field_value(self):
        e = err(f'Table.TransformColumns({T2}, {{"a", each _}}, null, 5)')
        assert e.message == ("The value for a 'MissingField.Type' enumeration was not one of the allowed values: "
                             "'MissingField.Error, MissingField.Ignore, MissingField.UseNull'.")

    def test_m33_transformed_columns_stay_in_place(self):
        expr = 'Table.TransformColumns(#table({"a", "b", "c"}, {{1, 2, 3}}), {{"c", each _ * 10}, {"a", each _ + 1}})'
        assert names(expr) == ["a", "b", "c"]
        assert rows(expr) == [[2, 2, 30]]

    def test_m34_a_failing_function_fails_its_cell_only(self):
        expr = 'Table.TransformColumns(#table({"a", "b"}, {{1, 5}, {"x", 6}}), {"a", each _ + 1})'
        assert force_table(evaluate(expr), errors_as_null=True) == [[2, 5], [None, 6]]
        assert evaluate(f"Table.RowCount({expr})") == 2
        assert err(expr).message == "We cannot apply operator + to types Text and Number."
        assert evaluate(f"{expr}{{1}}[b]") == 6

    def test_m35_an_error_cell_the_function_never_reads(self):
        # measured 2026-12-01 (#105d, m_tc_cell_error): Desktop gives 1, the cell is never read
        assert rows('Table.TransformColumns(#table({"a"}, {{error "e"}}), {"a", each 1})') == [[1]]
        assert err('Table.TransformColumns(#table({"a"}, {{error "e"}}), {"a", each _ + 1})').message == "e"

    def test_m36_the_function_takes_one_argument(self):
        expr = 'Table.TransformColumns(#table({"a", "b"}, {{1, 2}}), {"a", (x, y) => 1})'
        assert force_table(evaluate(expr), errors_as_null=True) == [[None, 2]]

    def test_m37_no_operations(self):
        t = evaluate(f"Table.TransformColumns({TYPED}, {{}})")
        assert force_table(t, errors_as_null=False) == [[1, "t"]]
        assert t.types == evaluate(TYPED).types and t.columns == ["a", "b"]


class TestTransformColumnNames:
    def test_m39_arguments(self):
        assert err('Table.TransformColumnNames(null, each _)').message == \
            "We cannot convert the value null to type Table."
        assert err('Table.TransformColumnNames(#table({"a"}, {{1}}), 1)').message == \
            "We cannot convert the value 1 to type Function."

    def test_m43_each_name_is_generated(self):
        assert names('Table.TransformColumnNames(#table({"a", "b"}, {{1, 2}}), each _ & "x")') == ["ax", "bx"]
        assert rows('Table.TransformColumnNames(#table({"a", "b"}, {{1, 2}}), each _ & "x")') == [[1, 2]]

    def test_m43_the_name_must_be_text_and_an_error_fails_the_call(self):
        assert err('Table.TransformColumnNames(#table({"a"}, {{1}}), each 1)').message == \
            "We cannot convert the value 1 to type Text."
        with pytest.raises(MError) as e:
            evaluate('Table.TransformColumnNames(#table({"a"}, {{1}}), each error "g")')
        assert e.value.message == "g"

    def test_m44_unchanged_names_win(self):
        assert names('Table.TransformColumnNames(#table({"a", "A"}, {{1, 2}}), each if _ = "a" then "A" else _)') \
            == ["A1", "A"]
        assert names('Table.TransformColumnNames(#table({"Lat", "Latitude"}, {{1, 2}}), '
                     'each if _ = "Lat" then "Latitude" else _)') == ["Latitude1", "Latitude"]
        assert names('Table.TransformColumnNames(#table({"a", "b", "c"}, {{1, 2, 3}}), each "x")') == \
            ["x", "x1", "x2"]

    def test_m44_the_base_is_cut_for_the_digits(self):
        assert names('Table.TransformColumnNames(#table({"abcd", "abce"}, {{1, 2}}), each _, [MaxLength = 3])') \
            == ["abc", "ab1"]
        assert names('Table.TransformColumnNames(#table({"abcd"}, {{1}}), each _, [MaxLength = 2])') == ["ab"]

    def test_m44_ten_collisions_take_two_digits(self):
        cols = ", ".join(f'"c{i}"' for i in range(11))
        got = names(f'Table.TransformColumnNames(#table({{{cols}}}, {{}}), each "x", [MaxLength = 2])')
        # one digit: the base cut to 2 - 1 = 1 character ("x"), x1-x9; then two digits: cut to 0, "1"
        assert got == ["x", "x1", "x2", "x3", "x4", "x5", "x6", "x7", "x8", "x9", "1"]

    def test_m45_no_free_name(self):
        e = err('Table.TransformColumnNames(#table({"a", "b"}, {{1, 2}}), each "x", [MaxLength = 0])')
        assert (e.message, e.detail) == \
            ("Unique column names could not be created with given name generator and options.", "")

    def test_m46_an_ignore_case_comparer(self, comparers):
        assert names('Table.TransformColumnNames(#table({"a", "A"}, {{1, 2}}), each _, '
                     "[Comparer = Comparer.OrdinalIgnoreCase])") == ["a", "A1"]
        assert names('Table.TransformColumnNames(#table({"a", "A"}, {{1, 2}}), each _, '
                     "[Comparer = Comparer.Ordinal])") == ["a", "A"]

    def test_m47_a_swap_keeps_rows_and_types(self):
        expr = f'Table.TransformColumnNames({TYPED}, each if _ = "a" then "b" else "a")'
        assert names(expr) == ["b", "a"]
        assert rows(expr) == [[1, "t"]]
        assert [t.kind for t in evaluate(expr).types] == ["number", "text"]

    def test_m47_nothing_changes_gives_the_same_table(self):
        t = Table(["a"], [[1]])
        assert _transform_column_names(t, Function("id", lambda x: x, 1, 1)) is t

    def test_m40_an_unknown_option(self):
        e = err('Table.TransformColumnNames(#table({"a"}, {{1}}), each _, [Foo = 1])')
        assert (e.message, e.detail) == ("'Foo' isn't a valid Table.TransformColumnNames option. Valid options are:\n"
                                         "Comparer, MaxLength", None)

    def test_m41_max_length(self):
        e = err('Table.TransformColumnNames(#table({"a"}, {{1}}), each _, [MaxLength = -1])')
        assert (e.message, e.detail) == ("Maximum length of column names can't be negative.", -1)
        assert err('Table.TransformColumnNames(#table({"a"}, {{1}}), each _, [MaxLength = null])').message == \
            "We cannot convert the value null to type Number."
        assert err('Table.TransformColumnNames(#table({"a"}, {{1}}), each _, [MaxLength = 2.5])').message == \
            "The number is out of range of a 32 bit integer value."

    def test_m42_the_comparer_option(self):
        assert err('Table.TransformColumnNames(#table({"a"}, {{1}}), each _, [Comparer = null])').message == \
            "We cannot convert the value null to type Function."
        e = err('Table.TransformColumnNames(#table({"a"}, {{1}}), each _, [Comparer = (x, y) => 0])')
        assert e.message == "The specified comparer does not support culture sensitive comparisons."


class TestItemAccess:
    def test_m51_a_null_collection_with_question_mark_is_null(self):
        assert evaluate("null{1}?") is None
        assert evaluate("List.First(List.Select({1, 2}, each _ > 5)){1}?") is None
        assert err("null{1}").message == "We cannot convert the value null to type List."

    def test_m50_the_index_is_checked_first(self):
        assert err('{1}{"a"}?').message == "We cannot apply an index of type Text."
        assert err('null{"a"}?').message == "We cannot apply an index of type Text."

    def test_m52_the_index(self):
        e = err("{1}{-1}?")
        assert e.message == "The index cannot be negative."
        assert err("{1}{-1}").message == "The index cannot be negative."
        assert err("{1}{1.5}?").message == "The number is out of range of a 32 bit integer value."
        assert err("{1}{[a = 1]}?").message.endswith("to type Number.")
        assert evaluate("{1}{5}?") is None
        assert err("{1}{5}").message == "There weren't enough elements in the enumeration to complete the operation."
        assert evaluate("{1, 2}{1}") == 2

    def test_m53_skipped_items_are_not_read(self):
        assert evaluate('{error "x", 2}{1}?') == 2
        assert err('{error "x", 2}{0}?').message == "x"

    def test_m54_another_kind_is_a_cast_error(self):
        assert err('"abc"{0}?').message == 'We cannot convert the value "abc" to type List.'
        assert err("5{0}").message == "We cannot convert the value 5 to type List."

    def test_a_table_still_reads_rows(self):
        assert evaluate('#table({"a"}, {{1}, {2}}){1}[a]') == 2
        assert evaluate('#table({"a"}, {{1}}){5}?') is None


class TestOperatorMismatch:
    """ValueException.BinaryOperatorTypeMismatch: "We cannot apply operator {0} to types {1} and {2}.", detail
    [Operator, Left, Right]; which operator and operand order each path names, from Desktop's value classes."""

    def mismatch(self, expr):
        e = err(expr)
        d = e.detail
        return e.message, (d["Operator"], d["Left"], d["Right"])

    def test_a_primitive_on_the_left_is_compared_from_the_right_as_less_than(self):
        # PrimitiveValue.NullableGreaterThan(v) = v.LessThan(this); CompareKinds(v, this) throws "<"
        assert self.mismatch('"x" > 1') == ("We cannot apply operator < to types Number and Text.", ("<", 1, "x"))
        assert self.mismatch('1 <= "x"') == ("We cannot apply operator < to types Text and Number.", ("<", "x", 1))
        assert self.mismatch('1 < {1}')[0] == "We cannot apply operator < to types List and Number."

    def test_a_structure_on_the_left_names_its_own_operator(self):
        assert self.mismatch('{1} >= null')[0] == "We cannot apply operator >= to types List and Null."
        assert self.mismatch('[a=1] < 1')[0] == "We cannot apply operator < to types Record and Number."

    def test_null_on_the_left_asks_the_right_swapped(self):
        # NullValue.NullableGreaterThan(v) = v.NullableLessThan(null); a structure throws its own operator
        assert self.mismatch('null > {1}') == ("We cannot apply operator < to types List and Null.", ("<", [1], None))

    def test_arithmetic_and_concatenation_as_written(self):
        assert self.mismatch('"x" + 1') == ("We cannot apply operator + to types Text and Number.", ("+", "x", 1))
        assert self.mismatch('1 & "x"') == ("We cannot apply operator & to types Number and Text.", ("&", 1, "x"))
        # NullValue.Add(v) = v.Add(null): the right operand is named first
        assert self.mismatch('null + "x"') == ("We cannot apply operator + to types Text and Null.", ("+", "x", None))
        assert err("{1} + {2}").message == \
            "We cannot apply operator + to types List and List - consider using operator &."

    def test_and_or_cast_a_non_logical(self):
        # BinaryOperator.AsNullableBool and LogicalAnd/LogicalOr: CastTypeMismatch to Logical
        assert err("1 and true").message == "We cannot convert the value 1 to type Logical."
        assert err("true and 1").message == "We cannot convert the value 1 to type Logical."
        assert err('null or "a"').message == 'We cannot convert the value "a" to type Logical.'
        assert evaluate("false and 1") is False


def test_m28_text_contains_declares_nullable_logical():
    # Library.Text.ContainsFunctionValue: ReturnType => TypeValue.Logical.Nullable (an override, not a base argument)
    from pbix_mcp.m.covid_lists import DECLARED_RETURNS
    assert DECLARED_RETURNS["Text.Contains"] == MType("logical", True)
    t = evaluate('Table.TransformColumns(#table({"a"}, {{"x"}}), {"a", Text.Contains})')
    assert t.types[0] == MType("logical", True)


class TestTableItemAccess:
    """TableValue.this[Value] and TryGetValue (x{i}, x{i}?): AsInteger32, a negative index an error even with ?, a
    key looked up by SelectRows(key).Take(2); ValueException's details."""

    T = '#table({"a"}, {{1}, {1}, {error "e"}})'

    def test_a_negative_index_is_an_error_even_with_optional(self):
        for q in ("?", ""):
            e = err('#table({"a"}, {{1}}){-1}' + q)
            assert e.message == "The index cannot be negative." and e.detail["Index"] == -1

    def test_a_fractional_index_is_the_int32_cast(self):
        assert err('#table({"a"}, {{1}}){1.5}?').message == err("{1}{1.5}?").message
        assert err('#table({"a"}, {{1}}){1.5}?').message == "The number is out of range of a 32 bit integer value."

    def test_a_key_stops_at_its_second_match(self):
        e = err(self.T + "{[a = 1]}?")
        assert e.message == "The key matched more than one row in the table."
        assert e.detail.fields.keys() == {"Key", "Table"} and e.detail["Key"]["a"] == 1

    def test_a_missing_key_names_key_and_table(self):
        e = err('#table({"a"}, {{1}}){[a = 2]}')
        assert e.message == "The key didn't match any rows in the table." and e.detail["Key"]["a"] == 2

    def test_details(self):
        e = err('{1}{"a"}')
        assert e.message == "We cannot apply an index of type Text." and e.detail["Index"] == "a"
        assert e.detail["Value"] == [1]
        assert err("{1}{5}").detail == [1]
        assert isinstance(err('#table({"a"}, {{1}}){5}').detail, Table)
        assert evaluate('#table({"a"}, {{1}}){5}?') is None


def test_m7_m36_a_wrong_argument_count_as_value_exception_words_it():
    # ValueException.InvalidArguments(function, args): Exact when Min = Max, else between Min and Max;
    # detail [Pattern = null, Arguments = the arguments]
    e = err('List.Contains({1}, 1, {(x, y) => x, Comparer.Ordinal})')
    assert e.message == "1 arguments were passed to a function which expects 2."
    assert e.detail["Pattern"] is None and list(e.detail["Arguments"]) == [1]
    assert err("List.First()").message == "0 arguments were passed to a function which expects between 1 and 2."
