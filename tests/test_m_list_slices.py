"""#390: List.Buffer, Sort, Reverse, FirstN, LastN, Skip, RemoveFirstN, Range, RemoveLastN, Alternate, Split and
Combine, rule by rule (audit-m-lists.md, LX1-LX35; read from Desktop 2.157's engine code). Item types are checked
against Desktop's measured answers by pivot-studio's test_m_desktop (ty_probe_01-04)."""
import pytest

from pbix_mcp.m import MError, Refusal, evaluate as _evaluate
from pbix_mcp.m.values import force


def _read(v):
    """A result read whole, as a host shows it: a list's items enumerated and each item's value read."""
    v = force(v)
    if isinstance(v, list):
        return [_read(x) for x in v]
    return v


def evaluate(m: str):
    return _read(_evaluate(m))


def err(m: str) -> MError:
    with pytest.raises(MError) as e:
        evaluate(m)
    return e.value


def message(m: str) -> str:
    return err(m).message


def refusal_message(m: str) -> str:
    with pytest.raises(Refusal) as e:
        _read(evaluate(m))
    return e.value.message


# --- LX4, LX5: the range errors' argument names and CountOrCondition --------------------------------------------------

@pytest.mark.parametrize("m, name", [
    ("List.FirstN({1, 2}, -1)", "count"),
    ("List.LastN({1, 2}, -1)", "count"),
    ("List.Skip({1, 2}, -1)", "countOrCondition"),
    ("List.RemoveFirstN({1, 2}, -1)", "countOrCondition"),
    ("List.RemoveLastN({1, 2}, -1)", "countOrCondition"),
    ("List.Range({1, 2}, -1)", "countOrCondition"),
    ("List.Range({1, 2}, 0, -1)", "count"),
    ("List.Alternate({1, 2}, -1)", "countOrCondition"),
    ("List.Alternate({1, 2}, -1, 1)", "count"),
    ("List.Alternate({1, 2}, 1, -1)", "repeatInterval"),
    ("List.Alternate({1, 2}, 1, 1, -1)", "offset"),
    ("List.Split({1, 2}, 0)", "pageSize"),
    ("List.Split({1, 2}, -3)", "pageSize"),
])
def test_out_of_range_names(m, name):
    e = err(m)
    assert (e.reason, e.message) == ("Expression.Error", f"The '{name}' argument is out of range.")


@pytest.mark.parametrize("m", [
    'List.FirstN({1, 2}, "x")', "List.FirstN({1, 2}, null)", "List.LastN({1, 2}, true)",
    "List.LastN({1, 2})", "List.LastN({1, 2}, null)", 'List.Skip({1, 2}, "x")', "List.RemoveLastN({1, 2}, {1})",
])
def test_not_count_or_condition(m):
    e = err(m)
    assert e.message == "We expected a CountOrCondition value."


def test_count_or_condition_detail_is_the_list():
    assert err('List.FirstN({1, 2}, "x")').detail == [1, 2]
    assert err('List.RemoveLastN({1, 2}, "x")').detail == [2, 1]   # LX18: the reversed list


# --- LX3: the whole-number conversions and their order ----------------------------------------------------------------

def test_fractional_counts():
    assert message("List.FirstN({1, 2}, 1.5)") == "The number is out of range of a 32 bit integer value."
    assert message("List.Skip({1, 2}, 1.5)") == "The number is out of range of a 32 bit integer value."
    assert message("List.LastN({1, 2}, 1.5)") == "The number is out of range of a 64 bit integer value."
    assert message("List.LastN({1, 2}, -1.5)") == "The number is out of range of a 64 bit integer value."   # LX12: first
    assert message("List.FirstN({1, 2}, -0.5)") == "The 'count' argument is out of range."              # LX8: range first
    assert message("List.Split({1, 2}, 0.5)") == "The number is out of range of a 32 bit integer value."  # LX25: int first
    assert message("List.LastN({1, 2}, 2147483648)") == "The 'count' argument is out of range."


