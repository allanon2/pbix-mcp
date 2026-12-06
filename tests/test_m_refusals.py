"""A refusal is never an M error (pivot-studio #399).

What the evaluator hasn't ported is refused by name, never guessed. An M error would be absorbed by ``try``,
Table.ReplaceErrorValues, the row-error steps or an ``errors_as_null`` load, and turned into a made-up value, so a
refusal is its own exception: a refresh refuses the table and keeps its data, a preview says the step is refused.
"""
import ast
import json
import re
from pathlib import Path

import pytest

import pbix_mcp.m
from pbix_mcp.m import MError, Refusal, Table, evaluate
from pbix_mcp.m.evaluate import force_table
from pbix_mcp.m.load import load_rows
from pbix_mcp.refresh import preview_step, refresh_tables

from tests.test_m_preview import model  # noqa: F401  (the fixture)

REFUSED = 'Number.ToText(1, "R2")'                  # #388: a whole number's kind isn't held
MESSAGE = "Number.ToText with the format 'R2' isn't supported yet"
# a cell computed per row (the fork's list literals are eager: a refusal in one escapes before any step runs)
TABLE = f'Table.AddColumn(#table({{"a"}}, {{{{1}}, {{2}}}}), "b", each if [a] = 1 then {REFUSED.replace("1,", "[a],")} else "x")'


def rows(expr: str) -> list:
    v = evaluate(expr)
    assert isinstance(v, Table)
    return [list(r) for r in force_table(v, errors_as_null=False)]


def test_the_refusal_itself():
    with pytest.raises(Refusal, match=MESSAGE) as e:
        evaluate(REFUSED)
    assert not isinstance(e.value, MError) and e.value.reason == "Expression.Error"


@pytest.mark.parametrize("expr", [
    f"try {REFUSED}",
    f"try {REFUSED} otherwise 0",
    f'try {REFUSED} catch (e) => e[Message]',
    f"(try {REFUSED})[HasError]",
    f'let x = {REFUSED} in try x otherwise "made up"',
    f"Value.Type(try {REFUSED} otherwise null)",
])
def test_no_try_absorbs_it(expr):
    with pytest.raises(Refusal, match=MESSAGE):
        evaluate(expr)


@pytest.mark.parametrize("expr", [
    f"Table.RemoveRowsWithErrors({TABLE})",
    f"Table.SelectRowsWithErrors({TABLE})",
    f'Table.RemoveRowsWithErrors({TABLE}, {{"b"}})',
])
def test_no_error_step_absorbs_it(expr):
    with pytest.raises(Refusal, match=MESSAGE):
        rows(expr)


def test_an_errors_as_null_load_doesnt_absorb_it():
    for errors_as_null in (True, False):
        with pytest.raises(Refusal, match=MESSAGE):
            load_rows(evaluate(TABLE), [("a", "int64"), ("b", "string")], errors_as_null=errors_as_null)
    # the control: an M error in the same place loads as null
    m_error = TABLE.replace(REFUSED.replace("1,", "[a],"), 'Number.FromText("x")')
    assert load_rows(evaluate(m_error), [("a", "int64"), ("b", "string")], errors_as_null=True) == [[1, None], [2, "x"]]


def test_a_real_m_error_still_is_one():
    # the control: Desktop's own errors stay M errors, absorbed as Desktop absorbs them
    assert evaluate('try Number.FromText("x") otherwise 0') == 0
    assert rows(f'Table.RemoveRowsWithErrors({TABLE.replace(REFUSED.replace("1,", "[a],"), 'Number.FromText("x")')})') \
        == [[2, "x"]]


def test_a_preview_says_the_step_is_refused(model):  # noqa: F811
    p = preview_step(model, f'let a = 1, b = try {REFUSED} otherwise "made up" in b', None)
    assert p.kind == "refused" and MESSAGE in p.message
    p = preview_step(model, f'let a = 1, b = try {REFUSED} otherwise "made up" in b', "a")
    assert (p.kind, p.value) == ("value", 1)


def test_a_refresh_refuses_the_table_and_keeps_its_data(model):  # noqa: F811
    from pbix_mcp import server
    m = (f'Table.SelectColumns(Table.RemoveRowsWithErrors(Table.AddColumn(#table({{"n"}}, {{{{1}}, {{2}}}}), "x", '
         f'each if [n] = 2 then {REFUSED} else "")), {{"n"}})')
    assert json.loads(server.pbix_set_partition_m(model, "Other", m))["success"]
    result = refresh_tables(model, ["Other"])
    assert "Other" not in result.tables and isinstance(result.unsupported["Other"], Refusal)
    assert MESSAGE in result.unsupported["Other"].message                  # kept its data, as SourceUnsupported


# --- the sweep: every refusal the evaluator raises is a Refusal -------------------------------------------------------

