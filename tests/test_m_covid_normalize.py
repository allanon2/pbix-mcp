"""Power Query's query normalizer (audit M.N, MN1-MN19): the function's expression before and after, each rule's
case worked out from the rule. ``show`` prints a constant as <value> and a constant function as <name> or <fn ...>."""
import pytest

from pbix_mcp.m import evaluate
from pbix_mcp.m.normalize import convertible, expression_of, normalize, show


def norm(text: str):
    fn = evaluate(text)
    return normalize(expression_of(fn), fn.closure[0])


def n(text: str) -> str:
    return show(norm(text))


def test_mn1_names_and_literals_become_constants():
    assert show(expression_of(evaluate("each List.Sum([v]) + 1"))) == "(_) => (<List.Sum>(_[v]) + <1>)"


def test_mn1_a_step_becomes_its_value():
    assert show(expression_of(evaluate("let k = 5 in each [v] + k"))) == "(_) => (_[v] + <5>)"


def test_mn1_a_failing_name_stays_a_name():
    assert show(expression_of(evaluate('let a = error "e" in each [v] + a'))) == "(_) => (_[v] + a)"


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


def test_mn7_failing_invocation_stays():
    assert n('each List.Sum({"a"}) + [v]') == "(_) => (<List.Sum>(<{'a'}>) + _[v])"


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
    assert n("let f = (x) => let x = 1 in x in each f([v])") == "(_) => let x = <1> in x"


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