def test_argument_kinds():
    assert message("List.FirstN(null, 1)") == "We cannot convert the value null to type List."
    assert message("List.Split({1}, null)") == "We cannot convert the value null to type Number."
    assert message("List.Alternate({1}, null)") == "We cannot convert the value null to type Number."
    assert message("List.Alternate({1}, 1, null, 1)") == "We cannot convert the value null to type Number."   # LX22
    assert err("List.Range({1}, null)").reason == "Expression.Error"   # the M function's parameter check (J13)
    assert message("List.FirstN({1})") == "1 arguments were passed to a function which expects 2."


# --- LX8-LX16: FirstN, LastN, Skip ----------------------------------------------------------------------------------

def test_counts():
    assert evaluate("List.FirstN({1, 2, 3}, 2)") == [1, 2]
    assert evaluate("List.FirstN({1, 2, 3}, 0)") == []
    assert evaluate("List.FirstN({1, 2, 3}, 9)") == [1, 2, 3]
    assert evaluate("List.FirstN({1, 2, 3}, 2.0)") == [1, 2]
    assert evaluate("List.LastN({1, 2, 3, 4, 5}, 2)") == [4, 5]
    assert evaluate("List.LastN({1, 2, 3}, 9)") == [1, 2, 3]
    assert evaluate("List.LastN({1, 2, 3}, 0)") == []
    assert evaluate("List.Skip({1, 2, 3})") == [2, 3]
    assert evaluate("List.Skip({1, 2, 3}, null)") == [2, 3]
    assert evaluate("List.Skip({1, 2, 3}, 9)") == []
    assert evaluate("List.RemoveFirstN({1, 2, 3}, 2)") == [3]
    assert evaluate("List.RemoveLastN({1, 2, 3})") == [1, 2]
    assert evaluate("List.RemoveLastN({1, 2, 3, 4}, 3)") == [1]


def test_conditions():
    assert evaluate("List.FirstN({1, 2, 5, 1}, each _ < 3)") == [1, 2]
    assert evaluate("List.Skip({1, 2, 5, 1}, each _ < 3)") == [5, 1]
    assert evaluate("List.LastN({1, 5, 2, 1}, each _ < 3)") == [2, 1]
    assert evaluate("List.RemoveLastN({5, 4, 2, 6, 4}, each _ > 3)") == [5, 4, 2]   # Microsoft's example


def test_condition_result_must_be_logical():
    assert message("List.FirstN({1, 2}, each null)") == "We cannot convert the value null to type Logical."
    assert message("List.LastN({1, 2}, each 1)") == "We cannot convert the value 1 to type Logical."


def test_first_n_reads_no_further_than_it_needs():
    assert evaluate('List.FirstN({1, 2, error "x"}, 2)') == [1, 2]
    assert evaluate("List.FirstN(List.Select({1, 2, 3}, each if _ = 3 then error \"x\" else true), 2)") == [1, 2]


def test_take_while_stops_reading_at_the_first_false():
    assert evaluate('List.FirstN({1, 5, error "x"}, each _ < 3)') == [1]
    assert message('List.FirstN({1, error "x", 5}, each _ < 3)') == "x"


def test_skip_passes_items_unread():
    assert evaluate('List.Count(List.Skip({error "x", 2, 3}, 1))') == 2
    assert evaluate('List.Skip({1, 5, error "x", 4}, each _ < 3){0}') == 5           # LX16: the rest untested
    assert evaluate('List.Count(List.Skip({1, 5, error "x", 4}, each _ < 3))') == 3


def test_a_reference_keeps_its_error_to_itself():
    assert evaluate('try List.FirstN({error "x", 2}, 2){0} otherwise "e"') == "e"
    assert evaluate('List.FirstN({error "x", 2}, 2){1}') == 2
    assert evaluate('List.Count(List.Reverse({error "x", 2}))') == 2


# --- LX17, LX18: the M-defined ones -----------------------------------------------------------------------------------

def test_range():
    assert evaluate("List.Range({1..10}, 6)") == [7, 8, 9, 10]          # Microsoft's examples
    assert evaluate("List.Range({1..10}, 6, 2)") == [7, 8]
    assert evaluate("List.Range({1, 2, 3}, 9)") == []
    assert evaluate("List.Range({1, 2, 3}, 1, 9)") == [2, 3]
    assert message("List.Range({1, 2}, -1, -1)") == "The 'countOrCondition' argument is out of range."   # offset first