_WORDING = re.compile(r"supported yet|known yet|isn't held|aren't held|not held here|isn't ported|; not supported\.|"
                      r"which isn't supported\.|for internal use", re.I)
# raised for a layer that isn't M evaluation (the editor's shorthand), or caught and re-raised as a Refusal
_INTERNAL = {"ShorthandUnsupported", "_Unsupported", "Unsupported"}


def _strings(node) -> str:
    return " ".join(n.value for n in ast.walk(node) if isinstance(n, ast.Constant) and isinstance(n.value, str))


def _sites():
    root = Path(pbix_mcp.m.__file__).parent
    for p in sorted(root.glob("*.py")):
        tree = ast.parse(p.read_text())
        consts = {t.id: _strings(n.value) for n in tree.body if isinstance(n, ast.Assign)
                  for t in n.targets if isinstance(t, ast.Name)}
        for n in ast.walk(tree):
            if isinstance(n, (ast.Raise, ast.Return)) and isinstance(getattr(n, "exc", None) or getattr(n, "value", None),
                                                                     ast.Call):
                call = n.exc if isinstance(n, ast.Raise) else n.value
                text = _strings(call) + " " + " ".join(consts.get(a.id, "") for a in call.args if isinstance(a, ast.Name))
                if _WORDING.search(text):
                    f = call.func
                    yield f"{p.name}:{n.lineno}", f.id if isinstance(f, ast.Name) else ast.unparse(f)


def test_every_refusal_is_raised_as_one():
    sites = list(_sites())
    assert len(sites) >= 70                                                 # the sweep sees them (#399: 73)
    wrong = [f"{where} {name}" for where, name in sites if name not in {"Refusal", "refused"} | _INTERNAL]
    assert not wrong, "a refusal raised as an M error (use Refusal or refused(...)):\n" + "\n".join(wrong)


# --- the outside review of pin .21 ------------------------------------------------------------------------------------

@pytest.mark.parametrize("expr, want", [
    # an argument's declared type is checked by the invocation, before the body's refusal (Desktop's signatures)
    ('try Excel.Workbook("x") otherwise 0', 0),                                   # workbook as binary
    ('try Csv.Document(Text.ToBinary("a,b"), null, ",", null, "utf-8") otherwise 0', 0),   # encoding as number
    # a rename of a missing column fails either way, so the order question doesn't arise
    ('try Table.RenameColumns(#table({"a"}, {{1}}), {{"missing", "x"}, {"missing", "y"}}) otherwise 0', 0),
    # PromoteHeaders reads its Culture as GetCulture does: an unknown name is C5's error, a number a cast error
    ('try Table.PromoteHeaders(#table({"a"}, {{"x"}}), [Culture = "xx-INVALID"]) otherwise 0', 0),
    ('try Table.PromoteHeaders(#table({"a"}, {{1}}), [PromoteAllScalars = true, Culture = 123]) otherwise 0', 0),
])
def test_an_argument_error_comes_before_the_refusal(expr, want):
    assert evaluate(expr) == want


def test_a_null_culture_is_the_default():
    assert evaluate('Table.ColumnNames(Table.PromoteHeaders(#table({"a"}, {{"x"}}), [Culture = null]))') == ["x"]


def test_a_decimal_encoding_is_its_code_page():
    assert evaluate('Table.ColumnNames(Csv.Document(Text.ToBinary("a,b"), null, ",", null, Decimal.From(65001)))') == ["Column1", "Column2"]


def test_still_refused():
    for expr in (
            'try Table.RenameColumns(#table({"a"}, {{1}}), {{"a", "b"}, {"b", "c"}}) otherwise 0',  # a chain
            'try Table.RenameColumns(#table({"a", "b"}, {{1, 2}}), {{"a", "t"}, {"b", "a"}, {"t", "b"}}) otherwise 0',
            'try Table.RenameColumns(#table({"a"}, {{1}}), {{"a", "x"}, {"a", "y"}}) otherwise 0',
                 'try Csv.Document(Text.ToBinary("a,b"), null, ",", null, -1) otherwise 0'):
        with pytest.raises(Refusal):
            evaluate(expr)


def test_a_refusing_constant_step_is_shown_as_its_formula():
    from pbix_mcp.m.check import query_steps
    step = query_steps(f'let\n    x = {REFUSED}\nin\n    x').steps[0]
    assert step.formula == f"= {REFUSED}"


def test_a_preview_reads_a_lazy_lists_refusal(model):  # noqa: F811
    p = preview_step(model, "List.Sort({1..40}, (x, y) => -1)", None)
    assert p.kind == "refused" and "inconsistent" in p.message


def test_a_record_fields_refusal_too(model):  # noqa: F811
    p = preview_step(model, f"[a = 1, b = {REFUSED}]", None)
    assert p.kind == "refused" and MESSAGE in p.message
