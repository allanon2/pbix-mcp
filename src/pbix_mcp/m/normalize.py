"""Power Query's query normalizer, as Table.Group's accumulator rewrite uses it (pivot-studio #105, the covid batch;
the rule ids are the audit's MN1-MN20, section M.N).

A pure AST-to-AST pass over an M-defined function of one parameter. ``expression_of`` gives the function's expression
as Power Query hands it over: every name the function's body takes from outside (a step, a library function, a
literal) is a constant node holding its value (MN1, MN2). ``normalize`` then runs up to four rounds of constant
folding, inlining and nested-function collapsing (MN3), stopping early when a round changes nothing or the
expression has grown by more than 500 nodes. ``convertible`` is the shape test the rewriter runs after it (MR3).

#389 (audit-m-normalize.md NZ1-NZ37) adds what List.Transform's column type needs: typed functions as
TypeRemovalVisitor writes them (NZ11: Value.As checks inside an untyped function, ``as``/``is`` as Value.As/Value.Is),
the row type's typeflow (NZ21, ``normalize(..., row=)``), Value.As dropped when IsCompatibleWith holds (NZ22, NZ23),
``true and e``/``e or false`` kept as ``e`` (NZ25, MN9's identity cases) and ``+e`` as ``e`` (NZ26).

Known differences: the folding rules that rewrite a comparison against a constant keeping the other side (MN13), and
List.Product of a literal list (MN14), aren't ported: see the audit. Desktop reaches a fixpoint in fewer rounds than
this model for chains of typed helpers (measured nz20); List.Transform refuses when the rounds run out. An error the
normalizer meets reading a constant list's items (MN13's List.Contains, MN14's constant list) is not caught: it leaves
``normalize`` as an MError, as Desktop's escapes its normalizer.
"""
from __future__ import annotations

import contextvars
import itertools
from dataclasses import dataclass, fields, replace
from typing import Any, Callable, Optional

from . import ast
from .values import ANY, Function, MError, MType, Record

# NZ21: the normalised function's parameter type, as QueryExpressionBuilder passes it (QEB 44-58): (the parameter's
# name, {field: its type object}, "record" for a row or "table" for Table.Group's group), or None. Every rewrite passes
# one (#389); typed functions and `as`/`is` take TypeRemovalVisitor's shape (NZ11) whatever the row, as Desktop's
# compile time does.
_ROW: contextvars.ContextVar = contextvars.ContextVar("_ROW", default=None)


def _unrowed(f: Any, *args: Any) -> Any:
    """Run an evaluation the normaliser starts (a constant folded, a function invoked, an item forced) without the row
    type: it may reach another rewrite (a join's filter, Table.Group), which normalises without one."""
    token = _ROW.set(None)
    try:
        return f(*args)
    finally:
        _ROW.reset(token)

MAX_ROUNDS = 4             # MN3
COMPLEXITY_LIMIT = 500     # MN3, MN17

# Library functions Power Query treats as volatile (opaque): never folded, never inlined (MN7). None of them is in
# the fork's library today; their names are listed so one added later stays unfolded.
OPAQUE = frozenset({"Number.Random", "Number.RandomBetween", "DateTime.LocalNow", "DateTime.FixedLocalNow",
                    "DateTimeZone.LocalNow", "DateTimeZone.FixedLocalNow", "DateTimeZone.UtcNow",
                    "DateTimeZone.FixedUtcNow"})

_PRIMITIVE = (type(None), bool, int, float, str, bytes)


@dataclass(eq=False)
class Const(ast.Node):
    """A constant expression: a value folded in or taken from the function's closure (MN1)."""
    value: Any

    def __eq__(self, other: Any) -> bool:
        if not isinstance(other, Const):
            return False
        a, b = self.value, other.value
        if a is b:
            return True
        return type(a) is type(b) and not isinstance(a, (list, Record, Function, ast.Node)) and a == b

    __hash__ = None  # type: ignore[assignment]


@dataclass(eq=False)
class Hole(ast.Node):
    """A placeholder the rewriter puts where an accumulator's result goes (MR6)."""
    index: int


_fresh = itertools.count()


# --- the generic walk -------------------------------------------------------------------------------------------------

_SKIP = {"parameters", "return_type", "type", "start", "end"}


def _map(node: ast.Node, f: Callable[[ast.Node], ast.Node]) -> ast.Node:
    """``node`` with ``f`` applied to each expression directly under it (types and parameters are left alone)."""
    changes = {}
    for fl in fields(node):
        if fl.name in _SKIP or (isinstance(node, ast.Binary) and fl.name == "right" and node.op in ("as", "is")):
            continue
        v = getattr(node, fl.name)
        if isinstance(v, ast.Node):
            nv = f(v)
            if nv is not v:
                changes[fl.name] = nv
        elif isinstance(v, list) and any(isinstance(x, ast.Node) for x in v):
            nv = [f(x) if isinstance(x, ast.Node) else x for x in v]
            if any(a is not b for a, b in zip(nv, v)):
                changes[fl.name] = nv
    return replace(node, **changes) if changes else node


