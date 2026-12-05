"""An unknown name in the evaluated query fails it before it runs (pivot-studio #369; Linker.cs 500-522,
SimpleDocumentEvaluator.cs 509-520), measured on Desktop 2.157 (u369_* fixtures): after the compiler's duplicates,
the first free name in order of first use that is neither Desktop's library, the evaluator's, nor a model query."""
import pytest

from pbix_mcp.m import MError, compile_document, evaluate
from pbix_mcp.m._desktop_names import DESKTOP_NAMES
from pbix_mcp.m.library import LIBRARY_NAMES

NONE = (lambda name: False)


def msg(name: str) -> str:
    return f"The name '{name}' wasn't recognized.  Make sure it's spelled correctly."


def fails(text: str, known=NONE) -> str:
    with pytest.raises(MError) as e:
        compile_document(text, known=known)
    assert e.value.reason == "Expression.Error"
    return e.value.message


def test_desktops_measured_answers():
    assert fails('let a = Foo, b = 1 in #table({"v"}, {{b}})') == msg("Foo")        # never read, still raised
    assert fails('let a = Zed, b = Foo in #table({"v"}, {{1}})') == msg("Zed")       # first use first
    assert fails('let a = Foo, b = 1, b = 2 in #table({"v"}, {{1}})') == "The name 'b' is defined more than once."
    compile_document('let f = [a] in #table({"v"}, {{1}})', known=NONE)               # an implicit _ is no import


def test_known_names_pass():
    compile_document("let a = Text.Upper(Query1), b = Xml.Tables in #shared", known={"Query1"}.__contains__)
    assert "Xml.Tables" in DESKTOP_NAMES and "Xml.Tables" not in LIBRARY_NAMES      # Desktop's, not ours: no error
    assert fails("Query2 + Query1", known={"Query1"}.__contains__) == msg("Query2")


def test_locals_parameters_and_each_bind():
    compile_document("let f = (x, optional y) => x + y, g = each _ + 1, r = [a = 1, b = a] in f(1, 2) + g(1)",
                     known=NONE)
    assert fails("let f = (x) => x + y in f(1)") == msg("y")


def test_without_known_nothing_is_checked_and_a_read_name_fails_where_read():
    compile_document("let a = Foo in 1")
    assert evaluate("let a = Foo in 1") == 1
    with pytest.raises(MError) as e:
        evaluate("let a = Foo in 1", known=NONE)
    assert e.value.message == msg("Foo")


def test_the_list_is_desktops_library_only():
    assert len(DESKTOP_NAMES) == 1133
    assert {"Item", "P_u369_shared_names_d"}.isdisjoint(DESKTOP_NAMES)
    assert all(n.startswith("#") for n in LIBRARY_NAMES - DESKTOP_NAMES)
