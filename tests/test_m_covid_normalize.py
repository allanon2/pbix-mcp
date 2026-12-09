"""Power Query's query normalizer (audit M.N, MN1-MN19): the function's expression before and after, each rule's
case worked out from the rule. ``show`` prints a constant as <value> and a constant function as <name> or <fn ...>."""
import datetime as dt

import pytest

from pbix_mcp.m import ast, evaluate
from pbix_mcp.m.normalize import convertible, expression_of, normalize, show
from pbix_mcp.m.values import MError
from tests.tick_values import ticked  # #407: expected values as M's tick types


def norm(text: str):
    fn = evaluate(text)
    return normalize(expression_of(fn), fn.closure[0])


def n(text: str) -> str:
    return show(norm(text))


def test_mn1_names_and_literals_become_constants():
    assert show(expression_of(evaluate("each List.Sum([v]) + 1"))) == "(_) => (<List.Sum>(_[v]) + <1>)"


def test_mn1_a_step_is_its_value():
    # a captured let member is a constant of its value (NZ13, measured nz22); a failing one stays a field read (below)
    assert show(expression_of(evaluate("let k = 5 in each [v] + k"))) == "(_) => (_[v] + <5>)"
    assert n("let k = 5 in each [v] + k") == "(_) => (_[v] + <5>)"


def test_mn1_a_failing_step_stays_a_field_access_that_converts():
    out = norm('let a = error "e" in each [v] + a')
    assert show(out) == "(_) => (_[v] + <[a=<error>]>[a])"
    assert convertible(out)


def test_mn1_a_parameter_of_an_enclosing_function_is_its_value():
    fn = evaluate("((p) => each [v] + p)(5)")
    assert show(expression_of(fn)) == "(_) => (_[v] + <5>)"


def test_mn2_library_function_has_no_expression():
    assert expression_of(evaluate("List.Sum")) is None


def test_mn5_constant_binary_folds():
    assert n("each [v] + (1 + 2)") == "(_) => (_[v] + <3>)"


def test_mn5_failing_binary_stays():
    assert n('each [v] + (1 + "a")') == "(_) => (_[v] + (<1> + <'a'>))"


def test_mn6_constant_unary_folds():
    assert n("each -(1 + 1) * [v]") == "(_) => (<-2> * _[v])"


def test_mn7_constant_invocation_runs():
    assert n("each List.Sum({1, 2}) + [v]") == "(_) => (<3> + _[v])"
    assert n("each List.First({4, 5}) + [v]") == "(_) => (<4> + _[v])"


def test_mn7_failing_invocation_stays():
    assert n('each List.Select({1}, 1) + [v]') == "(_) => (<List.Select>(<{1}>, <1>) + _[v])"


def test_mn8_coalesce_with_a_constant_left():
    assert n("each null ?? [v]") == "(_) => _[v]"
    assert n("each 1 ?? [v]") == "(_) => <1>"


def test_mn9_absorbing_logical_constants():
    assert n("each [v] > 1 and false") == "(_) => <False>"
    assert n("each true or [v]") == "(_) => <True>"
    assert n("each [v] > 1 or true") == "(_) => <True>"
    assert n("each [v] and true") == "(_) => (_[v] and <True>)"


def test_mn10_constant_item_access():
    assert n("each {1, 2}{1} + [v]") == "(_) => (<2> + _[v])"
    assert n("each {1}{5} + [v]") == "(_) => (<{1}>{<5>} + _[v])"


def test_mn11_constant_record_then_mn12_field():
    assert n("each [a = 1][a] + [v]") == "(_) => (<1> + _[v])"
    assert n("each [a = 1][b]?") == "(_) => <None>"
    assert n("each [a = 1][b]") == "(_) => <[a=1]>[b]"


def test_mn13_constant_if():
    assert n("each if 1 > 2 then [v] else [w]") == "(_) => _[w]"


def test_mn15_associative_constants_combine():
    assert n("each 1 + (2 + [v])") == "(_) => (<3> + _[v])"
    assert n("each [v] + 1 + 2") == "(_) => (_[v] + <3>)"
    assert n('each "a" & ("b" & [t])') == "(_) => (<'ab'> & _[t])"