def _binds(node: ast.Node) -> list[str]:
    """The names a node declares for what is under it."""
    if isinstance(node, ast.Function):
        return [p.name for p in node.parameters]
    if isinstance(node, ast.Let):
        return [b.name for b in node.bindings]
    if isinstance(node, ast.RecordExpr):
        return [f.name for f in node.fields]
    return []


def complexity(node: ast.Node) -> int:
    """The number of expression nodes (MN17)."""
    return 1 + sum(complexity(c) for c in _children(node))


def _children(node: ast.Node) -> list[ast.Node]:
    out: list[ast.Node] = []
    _map(node, lambda c: (out.append(c), c)[1])
    return out


# --- MN1, MN2: the function's expression ------------------------------------------------------------------------------

def expression_of(fn: Function) -> Optional[ast.Function]:
    """An M-defined function's expression with its closure's names and its literals as constants (MN1, MN2); None
    for a library function, which has no expression."""
    if fn.node is None or fn.closure is None:
        return None
    ev, scope = fn.closure
    if _typed(fn.node):              # NZ11, NZ14: re-typed; its expression is the inner function's
        return _untyped(fn.node, ev, scope, frozenset())[0]
    return _substitute(fn.node, ev, scope, frozenset())


def _library(name: str) -> Function:
    from .library import LIBRARY
    return LIBRARY[name]


def value_as(expr: ast.Node, t: MType) -> ast.Node:
    """``Value.As(expr, T)``, the invocation TypeRemovalVisitor writes for ``as`` and a typed check (NZ11)."""
    return ast.Invoke(Const(_library("Value.As")), [expr, Const(t)])


def _is_value_as(node: ast.Node) -> bool:
    return isinstance(node, ast.Invoke) and _is_const(node.function) and isinstance(node.function.value, Function) \
        and node.function.value.node is None and node.function.value.name == "Value.As" and len(node.arguments) == 2


def _typed(node: ast.Function) -> bool:
    return node.return_type is not None or any(p.type is not None for p in node.parameters)


def _untyped(node: ast.Function, ev: Any, scope: Any, bound: frozenset) -> tuple:
    """TypeRemovalVisitor.VisitFunction (NZ11): ``(p as T) as R => body`` is ``(p) => Value.As(((p) => body)(
    Value.As(p, T)), R)``, an optional parameter's check ``nullable T``; returns that untyped function and the
    declared function type ReplaceType gives it."""
    from .records_types import own_function_type
    types = [None if p.type is None else ev.type_value(p.type, scope) for p in node.parameters]
    returns = None if node.return_type is None else ev.type_value(node.return_type, scope)
    params = [replace(p, type=None) for p in node.parameters]
    inner = ast.Function(params, None, _substitute(node.body, ev, scope, bound | frozenset(p.name for p in params)),
                         each_=node.each_)
    args = [ast.Identifier(p.name) if t is None else value_as(ast.Identifier(p.name), t.with_nullable()
                                                                 if p.optional else t)
            for p, t in zip(node.parameters, types)]
    body: ast.Node = ast.Invoke(inner, args)
    if returns is not None:
        body = value_as(body, returns)
    return ast.Function(params, None, body), own_function_type(node.parameters, types, returns)


def _substitute(node: ast.Node, ev: Any, scope: Any, bound: frozenset) -> ast.Node:
    if isinstance(node, ast.Literal):
        return Const(ev.eval(node, scope))
    if isinstance(node, ast.Function) and _typed(node):   # NZ11: compile time, every function
        untyped, declared = _untyped(node, ev, scope, bound)
        return ast.Invoke(Const(_library("Value.ReplaceType")), [untyped, Const(declared)])
    if isinstance(node, ast.Binary) and node.op in ("as", "is"):   # NZ11
        name = "Value.As" if node.op == "as" else "Value.Is"
        return ast.Invoke(Const(_library(name)), [_substitute(node.left, ev, scope, bound),
                                                  Const(ev.type_value(node.right, scope))])
    if isinstance(node, ast.FieldAccess) and node.target is None:       # [x] in an each reads _ (MN2)
        node = replace(node, target=ast.Identifier("_"))
    if isinstance(node, ast.FieldProjection) and node.target is None:
        node = replace(node, target=ast.Identifier("_"))
    if isinstance(node, ast.Identifier) and not node.predefined and node.name not in bound:
        s = scope
        while s is not None and node.name not in s.names:
            s = s.parent
        if s is not None and s.fields:
            # a captured let or record member reaches the inliner as a constant of its value (NZ13; measured:
            # untyped helper chains 4, 8 and 12 deep reach the column in the four rounds, nz22, which a field read
            # costing a fold per level can't); one whose read raises stays the record's field read, the error
            # raised where it's read (MN1, measured mn_let_error)
            try:
                return Const(_unrowed(ev.lookup, node.name, scope))   # the member's own M, without the row type
            except Exception:                            # any failure (an M error, a refusal, a script not run):
                # Desktop reads the member lazily, so it stays the record's field read, failing only where it's read
                return ast.FieldAccess(Const(Record(dict(s.names))), node.name)
    if isinstance(node, ast.Identifier) and (node.predefined or node.name not in bound):
        try:
            return Const(ev.lookup(node.name, scope))                   # MN1: the closure's value
        except MError as e:                                             # MN1: an import element access left
            return ast.ErrorRaise(Const(Record.of({"Reason": e.reason, "Message": e.message, "Detail": e.detail})))
            # unfolded (MN10): it raises the member's own error where it's read, and like an element access it
            # neither converts (MR3) nor translates
    inner = bound | frozenset(_binds(node))
    return _map(node, lambda c: _substitute(c, ev, scope, inner))


