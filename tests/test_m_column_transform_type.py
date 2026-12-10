"""List.Transform over a table column's list: the transformed list's item type (pivot-studio #389, TY10,
audit-m-normalize.md NZ1-NZ37).

ColumnReferenceListValue.Transform is ``table.TransformColumns({}, f)``: an added column ``each f(_[a])`` typed by
f's ReturnType, renamed over the old one. AddColumnsQuery normalises that generator (NormalizationVisitor: up to four
rounds of constant folding, inlining and collapsing, with the row type) and, when it is a bare ``_[a]``, selects the
inner column instead, keeping its own type object (AddColumnsQuery.SelectColumns 759). Typed functions reach the
normaliser as TypeRemovalVisitor wrote them, ``Value.As`` calls that fold away when the column's type is compatible.
Measured on Desktop: ty389_transform (2026-12-07); the nz* cases (audit probes 1-20).
"""
import pytest

from pbix_mcp.m import Refusal, evaluate

T = ('let t = #table(type table [a = Int64.Type, n = nullable number], {{1, 2}, {2, null}}), c = Table.Column(t, "a"), '
     'cn = Table.Column(t, "n"), tl = #table(type table [l = logical], {{true}}), cl = Table.Column(tl, "l"), '
     'k = true, I = (l) => Type.ListItem(Value.Type(l)), T = (l) => Value.Type(l) = type list, LT = List.Transform, ')


def ev(body):
    return evaluate(T + body)


@pytest.mark.parametrize("expr, expected", [
    # measured, ty389_transform
    ("x = I(LT(c, each _)) in x = Int64.Type", True),
    ("x = I(LT(c, each _)) in x = type anynonnull", False),
    ("x = I(LT(c, each _)) in Type.IsNullable(x)", False),
    ("x = I(LT(c, (y) => y)) in x = Int64.Type", True),
    ("x = I(LT(c, (y) as number => y)) in x = type number", False),
    ("x = I(LT(c, (y) as number => y)) in x = Int64.Type", True),
    ("x = T(LT(c, each _ * 2)) in x", True),
    ("x = T(LT(c, (y as number) => y)) in x", False),
    ("x = I(LT(cn, each _)) in Type.IsNullable(x)", True),
    ("x = I(List.Select(LT(c, each _), each _ > 0)) in x = Int64.Type", True),
    ("x = LT(c, each _) in Value.Type(x) = Value.Type(c)", False),
    ("x = T(LT(c, each 1)) in x", True),
    # audit-m-normalize.md's rules (code-read; the nz* NUC cases)
    ("x = I(LT(cn, (y as number) => y)) in x = type any", True),                  # NZ22: nullable vs number
    ("x = I(LT(cn, (y as nullable number) => y)) in x = I(cn)", True),            # NZ22, NZ23
    ("x = I(LT(cn, (y) as number => y)) in x = type number", True),               # NZ7
    ("x = T(LT(c, (y as text) => y)) in x", True),                                 # NZ22
    ("x = I(LT(c, each Value.As(_, Int64.Type))) in x = Int64.Type", True),       # NZ23
    ("x = I(LT(c, each null ?? _)) in x = Int64.Type", True),                     # NZ24
    ("x = T(LT(c, each _ ?? 0)) in x", True),
    ("x = I(LT(c, each if 1 = 1 then _ else 0)) in x = Int64.Type", True),        # NZ27, NZ29
    ("x = I(LT(c, (y) => if k then y else 0)) in x = Int64.Type", True),          # NZ13
    ("x = I(LT(c, each +_)) in x = Int64.Type", True),                            # NZ26
    ("x = T(LT(c, each _ + 0)) in x", True),                                       # NZ29: no identity fold
    ("x = I(LT(cl, each _ and true)) in x = type logical", True),                 # NZ25
    ("x = I(LT(cl, each true and _)) in x = type logical", True),                 # NZ25, the constant first
    ("x = I(LT(c, (y, optional z as number) => y)) in x = Int64.Type", True),     # NZ11: z's check is nullable
    ("x = T(LT(c, each ((y as text) => y)(_))) in x", True),                       # NZ11: a typed literal's check
    ("x = I(LT(c, each ((y as number) => y)(_))) in x = Int64.Type", True),
    ("x = I(LT(c, each (if _ then 1 else 0) = 1)) in x = Int64.Type", True),      # NZ28
    ("x = T(LT(c, each let y = _ in y)) in x", True),                             # NZ20, NZ34
    ("x = T(LT(c, each {_}{0})) in x", True),                                      # NZ34
    ("x = I(LT(c, (y) => ((z) => z)(y))) in x = Int64.Type", True),               # NZ19
    ("x = I(LT(c, (y, optional z) => y)) in x = Int64.Type", True),               # NZ17
    ("x = T(LT(c, (y, z) => y)) in x", True),                                      # NZ17: Min 2, not inlined
    ("x = I(LT(c, Value.ReplaceType((y) => y, type function (y as text) as text))) in x = Int64.Type", True),  # NZ14
])
def test_the_item_type(expr, expected):
    assert ev(expr) is expected