def test_mn17_an_m_function_with_simple_arguments_is_inlined():
    assert n("let f = (x) => List.Sum(x) in each f([v])") == "(_) => <List.Sum>(_[v])"


def test_mn17_padding_optional_parameters_with_null():
    assert n("let f = (x, optional y) => y ?? List.Sum(x) in each f([v])") == "(_) => <List.Sum>(_[v])"


def test_mn18_an_argument_not_simple_blocks_inlining():
    assert n("let f = (x) => List.Sum(x) in each f(List.Select([v], each _ > 1))") == \
        "(_) => <fn (x) => List.Sum(x)>(<List.Select>(_[v], <fn (_') => (_' > <1>)>))"


def test_mn17_the_complexity_limit():
    small = " + ".join(["x"] * 200)      # 399 nodes: inlined
    big = " + ".join(["x"] * 300)        # 599 nodes: over 500, kept
    assert "<fn" not in n(f"let f = (x) => {small} in each f([v])")
    assert n(f"let f = (x) => {big} in each f([v])").startswith("(_) => <fn (x) =>")


def test_mn18_a_let_variable_shadows_an_inlined_parameter():
    assert n("let f = (x) => let x = 1 in x in each f([v])") == "(_) => <1>"   # `[x = 1][x]` folds (CMP 190-200)
    assert n("let f = (x) => let x = 1 in x + 0 in each f([v])") == "(_) => let x = <1> in (x + <0>)"


def test_mn18_let_is_not_inlined():
    out = norm("each let s = List.Select([v], each _ > 1) in List.First(s)")
    assert show(out) == "(_) => let s = <List.Select>(_[v], <fn (_') => (_' > <1>)>) in <List.First>(s)"
    assert not convertible(out)


def test_mn19_a_closed_nested_function_becomes_a_constant():
    assert n("each List.Sum(List.Select([v], each _ > 1))") == \
        "(_) => <List.Sum>(<List.Select>(_[v], <fn (_') => (_' > <1>)>))"


def test_mn19_a_nested_function_reading_the_parameter_is_invoked_with_it():
    out = norm("(t) => List.Sum(List.Select(t[v], (x) => x = t[v]{0}))")
    assert show(out) == "(t) => <List.Sum>(<List.Select>(t[v], <fn (t) => (x) => (x = t[v]{<0>})>(t)))"


def test_mn19_a_let_inside_the_nested_function_stays_inside():
    assert n("each List.Select([v], (x) => let y = x in y > 1)") == \
        "(_) => <List.Select>(_[v], <fn (x) => let y = x in (y > <1>)>)"


@pytest.mark.parametrize("text,ok", [
    ("each List.Sum([v]) + 1", True),
    ("each if [k] = 1 then List.Sum([v]) else -List.Sum([w])", True),
    ("Table.RowCount", None),
    ("each {List.Sum([v])}", False),
    ("each [a = List.Sum([v])]", False),
    ("each [v]{0}", False),
    ("each try List.Sum([v]) otherwise 0", False),
    ("each Missing.Name([v])", False),
    ("(a, b) => List.Sum(a[v])", False),
])
def test_mr3_the_shapes_that_convert(text, ok):
    fn = evaluate(text)
    expr = expression_of(fn)
    if ok is None:
        assert expr is None
        return
    assert convertible(normalize(expr, fn.closure[0])) is ok


def test_mn14_list_sum_of_a_literal_list_expands():
    s = "<List.Sum>(_[v])"
    assert n("each List.Sum({List.Sum([v]), null, 2})") == f"(_) => (if ({s} = <None>) then <0> else {s} + <2>)"
    assert n("each List.Sum({List.Sum([v]), List.Sum([w])})").startswith(
        f"(_) => if (({s} = <None>) and (<List.Sum>(_[w]) = <None>)) then <None> else (if")
    assert n("each List.Sum({})") == "(_) => <None>"


def test_mn14_more_than_ten_members_stay():
    items = ", ".join(["[v]"] * 11)
    assert n(f"each List.Sum({{{items}}})").startswith("(_) => <List.Sum>({")


