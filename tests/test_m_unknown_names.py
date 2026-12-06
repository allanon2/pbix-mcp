"""An unknown name in the evaluated query fails it before it runs (pivot-studio #369; Linker.cs 500-522,
SimpleDocumentEvaluator.cs 509-520), measured on Desktop 2.157 (u369_* fixtures): after the compiler's duplicates,
the first free name in order of first use that is neither Desktop's library, the evaluator's, nor a model query."""
import pytest

from pbix_mcp.m import MError, Refusal, compile_document, evaluate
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


def test_a_binding_doesnt_see_its_own_name_unless_inclusive():
    # M's exclusive scope (the review of d309213): the initializer's own name reads outward, so it is an import
    assert fails("let Foo = Foo in 1") == msg("Foo")
    assert fails("let r = [a = a] in 1") == msg("a")
    compile_document("let Foo = @Foo in 1", known=NONE)
    compile_document("let f = (n) => if n = 0 then 1 else @f(n - 1), g = f in g(3)", known=NONE)
    compile_document("let a = 1, b = let a = a in a in b", known=NONE)                # the outer a
    assert fails("let b = let a = a in a in b") == msg("a")
    compile_document("let Query1 = Query1 in 1", known={"Query1"}.__contains__)       # the section's member


def test_a_written_underscore_and_hash_names():
    assert fails("let a = _ in 1") == msg("_")                                       # only the implicit _ is exempt
    compile_document("each _ + [a]", known=NONE)
    compile_document("let a = #shared, b = #sections, c = #table({}, {}), d = #date(2024, 1, 1) in 1", known=NONE)
    assert fails('let a = #"#Foo" in 1') == msg("#Foo")


def test_section_access_comes_first_with_its_own_message():
    q = {"Query1"}.__contains__
    compile_document("Section1!Query1", known=q)
    assert fails("let a = Foo, b = Section1!Bar in 1", known=q) == \
        "The name 'Bar' in section 'Section1' wasn't recognized.  Make sure it's spelled correctly."
    assert fails("Zz!Bar", known=q) == "The section 'Zz' wasn't recognized.  Make sure it's spelled correctly."


def test_a_name_another_query_imports_too_is_refused_not_placed():
    # Desktop locates an import at its first use in the whole section; the section's order isn't held here
    other = {(None, "Foo")}.__contains__
    with pytest.raises(Refusal) as e:
        compile_document("let a = Foo in 1", known=NONE, elsewhere=other)
    assert "not supported yet" in e.value.message and "'Foo'" in e.value.message
    # an earlier name only this query uses is certainly located here: raised
    assert compile_error("let a = Zed, b = Foo in 1", other) == msg("Zed")
    with pytest.raises(Refusal) as e:
        compile_document("let a = Foo, b = Zed in 1", known=NONE, elsewhere=other)
    assert "not supported yet" in e.value.message


def compile_error(text, elsewhere):
    with pytest.raises(MError) as e:
        compile_document(text, known=NONE, elsewhere=elsewhere)
    return e.value.message