# --- NZ21, NZ22: the typeflow the folds read -------------------------------------------------------------------------

def _row_field(node: ast.Node) -> Optional[MType]:
    """``_[a]`` on the row parameter: the row type's field type object (NZ21); None for anything else."""
    row = _ROW.get()
    if row is None or not isinstance(node, ast.FieldAccess) or node.optional:
        return None
    target = node.target
    if not isinstance(target, ast.Identifier) or target.predefined or target.name != row[0]:
        return None
    return row[1].get(node.name) if row[2] == "record" else None   # a table's [c] is a column list: any


def flow_type(node: ast.Node) -> MType:
    """TypeflowVisitor.GetType where the folds read it (NZ21): a constant's value type, the row's field type, a kept
    Value.As's type (SetType); ``any`` otherwise."""
    row = _ROW.get()
    if row is not None and isinstance(node, ast.Identifier) and not node.predefined and node.name == row[0]:
        return MType(row[2], fields=tuple(row[1].items()))   # the parameter: the row's record (the group's table) type
    if isinstance(node, Const):
        from .helpers import value_type
        try:
            return value_type(node.value)
        except MError:
            return ANY
    field = _row_field(node)
    if field is not None:
        return field
    if _is_value_as(node) and _is_const(node.arguments[1]) and isinstance(node.arguments[1].value, MType):
        return node.arguments[1].value
    return ANY


def compatible(src: MType, t: MType) -> bool:
    """TypeValue.IsCompatibleWith (NZ22): ``src`` the expression's type, ``t`` the target."""
    from .helpers import non_nullable
    kind = t.kind if t.kind != "anynonnull" else "any"
    if src.kind == "any":                            # nullable any: only a nullable any
        return kind == "any" and t.nullable
    if src.kind == "anynonnull":                     # non-nullable any: any T of kind any
        return kind == "any"
    if src.kind == "null":                           # TYV 52-66: only a nullable T (anynonnull isn't)
        return t.nullable
    if src.kind == "none":                           # TYV 80-83: any-kind or none targets
        return kind == "any" or t.kind == "none"
    if src.kind in ("list", "record", "table", "function"):
        # ListTypeValue 159-166 and its record, table and function siblings: an any-kind target, the kind's own base
        # type (`type record`, not `type [y = text]`), or the type itself
        from .helpers import type_equal
        ok = kind == "any" or type_equal(non_nullable(t), MType(src.kind)) or type_equal(t, src)
        return ok and (t.nullable or not src.nullable)
    if not src.nullable:                             # a primitive (a facet type, an enum delegate): T's nullability ignored
        return kind == "any" or non_nullable(t).kind == src.kind
    return (kind == "any" or t.kind == src.kind) and t.nullable


# --- MN4-MN15: constant folding ---------------------------------------------------------------------------------------

def _evaluate(ev: Any, node: ast.Node) -> Any:
    from .evaluate import _Scope
    return _unrowed(ev.eval, node, _Scope({}, None))


def _is_const(node: ast.Node) -> bool:
    return isinstance(node, Const)


def _opaque(value: Any) -> bool:
    return isinstance(value, Function) and value.name in OPAQUE


def fold(node: ast.Node, ev: Any) -> ast.Node:
    """One constant-folding pass, bottom up (MN4-MN15, NZ23-NZ26)."""
    row = _ROW.get()
    if row is not None and isinstance(node, ast.Function) and row[0] in _binds(node):
        token = _ROW.set(("", {}, row[2]))           # a nested parameter of the row's name hides its type (NZ21);
        # typed functions keep TypeRemovalVisitor's shape (NZ11, compile time)
        try:
            node = _map(node, lambda c: fold(c, ev))
        finally:
            _ROW.reset(token)
    else:
        node = _map(node, lambda c: fold(c, ev))
    if isinstance(node, ast.Binary):
        return _fold_binary(node, ev)
    if isinstance(node, ast.Unary) and _is_const(node.operand):               # MN6
        return _try_const(ev, node)
    if isinstance(node, ast.Unary) and node.op == "+" \
            and flow_type(node.operand).kind in ("null", "number", "duration"):   # NZ26: +e is e
        return node.operand
    if isinstance(node, ast.Invoke):
        return _fold_invoke(node, ev)
    if isinstance(node, ast.ItemAccess) and _is_const(node.target) and _is_const(node.index):    # MN10
        try:                                         # a required access; an error leaves the node as written, its
            return Const(_evaluate(ev, replace(node, optional=False)))      # `?` kept (CFV 324-338)
        except MError:
            return node
    if isinstance(node, ast.ListExpr) and all(_is_const(x) for x in node.items):                  # MN11
        return Const([x.value for x in node.items])
    if isinstance(node, ast.RecordExpr) and all(_is_const(f.value) for f in node.fields) \
            and len({f.name for f in node.fields}) == len(node.fields):                           # MN11
        return Const(Record.of({f.name: f.value.value for f in node.fields}))
    if isinstance(node, ast.FieldAccess) and _is_const(node.target) and isinstance(node.target.value, Record):  # MN12
        rec = node.target.value
        if node.name in rec.fields:
            try:
                return Const(rec[node.name])
            except Exception:                            # left unfolded (CFV 362-376): it fails only where it's
                return node                              # read, a refusal or a script not run included (deferred)
        return Const(None) if node.optional else node
    if isinstance(node, ast.If) and _is_const(node.condition) and isinstance(node.condition.value, bool):  # MN13
        return node.then if node.condition.value else node.otherwise
    if isinstance(node, ast.Let) and isinstance(node.body, ast.Identifier) and not node.body.predefined \
            and all(_is_const(b.value) for b in node.bindings) \
            and len({b.name for b in node.bindings}) == len(node.bindings):                      # MN11, MN12
        for b in node.bindings:                      # Desktop compiles `let .. in x`, x one of its variables, to
            if b.name == node.body.name:             # `[..][x]` (CMP 190-200): a record of constants folds, then
                return b.value                       # its field (#105e, e_B_N5_let)
    return node


