"""An M function's typed parameters and return type, and the ``as`` operator (pivot-studio #393, J13).

Desktop's compiler rewrites a typed function before evaluation (TypeRemovalVisitor.VisitFunction): the body runs in
an untyped function invoked with ``Value.As(x, T)`` for each typed parameter (``nullable T`` for an optional one),
its result wrapped in ``as R`` when a return type is written, and the whole ascribed its declared type by
Value.ReplaceType. ``as`` is Value.As, which is ``value.As(type)``: ``Is(type)`` or ValueException.CastTypeMismatch,
whose Detail is ``[Value, Type]`` (the type object itself). Arguments are evaluated before the invocation, in order
(InstructionInvocationInstruction), so an unread parameter is still checked, the first one first.
"""
import pytest

from pbix_mcp.m import MError, evaluate


def err(m):
    with pytest.raises(MError) as e:
        evaluate(m)
    return e.value


def message(m):
    return err(m).message


@pytest.mark.parametrize("m, text", [
    ("((x as number) => x)(null)", "We cannot convert the value null to type Number."),
    ('((x as number) => x)("abc")', 'We cannot convert the value "abc" to type Number.'),
    ('((x as number) => x)("abcdefghijklmnopqrstuvwxyz")',
     'We cannot convert the value "abcdefghijklmnopqrst..." to type Number.'),
    ("((x as text) => x)(1)", "We cannot convert the value 1 to type Text."),
    ("((x as text) => x)(true)", "We cannot convert the value true to type Text."),
    ("((x as text) => x)(#date(2020, 1, 2))", "We cannot convert the value #date(2020, 1, 2) to type Text."),
    ("((x as number) => x)({1})", "We cannot convert a value of type List to type Number."),
    ("((x as number) => x)([a = 1])", "We cannot convert a value of type Record to type Number."),
    ("((x as number) => x)(type text)", "We cannot convert Type to Number type."),
    ("((x as list) => x)(null)", "We cannot convert the value null to type List."),
    ("((x as anynonnull) => x)(null)", "We cannot convert the value null to type Any."),
    # the return type: the inner call's result `as R`
    ('((x) as number => "a")(1)', 'We cannot convert the value "a" to type Number.'),
    ("(() as text => null)()", "We cannot convert the value null to type Text."),
    # the `as` operator is Value.As
    ('"a" as number', 'We cannot convert the value "a" to type Number.'),
    ("null as text", "We cannot convert the value null to type Text."),
    ("{1} as record", "We cannot convert a value of type List to type Record."),
    ("type text as number", "We cannot convert Type to Number type."),
    # ListModule's M functions are M functions (J13)
    ("List.Range({1}, null)", "We cannot convert the value null to type Number."),
])
def test_a_typed_check_raises_the_cast_mismatch(m, text):
    e = err(m)
    assert (e.reason, e.message) == ("Expression.Error", text)


def test_the_detail_is_the_value_and_the_type_object():
    assert evaluate('(try ((x as number) => x)("a"))[Error][Detail][Value]') == "a"
    assert evaluate("(try ((x as number) => x)(null))[Error][Detail][Type] = type number") is True
    assert evaluate("Text.Combine(Record.FieldNames((try ((x as number) => x)(null))[Error][Detail]), \",\")") \
        == "Value,Type"
    # an optional parameter is checked against `nullable T`, and that type is the Detail's
    assert evaluate('Type.IsNullable((try ((optional x as number) => x)("a"))[Error][Detail][Type])') is True
    assert evaluate('Type.IsNullable((try ((x as number) => x)("a"))[Error][Detail][Type])') is False
    assert evaluate('Type.IsNullable((try ("a" as nullable number))[Error][Detail][Type])') is True


def test_an_optional_parameter_takes_null_and_absence():
    assert evaluate("((optional x as number) => x)()") is None
    assert evaluate("((optional x as number) => x)(null)") is None
    assert message('((optional x as number) => x)("a")') == 'We cannot convert the value "a" to type Number.'


def test_every_argument_is_checked_first_to_last_before_the_body():
    assert message("((x as number) => 1)(null)") == "We cannot convert the value null to type Number."
    assert message('((x as number, y as text) => 1)("a", 1)') == 'We cannot convert the value "a" to type Number.'
    assert message('((x as number, y as text) => error "body")(1, 1)') == "We cannot convert the value 1 to type Text."
    assert message('((x as number) as text => error "body")(1)') == "body"


def test_conforming_values_pass():
    assert evaluate("((x as number) => x + 1)(1)") == 2
    assert evaluate("((x as nullable number) => x)(null)") is None
    assert evaluate("((x as any) => x)(null)") is None
    assert evaluate("((x) as nullable text => null)(1)") is None
    assert evaluate('"a" as text') == "a"
    assert evaluate("null as nullable text") is None


# the #393 review: what the cast mismatch writes (ValueException.CastTypeMismatch, the values' ToSource)
@pytest.mark.parametrize("m, text", [
    ("#datetime(2020, 1, 1, 0, 0, 1.5) as number", "We cannot convert the value #datetime(2020, 1, 1, 0, 0, 1.5) to type Number."),
    ("#time(1, 2, 3.25) as number", "We cannot convert the value #time(1, 2, 3.25) to type Number."),
    ("#datetimezone(2020, 1, 1, 0, 0, 1.5, 10, 30) as number",
     "We cannot convert the value #datetimezone(2020, 1, 1, 0, 0, 1.5, 10, 30) to type Number."),
    ("#datetime(2020, 1, 1, 0, 0, 3) as number", "We cannot convert the value #datetime(2020, 1, 1, 0, 0, 3) to type Number."),
    # Length and Substring(0, 20) count UTF-16 units: 10 emoji are 20 units
    ('"\U0001F600\U0001F600\U0001F600\U0001F600\U0001F600\U0001F600\U0001F600\U0001F600\U0001F600\U0001F600x" as number',
     'We cannot convert the value "' + "\U0001F600" * 10 + '..." to type Number.'),
    ('"\U0001F600\U0001F600\U0001F600\U0001F600\U0001F600\U0001F600\U0001F600\U0001F600\U0001F600\U0001F600" as number',
     'We cannot convert the value "' + "\U0001F600" * 10 + '" to type Number.'),
    # Value.As is the operator's function (AsFunctionValue): its type parameter is a type
    ('Value.As("a", type number)', 'We cannot convert the value "a" to type Number.'),
    ("Value.As(1, 2)", "We cannot convert the value 2 to type Type."),
])
def test_the_cast_mismatch_writes_desktops_source(m, text):
    assert message(m) == text


def test_value_as_returns_the_value_itself():
    assert evaluate('Value.As("a", type text)') == "a"
    assert evaluate("Value.As(null, type nullable number)") is None
    assert evaluate("Value.Metadata(Value.As(1 meta [m = 2], type number))[m]") == 2