def test_m_defined_functions_read_the_librarys_names():
    assert evaluate("let List.Skip = (l, n) => {} in List.Range({1, 2, 3}, 1)") == [2, 3]


# --- LX19, LX21-LX25: Reverse, Alternate, Buffer, Split ---------------------------------------------------------------

def test_reverse():
    assert evaluate("List.Reverse({1, 2, 3})") == [3, 2, 1]
    assert evaluate("List.Reverse({})") == []


@pytest.mark.parametrize("m, expected", [
    ("List.Alternate({1..10}, 1)", [2, 3, 4, 5, 6, 7, 8, 9, 10]),     # Skip (LX21)
    ("List.Alternate({1..10}, 1, 1)", [2, 4, 6, 8, 10]),
    ("List.Alternate({1..10}, 1, 1, 1)", [1, 3, 5, 7, 9]),
    ("List.Alternate({1..10}, 0, 1)", [1, 2, 3, 4, 5, 6, 7, 8, 9, 10]),
    ("List.Alternate({1..10}, 0, 0)", []),
    ("List.Alternate({1..10}, 2, 0, 1)", [1]),
    ("List.Alternate({1..10}, 1, 2, 1)", [1, 3, 4, 6, 7, 9, 10]),
])
def test_alternate(m, expected):
    assert evaluate(m) == expected


def test_buffer():
    assert evaluate("List.Buffer({1, 2, 3})") == [1, 2, 3]
    assert evaluate('List.Count(List.Buffer({1, error "x", 3}))') == 3
    assert evaluate('try List.Buffer({1, error "x", 3}){1} otherwise "e"') == "e"
    e = err('List.Buffer(List.Select({1, 2}, each if _ = 2 then error "x" else true))')   # at the call (LX24)
    assert e.message == "x"


def test_split():
    assert evaluate("List.Split({1, 2, 3, 4, 5}, 2)") == [[1, 2], [3, 4], [5]]
    assert evaluate("List.Split({}, 2)") == []
    assert evaluate("List.Count(List.Split({1, 2, 3, 4, 5}, 2))") == 3
    assert evaluate("List.Split({1, 2, 3, 4, 5}, 2){1}") == [3, 4]


def test_split_page_reads_only_what_it_reads():
    # the first page's first item, read through the shared pass: item 1's error is not reached
    src = 'List.Transform({1, 2, 3}, each if _ = 2 then error "x" else _)'
    assert evaluate(f"List.Split({src}, 2){{0}}{{0}}") == 1
    assert evaluate(f"try List.Split({src}, 2){{0}}{{1}} otherwise \"e\"") == "e"
    sel = 'List.Select({1, 2, 3, 4}, each if _ = 2 then error "x" else true)'   # an enumeration failure
    assert evaluate(f"List.Split({sel}, 2){{0}}{{0}}") == 1
    assert message(f"List.Count(List.Split({sel}, 2))") == "x"


# --- LX26, LX27: Combine ----------------------------------------------------------------------------------------------

def test_combine():
    assert evaluate("List.Combine({{1, 2}, {3}, {}})") == [1, 2, 3]
    assert evaluate("List.Combine({})") == []
    assert message("List.Combine({{1}, 2})") == "We cannot convert the value 2 to type List."
    assert evaluate("List.Combine({{1}, 2}){0}") == 1                  # cast when reached (LX26)
    assert evaluate('List.Combine({{error "x", 2}}){1}') == 2