def test_the_four_rounds():
    # captured helpers are constants (NZ13): untyped chains 4, 8 and 12 deep reach the column (measured, nz22); typed
    # ones 3 deep do (nz20); Desktop reaches 4-6 deep and not 8 (nz21), a mechanism not found yet: the fork refuses
    g = ("g1 = (x as number) => x, g2 = (x as number) => g1(x), g3 = (x as number) => g2(x), "
         "g4 = (x as number) => g3(x), g8 = (x as number) => g4(g4(x)), ")
    u = "u1 = (x) => x, " + "".join(f"u{i} = (x) => u{i-1}(x), " for i in range(2, 13))
    for name in ("g1", "g2", "g3"):
        assert ev(g + f"x = I(LT(c, {name})) in x = Int64.Type") is True
    for name in ("u4", "u8", "u12"):
        assert ev(u + f"x = I(LT(c, {name})) in x = Int64.Type") is True
    with pytest.raises(Refusal):
        ev(g + "x = I(LT(c, g4)) in x")


def test_a_kept_nested_function_is_answered_not_refused():
    # collapse makes a new constant each round, so the rounds never reach an equal node: the answer is f's ReturnType
    # (NZ7, NZ33), not a refusal (db64e8a's review)
    assert ev("x = T(LT(c, (y) => List.Count(List.Select({1, 2}, each _ > y)))) in x") is True


def test_the_items_are_unchanged():
    assert ev("x = LT(c, each _ * 2) in x") == [2, 4]
    assert ev("x = LT(c, each _) in x") == [1, 2]


def test_a_library_function_without_a_declared_return_is_refused(monkeypatch):
    from pbix_mcp.m import covid_lists              # neither measured (#368) nor declared (#389)
    monkeypatch.delitem(covid_lists.DECLARED_RETURNS, "Table.Buffer")
    with pytest.raises(Refusal):
        ev("x = LT(c, Table.Buffer) in Value.Type(x)")
    assert ev("x = I(LT(c, Text.Upper)) in x = type text") is False      # its declared type, a new object (NZ15)


def test_a_number_is_not_true():
    # NZ25 folds only the logical constants: `_ and 1` is an error, not `_` (the batch's outside review)
    assert ev("x = T(LT(cl, each _ and 1)) in x") is True
    assert ev("x = T(LT(cl, each 0 or _)) in x") is True


def test_complex_types_compatible_as_desktop():
    # ListTypeValue 159-166 and its siblings: any-kind, the kind's base type, or the type itself
    from pbix_mcp.m.normalize import compatible
    rec, rec_y, lst, lst_n = (evaluate(m) for m in ("type record", "type [y = text]", "type list", "type {number}"))
    assert compatible(rec, rec) and compatible(rec_y, rec) and compatible(rec_y, rec_y)
    assert not compatible(rec, rec_y)
    assert compatible(lst_n, lst) and not compatible(lst, lst_n) and not compatible(lst, rec)
    assert compatible(rec_y, evaluate("type any")) and not compatible(evaluate("type nullable record"), rec)


def test_a_rewrite_run_while_folding_has_no_row_type():
    # a join's filter evaluated inside the normaliser normalises without the row type, as it does outside it: the
    # error row is dropped below the join, so the count folds to 1 and the branch to the column
    m = ('t1 = #table({"k","f"},{{"A",1},{error "x",0}}), t2 = #table({"r","A"},{{"A",1}}), '
         'j = Table.NestedJoin(t1, {"k"}, t2, {"r"}, "n", JoinKind.Inner), ')
    assert ev(m + "x = I(LT(c, each if Table.RowCount(Table.SelectRows(j, (r as record) => r[f] = 1)) = 1 "
                  "then _ else 0)) in x = Int64.Type") is True


def test_a_library_function_keeps_its_declared_return_object():
    # nz19 (measured): the item type is Type.FunctionReturn's object, not `type list`'s item
    assert ev("x = I(LT(c, Number.From)) in x = Type.FunctionReturn(Value.Type(Number.From))") is True
    assert ev("x = T(LT(c, Number.From)) in x") is False
    assert evaluate("Type.FunctionReturn(type function (x as text) as number) = type number") is True
    assert evaluate("Type.FunctionReturn(Value.Type((x) => x)) = type any") is True
