"""Table.Group's accumulator rewrite, as Power Query runs an aggregation over each group's rows (pivot-studio #105, the
covid batch; the rule ids are the audit's MR1-MR12, after the normalizer of section M.N).

``plan`` decides, per aggregation, whether it is rewritten: its function, normalized, must be one parameter whose body
converts (MR3), and every reference to the group in it must sit inside an invocation of an accumulable function
(MR4) whose other arguments are constants and whose list argument is a chain of chaining functions ending at a
column or the group (MR5); otherwise it takes the plain path over the group table (MR2, MR6). ``run`` pushes every
row of a group through each rewritten invocation (MR7, MR10); a chained List.Select needs a logical (MR8); the first
error stops that invocation and is its value (MR9); the rest of the body reads the results (MR6).

Only the accumulable and chaining functions the fork's library has are recognised (List.First, List.Sum, List.Count,
List.FirstN, Table.RowCount; List.Select, List.Transform, List.FirstN): the others of MR4 and MR5 can't be named in a
fork query. List.FirstN is rewritten only for a count (LX11, LL 96-106: ``countOrCondition.AsNumber`` then Take's
``AsInteger32``; a condition, null or a count outside Int32 is MR4's ValueException, so the plain path, as measured
#394); with no negative check, chained it selects nothing (an empty sum is null) and as the outer accumulator its
``new List<IValueReference>(-1)`` fails the refresh (LL 911). List.Count
counts the rows pushed, reading none (HL28); a chained List.Transform wraps each pushed reference, its function run
only when the value is read (HL38). List.Count directly over the group (a table) takes the plain path: unprobed.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Optional

from . import ast
from .normalize import Const, Hole, _map, convertible, expression_of, normalize
from .values import ANY
from .values import CellError, EngineFailure, Function, MError, Record, Refusal, Thunk, bare, force, force_keep

# name: the index of the enumerable parameter (MR4, MR5)
ACCUMULABLE = {"List.First": 0, "List.Sum": 0, "List.Count": 0, "List.FirstN": 0, "Table.RowCount": 0}
CHAINING = {"List.Select": 0, "List.Transform": 0, "List.FirstN": 0}


class _Refused(Exception):
    pass


@dataclass
class _Accumulation:
    terminal: str
    args: list                 # the constant arguments, padded with nulls (MR4)
    source: Optional[str]      # a column name, or None for the group itself (MR5)
    stages: list               # chaining (name, args), applied from the source outward


@dataclass
class Plan:
    body: ast.Node             # the result extractor: Holes for the accumulations (MR6)
    accumulations: list


def _library(node: ast.Node, names: dict) -> Optional[Function]:
    if isinstance(node, Const) and isinstance(node.value, Function) and node.value.node is None \
            and node.value.name in names:
        return node.value
    return None


def _arguments(inv: ast.Invoke, fn: Function, at: int) -> Optional[list]:
    """The invocation's arguments padded with nulls to the function's maximum; None outside its arity or when an
    argument other than the enumerable one isn't a constant (MR4)."""
    args = list(inv.arguments)
    if not fn.min_args <= len(args) <= fn.max_args:
        return None
    args += [Const(None)] * (fn.max_args - len(args))
    if any(not isinstance(a, Const) for i, a in enumerate(args) if i != at):
        return None
    return args


def _creates(name: str, args: list) -> bool:
    """Whether the function's accumulator accepts its constant arguments (a refusal is MR4's ValueException)."""
    if name == "List.Sum":                       # precision: null, or a Precision value
        p = args[1].value
        return p is None or (isinstance(p, (int, float)) and not isinstance(p, bool) and p in (0, 1))
    if name in ("List.Select", "List.Transform"):   # the selection or transform must be a function
        return isinstance(args[1].value, Function)
    if name == "List.FirstN":                    # AsNumber, then Take's AsInteger32 (LL 96-106, 1014-1022)
        return _take_count(args[1].value) is not None
    return True


def _take_count(value: Any) -> Optional[int]:
    """FirstN's count as its accumulator reads it, or None where that read throws (a ValueException: not rewritten)."""
    from .list_slices import _int32, _is_number
    if not _is_number(value):                    # a function, null, text: AsNumber throws
        return None
    try:
        return _int32(value)                     # a fraction or a count outside Int32: AsInteger32 throws
    except MError:
        return None


