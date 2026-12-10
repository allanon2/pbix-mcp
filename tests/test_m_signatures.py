"""Library functions' types as Power BI Desktop's Value.Type reads them (pivot-studio #368). The expected text is
_signature_data's, generated from Desktop 2.157's measured fixtures (y368_signatures, z368_enum_params); the M that
describes a type is the probe's own (pivot-studio tools/oracle/m_probes.py ``_SIG``), so this checks the types
signatures.py builds, read back through the engine, against what Desktop answered."""
import pytest

from pbix_mcp.m import evaluate
from pbix_mcp.m._desktop_names import DESKTOP_ORDER
from pbix_mcp.m._signature_data import SIGNATURES, UNMEASURED
from pbix_mcp.m.library import LIBRARY
from pbix_mcp.m.metadata import ENUM_TYPES
from pbix_mcp.m.signatures import library_function_type
from pbix_mcp.m.values import Function, MType

_PRIM = ("any", "anynonnull", "null", "none", "number", "text", "logical", "date", "time", "datetime",
         "datetimezone", "duration", "binary", "list", "record", "table", "function", "type")
_NAMED = [n for n in DESKTOP_ORDER if n.endswith(".Type") and isinstance(LIBRARY.get(n), MType)]
_D = ('d = (t) => let nn = Type.IsNullable(t), b = Type.NonNullable(t), '
      'named = {' + ", ".join(f'{{"{p}", type {p}}}' for p in _PRIM) + "} & {" +
      ", ".join(f'{{"{n}", {n}}}' for n in _NAMED) + '}, kinds = List.Range(named, 4, 14), '
      'hit = List.First(List.Select(named, each b = _{1}), null), '
      'k = if hit <> null then hit{0} else "~" & List.First(List.Select(kinds, each Type.Is(b, _{1})), {"?"}){0} '
      'in k & (if nn then "?" else "")')
OURS = sorted(n for n in SIGNATURES if isinstance(LIBRARY.get(n), Function) or callable(LIBRARY.get(n)))


def _desktop_text(name: str) -> str:
    """y368's text: an enum type reads as number there (``=`` compares it as number's)."""
    ret, req, params = SIGNATURES[name]
    plain = lambda label: ("number" + ("?" if label.endswith("?") else "")) \
        if label.rstrip("?") in ENUM_TYPES else label   # noqa: E731
    return f"{plain(ret)}|{req}|" + ",".join(f"{p}={plain(t)}" for p, t in params)


def test_every_fork_function_with_a_measured_signature_is_checked():
    assert len(OURS) >= 170
    assert {n for n in LIBRARY if isinstance(LIBRARY[n], Function) and n in UNMEASURED} >= {"Table.Buffer"}


@pytest.mark.parametrize("name", OURS)
def test_signature_as_desktop(name):
    m = (f"let {_D}, ft = Value.Type({name}), ps = Type.FunctionParameters(ft) in "
         'd(Type.FunctionReturn(ft)) & "|" & Text.From(Type.FunctionRequiredParameters(ft)) & "|" & '
         'Text.Combine(List.Transform(Record.FieldNames(ps), (p) => p & "=" & d(Record.Field(ps, p))), ",")')
    assert evaluate(m) == _desktop_text(name)


@pytest.mark.parametrize("name", [n for n in OURS if any(t.rstrip("?") in ENUM_TYPES for t in
                                                         [SIGNATURES[n][0], *(t for _, t in SIGNATURES[n][2])])])
def test_enum_types_carry_their_name(name):
    # z368: the enum type's Documentation.Name on the parameter's (nullable) type; its NonNullable form has none
    ret, _, params = SIGNATURES[name]
    for p, label in [("", ret), *params]:
        if label.rstrip("?") not in ENUM_TYPES:
            continue
        t = f"Type.FunctionReturn(Value.Type({name}))" if p == "" else \
            f'Record.Field(Type.FunctionParameters(Value.Type({name})), "{p}")'
        assert evaluate(f"Value.Metadata({t})[Documentation.Name]") == label.rstrip("?")
        assert evaluate(f'Record.HasFields(Value.Metadata(Type.NonNullable({t})), "Documentation.Name")') is False


def test_unmeasured_shapes_keep_an_unknown_signature():
    assert library_function_type("Table.Buffer") is None


def test_other_named_types_carry_no_name():
    # z368 lists every number-kind parameter or return with a Documentation.Name: only the enum ones. A facet such as
    # Int32.Type (Date.Day's return) is the declared type, not the documented export, so it carries none
    seen = 0
    for name in OURS:
        ret, _, params = SIGNATURES[name]
        for p, label in [("", ret), *params]:
            base = label.rstrip("?")
            if not base.endswith(".Type") or base in ENUM_TYPES:
                continue
            t = f"Type.FunctionReturn(Value.Type({name}))" if p == "" else \
                f'Record.Field(Type.FunctionParameters(Value.Type({name})), "{p}")'
            assert evaluate(f'Record.HasFields(Value.Metadata({t}), "Documentation.Name")') is False, (name, p)
            seen += 1
    assert seen >= 10