def _try_const(ev: Any, node: ast.Node) -> ast.Node:
    try:
        return Const(_evaluate(ev, node))
    except MError:
        return node                                  # an error leaves the expression as written (MN5, MN6, MN10)


_ASSOCIATIVE = ("+", "*", "&")
_COMPARISONS = ("=", "<>", "<", ">", "<=", ">=")
_SWAPPED = {"<": ">", ">": "<", "<=": ">=", ">=": "<="}
_TEMPORAL = ("date", "datetime", "datetimezone")
_CONVERSION = {"date": "Date.From", "datetime": "DateTime.From", "datetimezone": "DateTimeZone.From"}


def _kind(value: Any) -> Optional[str]:
    from .values import kind_of
    try:
        return kind_of(value)
    except MError:
        return None


def _type_kind(node: ast.Node) -> Optional[str]:
    """The expression's type kind as Power Query's typeflow gives it, where the fork knows it: a constant's value, or
    a constant function's declared non-nullable return type (MN13). None for any other (unsettled: a nullable type's
    kind, operator and if typeflow)."""
    if isinstance(node, Const):
        return _kind(node.value)
    if isinstance(node, ast.Invoke) and _is_const(node.function) and isinstance(node.function.value, Function):
        fn = node.function.value
        declared = fn.returns
        if declared is None and fn.node is None:
            from .covid_lists import DECLARED_RETURNS
            declared = DECLARED_RETURNS.get(fn.name)
        if declared is not None and not getattr(declared, "nullable", False):
            return declared.kind
    return None


_ORDERED_FLOW = ("time", "date", "datetime", "datetimezone", "duration", "number", "text")


def _flow_kind(node: ast.Node) -> str:
    """The type kind Power Query's typeflow gives an expression, as far as MN9's IsLogicalOrNull reads it: a
    constant's kind; a constant function's declared return kind; comparisons, =, <>, is, and/or and if by the
    operator models (OperatorTypeflowModels.Binary, TypeAlgebra.Union for if); "any" for anything else (a field
    of the group, a parameter: typed as the group's table, never logical). "none" where the models give no type."""
    if isinstance(node, Const):
        return _kind(node.value) or "any"
    if _row_field(node) is not None or _is_value_as(node):                     # NZ21
        t = flow_type(node)
        return "any" if t.kind == "anynonnull" else t.kind
    if isinstance(node, ast.Invoke) and _is_const(node.function) and isinstance(node.function.value, Function):
        fn = node.function.value
        declared = fn.returns
        if declared is None and fn.node is None:
            from .covid_lists import DECLARED_RETURNS
            declared = DECLARED_RETURNS.get(fn.name)
        return declared.kind if declared is not None else "any"
    if isinstance(node, ast.If):
        a, b = _flow_kind(node.then), _flow_kind(node.otherwise)
        if a == b:
            return a
        return b if a == "null" else a if b == "null" else "any"
    if not isinstance(node, ast.Binary):
        return "any"
    op = node.op
    if op in ("=", "<>", "is"):
        return "logical"
    k1, k2 = _flow_kind(node.left), _flow_kind(node.right)
    if op in ("<", ">", "<=", ">="):
        if "null" in (k1, k2):
            return "null"
        if k2 in _ORDERED_FLOW and k1 in (k2, "any") or k2 == "any" and k1 in ("any",) + _ORDERED_FLOW:
            return "logical"
        return "none"
    if op in ("and", "or"):
        if k2 == "null" and k1 == "null":
            return "null"
        if k2 in ("logical", "any", "null") and k1 in ("logical", "any", "null"):
            return "logical"
        return "none"
    return "any"


def _logical_or_null(node: ast.Node) -> bool:
    """ConstantFoldingVisitor.IsLogicalOrNull: typeflow types the expression logical or null (MN9)."""
    return _flow_kind(node) in ("logical", "null")