class _Builder:
    def __init__(self, param: str, columns: list):
        self.param, self.columns, self.accumulations = param, columns, []

    def visit(self, node: ast.Node) -> ast.Node:
        if isinstance(node, ast.Identifier) and node.name == self.param:
            raise _Refused                       # the group read outside an accumulation (MR6)
        if isinstance(node, ast.Invoke):
            hole = self.rewrite(node)
            if hole is not None:
                return hole
        return _map(node, self.visit)

    def rewrite(self, inv: ast.Invoke) -> Optional[Hole]:
        fn = _library(inv.function, ACCUMULABLE)
        if fn is None:
            return None
        at = ACCUMULABLE[fn.name]
        args = _arguments(inv, fn, at)
        if args is None or not _creates(fn.name, args):
            return None
        chain = self.chain(args[at])
        if chain is None:
            return None
        source, stages = chain
        if fn.name == "List.Count" and source is None and not stages:
            return None                          # List.Count of the group table itself: the plain path (unprobed)
        self.accumulations.append(_Accumulation(fn.name, args, source, stages))
        return Hole(len(self.accumulations) - 1)

    def chain(self, node: ast.Node) -> Optional[tuple]:
        """(source, stages from the source outward) for a chain ending at a column or the group (MR5)."""
        if isinstance(node, ast.Identifier) and node.name == self.param:
            return None, []
        if isinstance(node, ast.FieldAccess) and isinstance(node.target, ast.Identifier) \
                and node.target.name == self.param and not node.optional and node.name in self.columns:
            return node.name, []
        if isinstance(node, ast.Invoke):
            fn = _library(node.function, CHAINING)
            if fn is not None:
                at = CHAINING[fn.name]
                args = _arguments(node, fn, at)
                if args is not None and _creates(fn.name, args):
                    inner = self.chain(args[at])
                    if inner is not None:
                        return inner[0], inner[1] + [(fn.name, args)]
        return None


def plan(fn: Function, columns: list, types: Optional[list] = None) -> Optional[Plan]:
    """The aggregation's rewrite, or None for the plain path (MR2-MR6)."""
    from .normalize import typed_expression
    group = dict(zip(columns, types if types is not None else [ANY] * len(columns)))
    expr = typed_expression(fn, group, "table")
    body, param = None, "_"
    if expr is not None and len(expr.parameters) == 1:
        norm = normalize(expr, fn.closure[0], row=group, kind="table")   # the group's table type; an error
        # escaping the normalizer fails the group's rows: the
        if convertible(norm):                    # rewriter catches only its own refusal (ARW 20-35, GQ 322)
            body, param = norm.body, norm.parameters[0].name
    if body is None:                             # no expression, or one that doesn't convert: f(_) (MR3)
        body = ast.Invoke(Const(fn), [ast.Identifier(param)])
    builder = _Builder(param, columns)
    try:
        extractor = builder.visit(body)
    except _Refused:
        return None
    if not builder.accumulations:
        return None if _reads_group(body, param) else Plan(extractor, [])
    return Plan(extractor, builder.accumulations)


def _reads_group(node: ast.Node, param: str) -> bool:
    return any(isinstance(n, ast.Identifier) and n.name == param for n in ast.walk(node))


# --- running a plan over a group ------------------------------------------------------------------------------------

def _read(ref: Any) -> Any:
    if isinstance(ref, CellError):
        raise ref.error
    if isinstance(ref, _Transformed):
        return ref.read()
    return force_keep(ref)                       # the cell object, as List.First's (MD24, MD37)


class _Transformed:
    """A pushed reference through List.Transform's function (TransformAccumulable): run when the value is read, again
    at each read (HL35)."""

    __slots__ = ("fn", "ref")

    def __init__(self, fn: Function, ref: Any):
        self.fn, self.ref = fn, ref

    def read(self) -> Any:
        return force_keep(self.fn.invoke([_read(self.ref)]))     # the transform's result, kept (MD27)


def _transformed(fn: Function, ref: Any) -> "_Transformed":
    return _Transformed(fn, ref)


def _row_record(columns: list, row: list) -> Record:
    return Record({n: (Thunk(_raise_later(c.error)) if isinstance(c, CellError) else Thunk.of(c))
                   for n, c in zip(columns, row)})


def _raise_later(error: MError):
    def get() -> Any:
        raise error
    return get