def test_mn13_an_if_of_constants_compared_with_a_constant():
    c = "(<List.Sum>(_[v]) > <1>)"
    assert n("each (if List.Sum([v]) > 1 then 1 else 2) > 0") == "(_) => <True>"
    assert n("each (if List.Sum([v]) > 1 then 1 else 2) = 1") == f"(_) => {c}"
    assert n("each (if List.Sum([v]) > 1 then 1 else 2) = 2") == f"(_) => (not {c})"
    assert n("each (if List.Sum([v]) > 1 then 1 else 2) = 3") == "(_) => <False>"
    assert n("each (if List.Sum([v]) > 1 then 1 else 2) + 3") == \
        f"(_) => (if {c} then <1> else <2> + <3>)"


def test_mn13_list_contains_of_an_empty_constant_list():
    assert n("each List.Contains({}, List.Sum([v]))") == "(_) => <False>"
    assert n("each List.Contains({1}, List.Sum([v]))") == "(_) => <List.Contains>(<{1}>, <List.Sum>(_[v]))"


D1 = "<datetime.date(2024, 1, 1)>"
NOW = "<DateTime.LocalNow>()"


def test_mn13_temporal_a_date_against_a_datetime_argument_becomes_a_range():
    lo, hi = (f"<{ticked(dt.datetime(2024, 1, d))!r}>" for d in (1, 2))
    assert n("each Date.From(DateTime.LocalNow()) = #date(2024, 1, 1)") == ticked(f"(_) => (({NOW} >= {lo}) and ({NOW} < {hi}))")
    assert n("each Date.From(DateTime.LocalNow()) <> #date(2024, 1, 1)") == ticked(f"(_) => (({NOW} < {lo}) or ({NOW} >= {hi}))")
    assert n("each Date.From(DateTime.LocalNow()) > #date(2024, 1, 1)") == ticked(f"(_) => ({NOW} >= {hi})")
    assert n("each Date.From(DateTime.LocalNow()) <= #date(2024, 1, 1)") == ticked(f"(_) => ({NOW} < {hi})")
    assert n("each Date.From(DateTime.LocalNow()) < #date(2024, 1, 1)") == ticked(f"(_) => ({NOW} < {lo})")
    assert n("each #date(2024, 1, 1) < Date.From(DateTime.LocalNow())") == ticked(f"(_) => ({NOW} >= {hi})")   # swapped


def test_mn13_temporal_a_nullable_argument_is_not_folded():
    assert n("each Date.From(Date.From(List.First([v]))) = #date(2024, 1, 1)") == \
        f"(_) => (<Date.From>(<Date.From>(<List.First>(_[v]))) = {D1})"


@pytest.fixture
def datetime_from(monkeypatch):
    from pbix_mcp.m.evaluate import LIBRARY
    from pbix_mcp.m.values import Function
    monkeypatch.setitem(LIBRARY, "DateTime.From", Function("DateTime.From", lambda v: v, 1, 2))


DTF = "let d = (x) as date => x in each "


def test_mn13_temporal_a_datetime_with_a_time_against_a_date_drops_the_group(datetime_from):
    t = "#datetime(2024, 1, 1, 12, 0, 0)"
    assert n(DTF + f"DateTime.From(d(List.First([v]))) = {t}") == "(_) => <False>"
    assert n(DTF + f"DateTime.From(d(List.First([v]))) <> {t}") == "(_) => <True>"
    assert n(DTF + f"DateTime.From(d(List.First([v]))) >= {t}").endswith(f"(<List.First>(_[v])) > {D1})")
    assert n(DTF + f"DateTime.From(d(List.First([v]))) < {t}").endswith(f"(<List.First>(_[v])) <= {D1})")
    assert n(DTF + "DateTime.From(d(List.First([v]))) = #datetime(2024, 1, 1, 0, 0, 0)").endswith(
        f"(<List.First>(_[v])) = {D1})")