def _convert(kind: str, value: Any) -> Any:
    """``kind``'s conversion function on a temporal constant, as the fold calls it: Date.From's; DateTime.From only on a
    date (midnight); any other pairing None (not read)."""
    if kind == "date":
        from .dates import DATES
        from .evaluate import _Evaluator
        return DATES["Date.From"](_Evaluator(None, "en-US")).invoke([value])   # a temporal input reads no culture
    if kind == "datetime" and _kind(value) == "date":
        from .ticks import MDateTime
        return MDateTime.of(value)
    return None


def _temporal(left: ast.Node, right: Any) -> Optional[tuple]:
    """(the converted expression, the converted constant) when ``left`` is one argument to the conversion function of
    the constant's kind and that argument's kind converts (MN13 temporal)."""
    rk = _kind(right)
    if rk not in _TEMPORAL or not isinstance(left, ast.Invoke) or len(left.arguments) != 1:
        return None
    fn = left.function.value if _is_const(left.function) and isinstance(left.function.value, Function) else None
    if fn is None or fn.node is not None or fn.name != _CONVERSION[rk]:
        return None
    arg = left.arguments[0]
    ak = _type_kind(arg)
    supported = {"date": ("date", "datetime", "datetimezone"), "datetime": ("date", "datetime", "datetimezone"),
                 "datetimezone": ("datetime", "datetimezone")}[rk]
    if ak not in supported:
        return None
    try:
        converted = _convert(ak, right)
    except MError:
        return None
    if converted is None:
        return None
    return arg, converted


def _fold_temporal(op: str, left: ast.Node, right: Any) -> Optional[ast.Node]:
    if op not in _COMPARISONS:
        return None
    hit = _temporal(left, right)
    if hit is None:
        return None
    arg, new = hit
    rk, nk = _kind(right), _kind(new)
    if rk == "date" and nk != "date":
        from .ticks import TICKS_PER_DAY, MDateTime, MDateTimeZone
        from .values import MError
        try:
            upper = Const(MDateTimeZone(new.ticks + TICKS_PER_DAY, new.offset_minutes) if nk == "datetimezone"
                          else MDateTime(new.ticks + TICKS_PER_DAY))
        except MError:
            return None
        lower = Const(new)
        if op == "=":
            return ast.Binary("and", ast.Binary(">=", arg, lower), ast.Binary("<", arg, upper))
        if op == "<>":
            return ast.Binary("or", ast.Binary("<", arg, lower), ast.Binary(">=", arg, upper))
        if op == ">":
            return ast.Binary(">=", arg, upper)
        if op == "<=":
            return ast.Binary("<", arg, upper)
        return ast.Binary(op, arg, lower)
    if nk == "date" and rk == "datetime" and right.time_of_day != 0:
        if op == "=":
            return Const(False)
        if op == "<>":
            return Const(True)
        op = {">=": ">", "<": "<="}.get(op, op)
    return ast.Binary(op, arg, Const(new))


def _fold_contains(node: ast.Invoke, items: list, left: ast.Node) -> Optional[ast.Node]:
    """List.Contains(constant list, conversion(x)): every item converted, a datetime with a time of day dropped
    against a date; none left is false (MN13 temporal)."""

    from .values import force
    same, kept = None, []
    for item in items:
        value = _unrowed(force, item)
        hit = _temporal(left, value)
        if hit is None or (_kind(value) == "date" and _kind(hit[1]) != "date") or (same is not None and hit[0] != same):
            return None
        same = same if same is not None else hit[0]
        if not (_kind(hit[1]) == "date" and _kind(value) == "datetime" and value.time_of_day != 0):
            kept.append(hit[1])
    if not kept:
        return Const(False)
    return replace(node, arguments=[Const(kept), same])


def _fold_binary(node: ast.Binary, ev: Any) -> ast.Node:
    op, left, right = node.op, node.left, node.right
    if op in ("as", "is"):
        return node
    if _is_const(left) and _is_const(right):                                      # MN5
        folded = _try_const(ev, node)
        if folded is not node:
            return folded
    if _is_const(right):
        folded = _fold_temporal(op, left, right.value)                            # MN13 temporal
        if folded is not None:
            return folded
        if op == "and" and right.value is False and _logical_or_null(left):       # MN9: left typed logical/null
            return Const(False)
        if op == "or" and right.value is True and _logical_or_null(left):
            return Const(True)
        if ((op == "and" and right.value is True) or (op == "or" and right.value is False)) \
                and _logical_or_null(left):                                       # NZ25: e and true (not 1)
            return left
    elif _is_const(left):
        if op == "??":                                                            # MN8
            return right if left.value is None else left
        folded = _fold_temporal(_SWAPPED.get(op, op), right, left.value)          # MN13 temporal
        if folded is not None:
            return folded
        if op == "and" and left.value is False:                                   # MN9
            return Const(False)
        if op == "or" and left.value is True:
            return Const(True)
        if ((op == "and" and left.value is True) or (op == "or" and left.value is False)) \
                and _logical_or_null(right):                                      # NZ25: true and e
            return right
    if isinstance(left, ast.If) and _is_const(left.then) and _is_const(left.otherwise) and _is_const(right):  # MN13
        a = _try_const(ev, ast.Binary(op, left.then, right))
        b = _try_const(ev, ast.Binary(op, left.otherwise, right))
        if _is_const(a) and _is_const(b) and isinstance(a.value, bool) and isinstance(b.value, bool):
            if a.value:
                return Const(True) if b.value else left.condition
            return ast.Unary("not", left.condition) if b.value else Const(False)
    if op in _ASSOCIATIVE:                                                        # MN15
        if isinstance(right, ast.Binary) and right.op == op and _is_const(left) and _is_const(right.left):
            combined = _try_const(ev, ast.Binary(op, left, right.left))
            if _is_const(combined):
                return ast.Binary(op, combined, right.right)
        if isinstance(left, ast.Binary) and left.op == op and _is_const(left.right) and _is_const(right):
            combined = _try_const(ev, ast.Binary(op, left.right, right))
            if _is_const(combined):
                return ast.Binary(op, left.left, combined)
    return node