# --- LX28-LX35: Sort --------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("criteria, expected", [
    ("", [1, 2, 3]),
    (", null", [1, 2, 3]),
    (", Order.Ascending", [1, 2, 3]),
    (", Order.Descending", [3, 2, 1]),
    (", 2", [3, 2, 1]),                               # LX28: any other non-function value is descending
    (', "x"', [3, 2, 1]),
    (", true", [3, 2, 1]),
    (", 0.0", [1, 2, 3]),
    (", each -_", [3, 2, 1]),                         # a key selector
    (", (x, y) => if x < y then 1 else if x > y then -1 else 0", [3, 2, 1]),   # a comparer
    (", (x, optional y) => if x < y then 1 else if x > y then -1 else 0", [3, 2, 1]),   # 2 parameters: a comparer
    (", (optional x) => -x", [3, 2, 1]),              # 1 parameter, optional: a key selector
    (", {each -_, Order.Descending}", [1, 2, 3]),
    (", {each -_, 5}", [1, 2, 3]),                    # LX30: a number other than Ascending is descending
    (", {{each _, Order.Descending}}", [3, 2, 1]),
    (", {each 0, each -_}", [3, 2, 1]),               # LX29: each item a key selector, in turn
    (", {}", [2, 3, 1]),                              # LX29: no criteria, every pair equal
    (", {Order.Descending}", None),
])
def test_sort_criteria(criteria, expected):
    m = f"List.Sort({{2, 3, 1}}{criteria})"
    if expected is None:
        assert message(m) == "We cannot convert the value 1 to type Function."      # LX29
    else:
        assert evaluate(m) == expected


def test_sort_criteria_errors():
    assert message("List.Sort({1, 2}, {{}})") == "We expected a ListComparisonCriteria value."   # LX30
    assert message("List.Sort({2, 1}, (x, y) => null)") == "We cannot convert the value null to type Number."
    assert message("List.Sort({2, 1}, (x, y) => 0.5)") == "The number is out of range of a 32 bit integer value."
    assert message("List.Sort({{1}, {2}})") == "We cannot apply operator < to types List and List."   # V3


def test_sort_reads_every_value_but_counts_unsorted():
    assert message('List.Sort({error "x"})') == "x"                                     # LX32: even one item
    assert evaluate("List.Count(List.Sort({{1}, {2}}))") == 2                           # the count isn't sorted
    assert evaluate("List.Sort({3, null, 1})") == [None, 1, 3]                          # nulls first (V2)


def test_sort_ties_follow_introsort():
    # 20 items, 2 distinct keys: Array.Sort's introsort, not a stable sort (LX32)
    from pbix_mcp.m.table_ops import introsort
    keys = [(i * 7) % 2 for i in range(20)]
    order = list(range(20))
    introsort(order, lambda a, b: (keys[a] > keys[b]) - (keys[a] < keys[b]))
    stable = sorted(range(20), key=lambda i: keys[i])
    assert order != stable                                                                # the oracle tells them apart
    rows = ", ".join(f"[k = {keys[i]}, i = {i}]" for i in range(20))
    m = f"List.Transform(List.Sort({{{rows}}}, each [k]), each [i])"
    assert evaluate(m) == order


def test_bad_comparer():
    assert refusal_message("List.Sort({1..40}, (x, y) => -1)") == \
        "List.Sort: a comparer giving inconsistent results isn't supported yet."           # LX33
    assert message('Table.Sort(Table.FromColumns({{1..40}}), (x, y) => -1)[Column1]') == \
        "The custom comparer resulted in an invalid sort."                                  # S10


# --- review 2026-12-05 ------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("m, text", [
    ('List.FirstN(List.Sort({1, error "x"}), 0)', "x"),               # TakeEnumerator opens its source at once
    ('List.FirstN(List.Sort({2, 1}, (x, y) => error "c"), 0)', "c"),
    ('List.FirstN(List.Reverse(List.Select({1, 2}, each error "s")), 0)', "s"),
    ('List.Alternate(List.Sort({1, error "x"}), 0, 0)', "x"),
    ('List.Skip(List.Sort({1, error "x"}), 5)', "x"),
])
def test_an_enumerator_opens_its_source(m, text):
    assert message(m) == text


def test_last_n_zero_reads_nothing():
    assert evaluate('List.LastN(List.Sort({1, error "x"}), 0)') == []     # ListValue.Empty before enumerating


def test_combine_can_be_retyped():
    assert evaluate("Value.Type(Value.ReplaceType(List.Combine({{1}, {2}}), type {number})) = type list") is False
    assert evaluate("Value.ReplaceType(List.Combine({{1}, {2}}), type {number})") == [1, 2]