class _Accumulator:
    def __init__(self, acc: _Accumulation, columns: list):
        self.acc, self.columns = acc, columns
        self.at = None if acc.source is None else columns.index(acc.source)
        self.error: Optional[MError] = None
        self.first, self.has_first, self.count = None, False, 0
        self.takes = {i: _take_count(args[1].value) for i, (name, args) in enumerate(acc.stages)
                      if name == "List.FirstN"}   # each chained FirstN's remaining count (ChainingTakeAccumulable)
        if acc.terminal == "List.FirstN":
            self.take = _take_count(acc.args[1].value)
            _check_capacity(self.take)
            self.buffer: list = []
        if acc.terminal == "List.Sum":
            from .lists import SumAccumulator
            self.sum = SumAccumulator(acc.args[1].value)

    def push(self, row: list) -> None:
        if self.error is not None:               # the first error stops the accumulation (MR9)
            return
        try:
            ref = _row_record(self.columns, row) if self.at is None else row[self.at]   # a lazy cell (MR7)
            for i, (name, args) in enumerate(self.acc.stages):
                if name == "List.FirstN":        # counts what reaches it, reading nothing; a negative count selects
                    if self.takes[i] <= 0:       # nothing (no negative check, LL 953-961)
                        return
                    self.takes[i] -= 1
                    continue
                if name == "List.Transform":
                    ref = _transformed(args[1].value, ref)   # run when read (HL38)
                    continue
                if name == "List.Select":
                    keep = force(args[1].value.invoke([_read(ref)]))   # every row tested (MR10)
                    if not isinstance(keep, bool):
                        from .covid_lists import _cast
                        raise _cast(keep, "Logical")                    # null too (MR8)
                    if not keep:
                        return
            self.terminal(ref)
        except MError as e:
            self.error = e

    def terminal(self, ref: Any) -> None:
        name = self.acc.terminal
        if name == "List.First":
            if not self.has_first:               # kept unread: an error cell raises when the result is read
                self.first, self.has_first = ref, True
        elif name == "List.FirstN":
            if len(self.buffer) < self.take:     # kept unread (TakeAccumulator.AccumulateNext, LL 914)
                self.buffer.append(ref)
        elif name == "List.Sum":
            self.sum.add(bare(_read(ref)))       # read and added as it is pushed: a text value fails here
        else:                                    # Table.RowCount, List.Count: nothing read (HL28)
            self.count += 1

    def current(self) -> Any:
        if self.error is not None:
            raise self.error
        name, args = self.acc.terminal, self.acc.args
        if name == "List.First":
            return _read(self.first) if self.has_first else args[1].value
        if name == "List.Sum":
            return self.sum.value()
        if name == "List.FirstN":
            return _as_list(self.buffer)         # ListValue.New(buffer): type list (LL 904)
        return self.count


def _check_capacity(take: int) -> None:
    """TakeAccumulator's ``new List<IValueReference>(count)`` (LL 911), made when a group's first row arrives: a
    negative count is .NET's ArgumentOutOfRangeException, failing the whole refresh. The list reserves its capacity at
    once: past 0x7FEFFFFF elements no .NET array can hold it, whatever the GC's settings, so the allocation can only
    fail, and the engine reports it as running out of memory (measured at 2147483647, #369's u396_huge_count).
    Below that it depends on gcAllowVeryLargeObjects (not found in the tree) and the memory free, so past 2^24 it is
    refused, never guessed (#396)."""
    if take < 0:
        raise EngineFailure("Non-negative number required.\r\nParameter name: capacity")
    if take > 0x7FEFFFFF:
        raise EngineFailure("Evaluation ran out of memory and can't continue.")
    if take > _CAPACITY_HELD:
        # a refusal no try may absorb: Desktop answers either the list or a failed refresh (the review of .18)
        raise Refusal("Expression.Error", f"List.FirstN's count {take} in a Table.Group aggregation reserves more "
                      "than a refresh here is known to allocate: not supported yet.")


_CAPACITY_HELD = 2 ** 24


def start(p: Plan, columns: list) -> list:
    """A group's accumulators, made as its first row arrives (GroupQuery: CreateAccumulator before any later row's
    key is read): raises what making one raises (a negative FirstN: ``EngineFailure``)."""
    return [_Accumulator(a, columns) for a in p.accumulations]


def push(accs: list, row: list) -> None:
    """One row through a group's accumulators, as it arrives (AccumulateNext, before the next row's key)."""
    for a in accs:
        a.push(row)


def finish(p: Plan, accs: list) -> Any:
    """The aggregation's value from its fed accumulators: the extractor (MR6, MR9); its error is the cell's."""
    def result(a: _Accumulator) -> Function:
        return Function("accumulation", lambda: a.current(), 0, 0)

    body = _fill(p.body, [result(a) for a in accs])
    from .evaluate import _Evaluator, _Scope
    try:
        return _Evaluator(None, "en-US").eval(body, _Scope({}, None))
    except MError as e:
        return CellError(e)


def _as_list(buffer: list) -> list:
    """The buffered references as a list, each read only when its item is: references through List.Transform stages
    (every item through the same stages) become List.Transform's own lazy list over the unread sources (HL35: the
    function runs at each read)."""
    if not buffer or not isinstance(buffer[0], _Transformed):
        return list(buffer)
    from .helpers import TransformedList
    return TransformedList(_as_list([b.ref for b in buffer]), buffer[0].fn)


def run(p: Plan, columns: list, rows: list) -> Any:
    """The aggregation's value for one group's rows: ``start``, every row ``push``ed, ``finish`` (MR7-MR10)."""
    accs = start(p, columns)
    for r in rows:
        push(accs, r)
    return finish(p, accs)


def _fill(node: ast.Node, results: list) -> ast.Node:
    if isinstance(node, Hole):
        return ast.Invoke(Const(results[node.index]), [])
    return _map(node, lambda c: _fill(c, results))