def _fold_invoke(node: ast.Invoke, ev: Any) -> ast.Node:
    if not _is_const(node.function) or not isinstance(node.function.value, Function) or _opaque(node.function.value):
        return node
    fn = node.function.value
    if _is_value_as(node) and _is_const(node.arguments[1]) and isinstance(node.arguments[1].value, MType) \
            and not _is_const(node.arguments[0]):
        if compatible(flow_type(node.arguments[0]), node.arguments[1].value):   # NZ23: an `as` that holds is dropped
            return node.arguments[0]
        return node                                  # kept, typed T (flow_type)
    if fn.node is None and fn.name == "List.Contains" and len(node.arguments) == 2 \
            and _is_const(node.arguments[0]) and isinstance(node.arguments[0].value, list):   # MN13
        folded = _fold_contains(node, node.arguments[0].value, node.arguments[1])
        if folded is not None:
            return folded
    if all(_is_const(a) for a in node.arguments):                                 # MN7
        try:
            return Const(_unrowed(fn.invoke, [a.value for a in node.arguments]))
        except MError:
            pass
    if fn.node is None and fn.name == "List.Sum" and len(node.arguments) == 1:   # MN14
        members = _as_list_expression(node.arguments[0], 10)
        if members is not None:
            return _expand_sum(members)
    return node                                      # MN16's rewriters: none is in the fork's library


def _as_list_expression(node: ast.Node, most: int) -> Optional[list]:
    """A list literal of at most ``most`` members (MN14). A constant list never is: Desktop reads its items and
    declines (review 2026-12-01)."""
    if isinstance(node, ast.ListExpr) and not any(isinstance(x, ast.Range) for x in node.items):
        return list(node.items) if len(node.items) <= most else None
    from .values import LazyItems
    if isinstance(node, Const) and type(node.value) in (list, LazyItems) and len(node.value) <= most:
        from .values import force
        for x in node.value:                         # a buffered constant list: every item read (an error item's
            _unrowed(force, x)                       # error is not caught), then not expanded (CFV 636-644: the
    return None                                      # constant case never answers true)


def _expand_sum(members: list) -> ast.Node:
    """List.Sum({a, b, ...}) as additions: a null constant skipped, any other member read as 0 when null; the sum
    null when every non-constant member is null and no constant member is non-null (MN14)."""
    total = all_null = None
    constant = False
    for item in members:
        if _is_const(item):
            if item.value is None:
                continue
            term, test, constant = item, None, True
        else:
            test = ast.Binary("=", item, Const(None))
            term = ast.If(test, Const(0), item)
        total = term if total is None else ast.Binary("+", total, term)
        all_null = test if all_null is None else (ast.Binary("and", all_null, test) if test is not None else all_null)
    if total is None:
        return Const(None)
    return total if constant else ast.If(all_null, Const(None), total)


# --- MN17, MN18: inlining ---------------------------------------------------------------------------------------------

def _simple(node: ast.Node) -> bool:
    """MN18: a name, a constant, a field of a simple expression, an empty list or record."""
    if isinstance(node, (ast.Identifier, Const)):
        return True
    if isinstance(node, ast.FieldAccess):
        return node.target is not None and _simple(node.target)
    if isinstance(node, ast.ListExpr):
        return not node.items
    if isinstance(node, ast.RecordExpr):
        return not node.fields
    return False


