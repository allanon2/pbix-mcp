"""Record.Field, Record.FieldCount, Record.FieldOrDefault and Type.NonNullable (pivot-studio #368's probes), as
Desktop's Library.cs defines them (FieldOrDefaultFunctionValue: a null record or a missing field gives the default,
null when omitted; NonNullableFunctionValue: type.NonNullable)."""
from pbix_mcp.m import MError, evaluate

import pytest


def test_record_field_or_default():
    assert evaluate('Record.FieldOrDefault([a = 1], "a")') == 1
    assert evaluate('Record.FieldOrDefault([a = 1], "b")') is None
    assert evaluate('Record.FieldOrDefault([a = 1], "b", 7)') == 7
    assert evaluate('Record.FieldOrDefault(null, "a", 7)') == 7
    assert evaluate('Record.FieldOrDefault([a = error "x"], "b", 7)') == 7          # the record's fields stay lazy
    with pytest.raises(MError):
        evaluate('Record.FieldOrDefault([a = 1], 1)')                               # field as text


def test_record_field_and_count():
    assert evaluate('Record.Field([a = 1, b = 2], "b")') == 2
    assert evaluate('Record.FieldCount([a = 1, b = error "x"])') == 2
    with pytest.raises(MError):
        evaluate('Record.Field([a = 1], "b")')


def test_type_non_nullable():
    assert evaluate("Type.NonNullable(type nullable text) = type text") is True
    assert evaluate("Type.IsNullable(Type.NonNullable(type any))") is False
    assert evaluate("Type.NonNullable(type null) = type null") is True                # HL17: null stays null
    with pytest.raises(MError):
        evaluate("Type.NonNullable(1)")
