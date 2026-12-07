"""List.Transform over a table column's list: the transformed list's item type (pivot-studio #389, TY10).

ColumnReferenceListValue.Transform is ``table.TransformColumns({}, transform)``: an added column typed by the
function's ReturnType, then Reorder, Remove and Rename (TableValue.ReplaceColumns). AddColumnsQuery.SelectColumns
(line 759) turns an added column whose expression, inlined, is an access of one inner column nothing else selects
back into a selection of that column: so ``each _`` (and any untyped one-parameter function whose body is its
parameter) keeps the column's own type object, measured on Desktop (ty_probe_03: neither ``type list`` nor
``{any}``). Any other body keeps the added column: its type is the function's ReturnType, ``any`` for an untyped
closure (Compiler.cs), the written ``R`` for ``as R`` (TypeRemovalVisitor).
"""
import pytest

from pbix_mcp.m import Refusal, evaluate

T = 'let t = #table(type table [a = Int64.Type, n = nullable number], {{1, 2}, {2, null}}), c = Table.Column(t, "a"), '


def ev(body):
    return evaluate(T + body)


def test_each_underscore_keeps_the_column_type_object():
    assert ev("x = List.Transform(c, each _) in Value.Type(x) = type list") is False
    assert ev("x = List.Transform(c, each _) in Type.ListItem(Value.Type(x)) = type any") is False
    assert ev("x = List.Transform(c, each _) in Type.ListItem(Value.Type(x)) = Int64.Type") is True
    assert ev("x = List.Transform(c, (y) => y) in Type.ListItem(Value.Type(x)) = Int64.Type") is True
    assert ev('x = List.Transform(Table.Column(t, "n"), each _) in '
              'Type.IsNullable(Type.ListItem(Value.Type(x)))') is True
    # a new list type per list built (ListTypeValue.New)
    assert ev("x = List.Transform(c, each _) in Value.Type(x) = Value.Type(c)") is False
    # the transformed list is a column list again: List.Select keeps its type
    assert ev("x = List.Select(List.Transform(c, each _), each _ > 1) in "
              "Type.ListItem(Value.Type(x)) = Int64.Type") is True


def test_another_body_is_typed_by_the_return_type():
    assert ev("x = List.Transform(c, each _ * 2) in Value.Type(x) = type list") is True
    assert ev("x = List.Transform(c, each _ * 2) in Type.ListItem(Value.Type(x)) = type any") is True
    assert ev("x = List.Transform(c, (y) as number => y) in Type.ListItem(Value.Type(x)) = type number") is True
    assert ev("x = List.Transform(c, (y) as number => y) in Type.ListItem(Value.Type(x)) = Int64.Type") is False
    # a typed parameter makes the body a Value.As call, not a column access
    assert ev("x = List.Transform(c, (y as number) => y) in Value.Type(x) = type list") is True
    assert ev("x = List.Transform(c, each 1) in Value.Type(x) = type list") is True


def test_the_items_are_unchanged():
    assert ev("x = List.Transform(c, each _ * 2) in x") == [2, 4]
    assert ev("x = List.Transform(c, each _) in x") == [1, 2]


@pytest.mark.parametrize("fn", ["Number.From", "Value.ReplaceType(each _, type function (x as any) as any)",
                                "(y, optional z) => y"])
def test_what_the_fork_cannot_type_is_refused(fn):
    with pytest.raises(Refusal):
        ev(f"x = List.Transform(c, {fn}) in Value.Type(x)")
    assert ev(f"x = List.Transform(c, {fn}) in List.Count(x)") == 2