class _Inliner:
    def __init__(self, limit: int):
        self.limit, self.used = limit, 0

    def visit(self, node: ast.Node, env: dict) -> ast.Node:
        if isinstance(node, ast.Identifier):
            value = env.get(node.name)
            return value if value is not None else node
        if isinstance(node, ast.Invoke):
            return self.invoke(node, env)
        if isinstance(node, ast.Function):
            return self.function(node, env, None)
        names = _binds(node)
        if names:                                       # let variables and record fields are not inlined (MN18)
            clash = _captured(names, env)
            if clash:
                return self.uncaptured(node, env, clash)
            inner = {**env, **{n: None for n in names}}
            return _map(node, lambda c: self.visit(c, inner))
        return _map(node, lambda c: self.visit(c, env))

    def uncaptured(self, node: ast.Node, env: dict, clash: set) -> ast.Node:
        """A let or record whose names would capture a name an inlined argument brings in. Desktop's expressions
        reach a let's or record's members only through the record's own identifier (CMP 119-131, 185-215), so a bare
        name never resolves to a member (CMP 703-714: arguments, then captured members): the argument keeps its
        meaning (#105e, e_B_S2, e_B_N2). Here the clashing names are renamed; a record's members become a let's,
        the record reading them, its field names kept."""
        fresh = {n: f"{n}#{next(_fresh)}" for n in clash}
        inner = {**env, **{n: ast.Identifier(fresh[n]) if n in fresh else None for n in _binds(node)}}
        if isinstance(node, ast.Let):
            return replace(node, bindings=[replace(b, name=fresh.get(b.name, b.name), value=self.visit(b.value, inner))
                                           for b in node.bindings], body=self.visit(node.body, inner))
        fresh = {f.name: fresh.get(f.name) or f"{f.name}#{next(_fresh)}" for f in node.fields}   # every member: a
        inner = {**env, **{m: ast.Identifier(fresh[m]) for m in fresh}}        # field name never hides a let's
        lets = [ast.Binding(fresh[f.name], self.visit(f.value, inner)) for f in node.fields]
        return ast.Let(lets, replace(node, fields=[replace(f, value=ast.Identifier(fresh[f.name])) for f in node.fields]))

    def function(self, node: ast.Function, env: dict, args: Optional[list]) -> ast.Function:
        params = list(node.parameters)
        inner = dict(env)
        for i, p in enumerate(params):
            if args is not None:
                inner[p.name] = args[i]
            elif p.name in env:                         # a parameter that would capture a name being inlined
                fresh = f"{p.name}#{next(_fresh)}"
                params[i] = replace(p, name=fresh)
                inner[p.name] = ast.Identifier(fresh)
            else:
                inner[p.name] = None
        body = self.visit(node.body, inner)
        if body is node.body and params == list(node.parameters):
            return node
        return replace(node, parameters=params, body=body)

    def invoke(self, node: ast.Invoke, env: dict) -> ast.Node:
        args = [self.visit(a, env) for a in node.arguments]
        if all(_simple(a) for a in args):
            target = node.function if isinstance(node.function, ast.Function) else None
            if target is None and _is_const(node.function) and isinstance(node.function.value, Function) \
                    and not _opaque(node.function.value):
                target = expression_of(node.function.value)
            if target is not None:
                required = sum(1 for p in target.parameters if not p.optional)
                if required <= len(args) <= len(target.parameters):
                    cost = complexity(target)
                    if self.used + cost <= self.limit:                   # MN17
                        self.used += cost
                        args = args + [Const(None)] * (len(target.parameters) - len(args))
                        return self.function(target, env, args).body
        fn = self.visit(node.function, env)
        if fn is node.function and all(a is b for a, b in zip(args, node.arguments)):
            return node
        return replace(node, function=fn, arguments=args)


def _identifiers(node: ast.Node, out: set) -> set:
    if isinstance(node, ast.Identifier) and not node.predefined:
        out.add(node.name)
    for c in _children(node):
        _identifiers(c, out)
    return out


def _captured(names: list, env: dict) -> set:
    """The names a let or record declares that an inlined argument in scope reads (a simple expression, MN18), when
    its names are distinct (a duplicate fails as written)."""
    if len(set(names)) != len(names):
        return set()
    free: set = set()
    for v in env.values():
        if v is not None:
            _identifiers(v, free)
    return free & set(names)


def inline(node: ast.Node, limit: int) -> ast.Node:
    return _Inliner(limit).visit(node, {})


# --- MN19: collapsing nested functions --------------------------------------------------------------------------------

def collapse(node: ast.Node, ev: Any) -> ast.Node:
    """Every function inside the outer one becomes a constant function; one that reads names declared around it
    becomes a constant function of those names, invoked with them (MN19)."""
    return _Collapser(ev).visit(node, [])


class _Collapser:
    def __init__(self, ev: Any):
        self.ev = ev

    def visit(self, node: ast.Node, scopes: list) -> ast.Node:
        if isinstance(node, ast.Identifier) and not node.predefined:
            for depth in range(len(scopes) - 1, -1, -1):
                names, refs = scopes[depth]
                if node.name in names:
                    scopes[-1][1].setdefault(node.name, depth + 1)
                    break
            return node
        names = _binds(node)
        if not names and not isinstance(node, ast.Function):
            return _map(node, lambda c: self.visit(c, scopes))
        scopes.append((set(names), {}))
        out = _map(node, lambda c: self.visit(c, scopes))
        _, refs = scopes.pop()
        outer = [n for n, d in refs.items() if d <= len(scopes)]
        if scopes:
            for n in outer:
                scopes[-1][1].setdefault(n, refs[n])
        if not isinstance(node, ast.Function) or not scopes:
            return out
        if outer:
            out = ast.Function([ast.Parameter(n) for n in outer], None, out)
        value = self._compile(out)
        if outer:
            return ast.Invoke(Const(value), [ast.Identifier(n) for n in outer])
        return Const(value)

    def _compile(self, node: ast.Function) -> Function:
        from .evaluate import _Scope
        scope = _Scope({}, None)
        fn = self.ev._Function(node, scope)
        fn.closure = (self.ev, scope)
        return fn


# --- MN3: the rounds --------------------------------------------------------------------------------------------------