def test_mn13_temporal_list_contains(datetime_from):
    assert n(DTF + "List.Contains({#datetime(2024, 1, 1, 12, 0, 0)}, DateTime.From(d(List.First([v]))))") == \
        "(_) => <False>"
    assert n(DTF + "List.Contains({#datetime(2024, 1, 1, 0, 0, 0)}, DateTime.From(d(List.First([v]))))").startswith(
        f"(_) => <List.Contains>(<{{datetime.date(2024, 1, 1)}}>, <fn")


def test_mn13_temporal_the_conversion_must_match_the_constant_kind():
    out = n("let d = (x) as date => x in each Date.From(d(List.First([v]))) = #datetime(2024, 1, 1, 12, 0, 0)")
    assert out.endswith(f"= <{ticked(dt.datetime(2024, 1, 1, 12))!r}>)") and "<Date.From>(" in out


def test_mn9_a_right_constant_folds_only_a_left_typed_logical_or_null():
    # ConstantFoldingVisitor.VisitBinary: with the constant on the right, TryFoldLogical runs only when
    # IsLogicalOrNull(left) (typeflow); List.First is declared any, so nothing folds.
    assert n("each List.First([v]) and false") == "(_) => (<List.First>(_[v]) and <False>)"
    assert n("each List.First([v]) or true") == "(_) => (<List.First>(_[v]) or <True>)"
    # OperatorTypeflowModels: any > number is nullable logical; List.Contains is declared logical
    assert n("each List.First([v]) > 1 and false") == "(_) => <False>"
    assert n("each List.Contains([v], 1) or true") == "(_) => <True>"
    # and/or of an any and a logical is nullable logical; an if of two logicals is logical (TypeAlgebra.Union)
    assert n("each (List.First([v]) and ([v] = 1)) and false") == "(_) => <False>"
    # a constant on the left folds whatever the right (no typeflow check)
    assert n("each false and List.First([v])") == "(_) => <False>"
    assert n("each true or List.First([v])") == "(_) => <True>"


def test_mn9_an_if_is_typed_by_the_union_of_its_branches():
    # TypeflowVisitor.VisitIf: TypeAlgebra.Union(true case, false case)
    assert n("each (if [v] = 1 then [v] > 3 else [v] > 2) and false") == "(_) => <False>"
    assert n("each (if [v] = 1 then null else [v] > 2) and false") == "(_) => <False>"
    assert n("each (if [v] = 1 then List.First([v]) else true) and false") != "(_) => <False>"


def test_mn14_a_constant_list_is_read_and_never_expanded():
    """Review 2026-12-01 (B-N3): TryAsListExpression's constant case reads a buffered list's items, then answers
    false (CFV 636-644): List.Sum of a constant list stays an invocation; an error item's error leaves the normalizer
    (nothing catches it). Code only."""
    assert n('each List.Sum({"a"}) + [v]') == "(_) => (<List.Sum>(<{'a'}>) + _[v])"
    with pytest.raises(MError) as e:
        norm('let xs = {1, error "e"} in each List.Sum(xs) + [v]')
    assert e.value.message == "e"
    eleven = ", ".join(["1"] * 10) + ', error "e"'
    assert n(f"let xs = {{{eleven}}} in each List.Sum(xs) + [v]").startswith("(_) => (<List.Sum>(")   # > 10: not read


def test_mn13_list_contains_reads_every_constant_item_uncaught():
    """Review 2026-12-01 (B-S4, B-N4): the List.Contains fold reads each item's value with no catch (CFV 262-273).
    Code only; probe e_B-S4 pending."""
    with pytest.raises(MError) as e:
        norm('let bad = {error "e"} in each List.Contains(bad, [v])')
    assert e.value.message == "e"


def test_mn10_a_failed_access_keeps_its_question_mark():
    """Review 2026-12-01 (B-S1): the fold tries a required access; its error leaves the node as written (CFV 324-338)."""
    body = norm("each {1}{5}? = [v]").body
    assert isinstance(body.left, ast.ItemAccess) and body.left.optional is True
    body = norm("each {1}{5} = [v]").body
    assert isinstance(body.left, ast.ItemAccess) and body.left.optional is False
    assert n("each {1, 2}{1}? = [v]") == "(_) => (<2> = _[v])"