def typed_expression(fn: Function, row: Optional[dict], kind: str = "record") -> Optional[ast.Function]:
    """``expression_of`` as a rewrite reads it to normalise with a parameter type: typed functions and ``as``/``is``
    in TypeRemovalVisitor's shape (NZ11, which Desktop applies at compile time to every function)."""
    token = _ROW.set(None if row is None else ("", row, kind))
    try:
        return expression_of(fn)
    finally:
        _ROW.reset(token)


def normalize(node: ast.Function, ev: Any, row: Optional[dict] = None, kind: str = "record") -> ast.Function:
    """Up to four rounds of folding, inlining and collapsing, stopping when a round changes nothing or the
    expression has grown by more than 500 nodes (MN3). ``row``: the one parameter's row type, {column: type}, as
    QueryExpressionBuilder gives it (NZ6, NZ21)."""
    token = _ROW.set(None if row is None else (node.parameters[0].name, row, kind))
    try:
        return _normalize(node, ev)
    finally:
        _ROW.reset(token)


def _normalize(node: ast.Function, ev: Any) -> ast.Function:
    grown = 0
    for _ in range(MAX_ROUNDS):
        if grown > COMPLEXITY_LIMIT:
            break
        before = node
        node = replace(node, body=fold(node.body, ev))   # the function's own parameter is the row (NZ21)
        node = inline(node, min(COMPLEXITY_LIMIT - grown, COMPLEXITY_LIMIT))
        node = collapse(node, ev)
        if node == before:
            break
        grown += complexity(node) - complexity(before)
    return node


# --- MR3: the shape the rewriter converts -----------------------------------------------------------------------------

def convertible(fn: ast.Function) -> bool:
    """A normalized function of one parameter whose body is only binaries, constants, field accesses, ifs,
    invocations, unaries and the parameter itself (MR3)."""
    if len(fn.parameters) != 1:
        return False
    param = fn.parameters[0].name

    def ok(n: ast.Node) -> bool:
        if isinstance(n, Const):
            return True
        if isinstance(n, ast.Identifier):
            return n.name == param and not n.predefined
        if isinstance(n, ast.Binary):
            return ok(n.left) and (n.op in ("as", "is") or ok(n.right))
        if isinstance(n, ast.Unary):
            return ok(n.operand)
        if isinstance(n, ast.FieldAccess):
            return n.target is not None and ok(n.target)
        if isinstance(n, ast.If):
            return ok(n.condition) and ok(n.then) and ok(n.otherwise)
        if isinstance(n, ast.Invoke):
            return ok(n.function) and all(ok(a) for a in n.arguments)
        return False
    return ok(fn.body)


def _shown(record: Record, name: str) -> str:
    try:
        return repr(record[name])
    except MError:
        return "<error>"


# --- a printer for tests ----------------------------------------------------------------------------------------------

def show(node: ast.Node) -> str:
    """Compact M-like text of a (normalized) expression: a constant is ``<value>``, a function constant ``<name>``."""
    if isinstance(node, Const):
        v = node.value
        if isinstance(v, Function):
            return f"<{v.name}>" if v.node is None else f"<fn {show(v.node)}>"
        if isinstance(v, list):
            return "<{" + ", ".join(repr(x) for x in v) + "}>"
        if isinstance(v, Record):
            return "<[" + ", ".join(f"{k}={_shown(v, k)}" for k in v.fields) + "]>"
        return f"<{v!r}>"
    if isinstance(node, Hole):
        return f"#{node.index}"
    if isinstance(node, ast.Identifier):
        return node.name.split("#")[0] + ("'" if "#" in node.name else "")     # a renamed parameter: name'
    if isinstance(node, ast.Literal):
        return repr(node.value)
    if isinstance(node, ast.Binary):
        right = node.right if isinstance(node.right, ast.Node) else node.right
        return f"({show(node.left)} {node.op} {show(right) if not node.op in ('as', 'is') else '?'})"
    if isinstance(node, ast.Unary):
        return f"({node.op} {show(node.operand)})"
    if isinstance(node, ast.FieldAccess):
        t = "" if node.target is None else show(node.target)
        return f"{t}[{node.name}]" + ("?" if node.optional else "")
    if isinstance(node, ast.ItemAccess):
        return f"{show(node.target)}{{{show(node.index)}}}"
    if isinstance(node, ast.Invoke):
        return f"{show(node.function)}(" + ", ".join(show(a) for a in node.arguments) + ")"
    if isinstance(node, ast.If):
        return f"if {show(node.condition)} then {show(node.then)} else {show(node.otherwise)}"
    if isinstance(node, ast.Function):
        return "(" + ", ".join(show(ast.Identifier(p.name)) for p in node.parameters) + f") => {show(node.body)}"
    if isinstance(node, ast.Let):
        return "let " + ", ".join(f"{b.name} = {show(b.value)}" for b in node.bindings) + f" in {show(node.body)}"
    if isinstance(node, ast.ListExpr):
        return "{" + ", ".join(show(x) for x in node.items) + "}"
    if isinstance(node, ast.RecordExpr):
        return "[" + ", ".join(f"{f.name} = {show(f.value)}" for f in node.fields) + "]"
    return type(node).__name__
