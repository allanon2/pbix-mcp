"""Refresh tables of an open model: re-run their Power Query (M) and give the
DAX engine the new rows, as Desktop's refresh reloads a table.

``refresh_tables(alias, names)``:

1. evaluates each named table's M partitions (``pbix_mcp.m``, in the model's
   ``SourceQueryCulture``; another query a partition names is evaluated from
   its own M; several partitions are appended) and loads every value into
   its model column's data type (``returnErrorValuesAsNull`` from the model's
   DataAccessOptions);
2. recomputes everything calculated that depends on a refreshed table: a
   table's calculated columns, and calculated tables, found by the tables
   their DAX names -- through the measures it names, and through the tables
   related to a named one (a VALUES over a dimension gains a blank row from
   its facts) -- in dependency order; each from its own expression in the
   model's culture, each value checked against its declared type;
3. installs the result as the model's tables in one assignment, and keeps it
   as the model's refresh overlay: the engine's context, rebuilt after any
   cache drop, carries the refreshed tables for as long as the model's
   DataModel is the one refreshed (an edit of the model drops them).

``recompute_volatile(alias)`` runs steps 2 and 3 alone, from the calculated
tables and columns whose DAX calls TODAY, NOW, UTCTODAY or UTCNOW (directly or
through a measure), as Desktop recomputes them on opening a file.

Nothing is written to the file: tools that read the file itself
(pbix_get_table_data, a save) see its saved rows. A failure raises
``RefreshError`` naming the table, and the model keeps what it had.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import sqlite3
import tempfile
from dataclasses import dataclass, field
from typing import Any, Callable, Optional, Sequence, Union

from pbix_mcp.m import (
    EngineFailure,
    MError,
    MSyntaxError,
    Refusal,
    ScriptNotRun,
    Table,
    SourceUnsupported,
    UnmappedSource,
    compile_document,
    evaluate,
    referenced_document,
)
from pbix_mcp.m.values import CYCLIC_REFERENCE, Record
from pbix_mcp.m.load import load_rows

# AMO Column data type -> pbix_mcp.m.load's names, and the calc-column materializer's.
_LOAD_TYPE = {2: "string", 6: "int64", 8: "double", 9: "dateTime", 10: "decimal", 11: "boolean"}
_CALC_TYPE = {2: "String", 6: "Int64", 8: "Double", 9: "DateTime", 10: "Decimal", 11: "Boolean"}


class RefreshError(Exception):
    """A refresh that failed; ``table`` is the table it failed on."""

    def __init__(self, table: str, message: str):
        super().__init__(f"{table}: {message}")
        self.table, self.message = table, message


@dataclass
class RefreshResult:
    tables: dict[str, int] = field(default_factory=dict)          # refreshed table -> rows
    calculated_columns: list[str] = field(default_factory=list)    # tables whose calculated columns were recomputed
    calculated_tables: list[str] = field(default_factory=list)     # recomputed, in order
    unmapped: dict[str, str] = field(default_factory=dict)         # table -> a file or URL the mapping doesn't cover
    # table -> a source it can't read here (SourceUnsupported: .path, .message), or what the evaluator hasn't
    # ported (Refusal: .reason, .message, no path; #399); both keep the table's data
    unsupported: dict[str, Union[SourceUnsupported, Refusal]] = field(default_factory=dict)
    not_run: dict[str, ScriptNotRun] = field(default_factory=dict)  # table -> a Python step the runner didn't run


@dataclass
class StepPreview:
    """A query's value at one step, as Power Query's editor previews it.

    ``kind``: "table" (``columns`` and the first ``rows``, ``more`` when the table has more), "value" (a value that
    isn't a table, in ``value``), "error" (the step's value is an error: ``reason`` and ``message``), "unsupported"
    (it uses library functions this evaluator doesn't implement, by name in ``names``, through the queries it reads
    too), "unsupportedSource" (a source a refresh here can't read, such as a web source that needs sign-in: ``path``
    and ``message``), "unmapped" (it reads a file or URL the caller doesn't map: ``path``), or "notRun" (a Python step not approved to
    run: ``message``), or "refused" (something the evaluator hasn't ported, refused by name, never an M error: ``message``;
    #399).
    A table's cells are values, or ``CellError`` for a cell whose value is an error."""
    kind: str
    columns: list = field(default_factory=list)     # (name, MType)
    rows: list = field(default_factory=list)
    more: bool = False
    value: Any = None
    reason: Optional[str] = None
    message: Optional[str] = None
    path: Optional[str] = None
    names: list = field(default_factory=list)


# --- #409: the firewall's static cycle check -----------------------------------------------------------------------

def _firewall_on(meta: "_Metadata") -> bool:
    """Desktop's formula firewall runs unless the model's DataAccessOptions say fastCombine (Ignore privacy levels):
    MashupResource.cs 487, ``enableFirewall = !fastCombine``."""
    return not meta.fast_combine


def _partition_graph(members: dict[str, list[str]]) -> tuple[dict, dict]:
    """The model's queries as Desktop's firewall partitions them (MemberLet1, MemberLetPartitionedDocument): a member
    whose expression is a ``let`` whose body names one of its variables is one partition per variable, any other
    member one partition. Returns (each partition's inputs, each member's specific partition: the body variable's when
    split, GetSpecificPartitionKey). A partition's inputs are what its text names syntactically (ReferenceVisitor):
    a sibling variable, or another member's specific partition; function bodies and unread steps count, never itself.
    A variable naming itself with ``@`` is itself; without, the member of that name (Environment's exclusion). A member that doesn't parse has no inputs (its own
    evaluation reports it); one with several partitions' texts is one partition."""
    from pbix_mcp.m import ast
    from pbix_mcp.m.check import MODEL_SECTION, parse_document, source_imports

    trees: dict[str, list] = {}
    for name, texts in members.items():
        trees[name] = []
        for t in texts:
            try:
                trees[name].append(parse_document(t))
            except MSyntaxError:
                pass

    def split(ts: list):
        return _split_let(ts[0]) if len(ts) == 1 else None

    specific = {n: ((n, s.body.name) if (s := split(ts)) else (n, None)) for n, ts in trees.items()}

    def inputs(node: Any, siblings: dict, own: tuple) -> set:
        # a binding's own name without @ steps past its own entry to the member of that name (Environment's
        # exclusion, VisitInitializer); with @ it is the binding itself
        out, at = set(), set()
        for section, name in source_imports(node, inclusive=at):
            if section is None and name in siblings and siblings[name] != own:
                key = siblings[name]
            elif section is None or section == MODEL_SECTION:
                key = specific.get(name)
            else:
                key = None
            if key is not None and key != own:
                out.add(key)
        for name in at:
            key = siblings.get(name) or specific.get(name)
            if key is not None and key != own:
                out.add(key)
        return out

    graph: dict[tuple, set] = {}
    for name, ts in trees.items():
        let = split(ts)
        if let is None:
            graph[(name, None)] = set().union(*(inputs(t, {}, (name, None)) for t in ts)) if ts else set()
            continue
        siblings = {b.name: (name, b.name) for b in let.bindings}
        for b in let.bindings:
            graph.setdefault((name, b.name), set()).update(inputs(b.value, siblings, (name, b.name)))
    return graph, specific


def _split_let(tree: Any) -> Any:
    """``tree`` when it is a ``let`` whose body names one of its variables (MemberLet1 splits it), else None."""
    from pbix_mcp.m import ast
    if isinstance(tree, ast.Let) and isinstance(tree.body, ast.Identifier) and any(b.name == tree.body.name for b in tree.bindings):
        return tree
    return None


def compile_evaluated(text: str, known: Callable[[str], bool], firewall: bool, step: Optional[str] = None) -> Any:
    """The evaluated query's tree, its source errors raised before it runs (#354, #369). With the firewall on, a split
    member's partition is its variable's own text (MemberLetPartitionedDocument.GetPartition: the node's range): the
    source checks read that text alone, its siblings are other partitions, and an unknown name or duplicate elsewhere
    in the let raises only where it is read (measured, ``u369_split_*``: the unread step's Foo loads 1, the read one a
    cell error). Without the firewall the whole member is one document."""
    from pbix_mcp.m import compile_document, parse_document, referenced_document
    if firewall:
        try:
            tree = _split_let(parse_document(text))
        except MSyntaxError:
            tree = None
        if tree is not None:
            names = {b.name for b in tree.bindings}
            var = step if step in names else tree.body.name
            value = next(b.value for b in tree.bindings if b.name == var)
            compile_document(text[value.start:value.end], known=known, siblings=names, own=var)
            return referenced_document(text)
    return compile_document(text, known=known)


def _reaches_a_cycle(graph: dict, root: tuple) -> bool:
    """FirewallPlanBuilder.AddPartition from ``root``: a walk meeting a partition still being walked marks every
    partition it walked cyclic, ``root`` first; FirewallPartition then fails it unevaluated (BeginGetResult)."""
    state = {root: 1}                     # 1: being walked, 2: walked
    stack = [(root, iter(sorted(graph.get(root, ()), key=repr)))]
    while stack:
        node, it = stack[-1]
        for nxt in it:
            seen = state.get(nxt)
            if seen == 1:
                return True
            if seen is None:
                state[nxt] = 1
                stack.append((nxt, iter(sorted(graph.get(nxt, ()), key=repr))))
                break
        else:
            state[node] = 2
            stack.pop()
    return False


def _static_cycle(meta: "_Metadata", members: dict[str, list[str]], name: str, step: Optional[str] = None,
                  graph: Optional[tuple] = None) -> None:
    """Raise Desktop's cyclic reference when the firewall is on and ``name``'s partition (``step``'s, when the member is
    split and has it) reaches a cross-query reference cycle (pivot-studio #409, measured: ``c409_*``): before it runs,
    and no ``try`` inside it catches it."""
    if not _firewall_on(meta):
        return
    g, specific = graph or _partition_graph(members)
    root = (name, step) if step is not None and (name, step) in g else specific.get(name)
    if root is not None and _reaches_a_cycle(g, root):
        raise MError("Expression.Error", CYCLIC_REFERENCE)


def _unimplemented(tree: Any, meta: "_Metadata") -> list[str]:
    """The names ``tree`` uses, directly or through the model's queries it reads, that Desktop's library has and this
    evaluator doesn't implement, in order of first use. A name Desktop doesn't know either is no refusal: a read
    query's unknown name is the evaluator's M error where it is read, and an unread one is never raised (#369's
    leftovers 2 and 4, measured: ``u369_query_unknown_*``)."""
    from pbix_mcp.m import free_names, parse_document
    from pbix_mcp.m._desktop_names import DESKTOP_NAMES
    from pbix_mcp.m.evaluate import LIBRARY

    from pbix_mcp.m import ast

    out: dict[str, None] = {}
    seen: set[str] = set()
    # Of a let, only what its body reads, variable by variable: evaluation is lazy, so a variable the step doesn't
    # depend on is never evaluated
    todo = [tree]
    if isinstance(tree, ast.Let):
        local = {b.name: b.value for b in tree.bindings}
        used: set[str] = set()
        queue = [tree.body.name] if isinstance(tree.body, ast.Identifier) else list(free_names(tree.body))
        while queue:
            name = queue.pop(0)
            if name in local and name not in used:
                used.add(name)
                queue.extend(n for n in free_names(local[name]) if n in local)
        # in the query's own order
        todo = [b.value for b in tree.bindings if b.name in used]
        if not isinstance(tree.body, ast.Identifier):
            todo.append(tree.body)
    while todo:
        node = todo.pop(0)
        for name in free_names(node):
            if isinstance(tree, ast.Let) and name in {b.name for b in tree.bindings}:
                continue
            if name in meta.m:
                if name not in seen:
                    seen.add(name)
                    for t in meta.m[name]:
                        try:
                            todo.append(parse_document(t))
                        except MSyntaxError:
                            pass   # its own evaluation reports it
            elif name not in LIBRARY and name in DESKTOP_NAMES:
                out.setdefault(name, None)
    return list(out)


_PREVIEWED = "\x00previewed"   # the previewed text, when it is no model query (no M name can be this)


def preview_step(alias: str, text: str, step: Optional[str] = None, *, limit: int = 1000, query: Optional[str] = None,
                 files: Optional[Callable[[str], bytes]] = None, web: Any = None,
                 python: Optional[Callable[[str, dict[str, bytes]], dict[str, bytes]]] = None) -> StepPreview:
    """``text`` (a query's M) evaluated to ``step``, one of its top-level ``let``'s variables (None: the whole query),
    over the model's other queries, its source culture, ``files`` and ``python`` as a refresh evaluates them. The
    ``let`` is re-rooted at the step as a tree (its variables, with the step's name as the body); its text is never
    edited. Nothing is installed: the model's data is unchanged. ``query`` names the model's query ``text`` is (an
    edited copy of): the edited text stands for that member, for the firewall's cycle check (#409) and its reads."""
    from pbix_mcp import server
    from pbix_mcp.m import ast, compile_document, referenced_document

    info = server._ensure_open(alias)
    meta = _Metadata(info)
    section = _Section()
    if query is not None:                  # the text IS that member: reading its name meanwhile is a cycle (#398)
        section.running.add(query)

    def resolve(name: str) -> Any:
        texts = meta.m.get(name)
        if not texts:
            raise MError("Expression.Error", f"The name '{name}' wasn't recognized.")
        return section.member(name, name, lambda: _append(
            [evaluate(referenced_document(t), resolve=resolve, culture=meta.m_culture, files=files, web=web,
                      python=python, count_runes=meta.count_runes, members=list(meta.m)) for t in texts], name))

    try:
        members = {**meta.m, (query if query is not None else _PREVIEWED): [text]}
        _static_cycle(meta, members, query if query is not None else _PREVIEWED, step)     # #409
        tree = compile_evaluated(text, meta.m.__contains__, _firewall_on(meta), step)   # source errors first (#369)
        if step is not None:
            if not isinstance(tree, ast.Let) or not any(b.name == step for b in tree.bindings):
                raise MError("Expression.Error", f"The query has no step named '{step}'.")
            tree = ast.Let(tree.bindings, ast.Identifier(step), start=tree.start, end=tree.end)
        missing = _unimplemented(tree, meta)
        if missing:
            return StepPreview("unsupported", names=missing)
        value = evaluate(tree, resolve=resolve, culture=meta.m_culture, files=files, web=web, python=python,
                         count_runes=meta.count_runes, members=list(meta.m))
        if query is not None and step is None:    # the edited member is made: its delayed items, read from here on,
            section.running.discard(query)        # read it as one finished, as Desktop's do (#403)
            section.local[query] = value
        if isinstance(value, Table):              # enumerating a lazy step raises its row error here (R10-O1)
            rows = value.rows
            return StepPreview("table", columns=list(zip(value.columns, value.types)), rows=rows[:limit],
                               more=len(rows) > limit)
        _read_shown(value)                        # a lazy list's or record's refusal answers here, not later (#399)
    except UnmappedSource as e:
        return StepPreview("unmapped", path=e.path)
    except SourceUnsupported as e:
        return StepPreview("unsupportedSource", path=e.path, message=e.message)
    except ScriptNotRun as e:
        return StepPreview("notRun", message=str(e))
    except EngineFailure as e:                    # the editor's own words for it are unmeasured: the .NET message
        return StepPreview("error", reason=None, message=e.message)
    except RecursionError:                        # a lazy value reading itself past evaluation, as evaluate says it
        return StepPreview("error", reason="Expression.Error", message=NESTED_TOO_DEEPLY)
    except Refusal as e:                          # what the evaluator hasn't ported, never an M error (#399)
        return StepPreview("refused", message=e.message)
    except MError as e:
        return StepPreview("error", reason=e.reason, message=e.message)
    except MSyntaxError as e:
        return StepPreview("error", reason="Expression.SyntaxError", message=e.message)
    return StepPreview("value", value=value)


def _read_shown(value: Any) -> None:
    """What the editor shows of a value read now: a list's first 200 items, a record's fields. Its source, Python and
    refusal signals raise (preview_step answers them); an item's or field's M error stays its own."""
    try:
        reads = ([lambda n=n: value[n] for n in value.fields] if isinstance(value, Record)
                 else [lambda i=i: value[i] for i in range(min(200, len(value)))] if isinstance(value, list) else [])
    except MError:
        return
    for read in reads:
        try:
            read()
        except MError:
            pass


def datamodel_fingerprint(info: dict) -> str:
    """The open model's DataModel as it is now (a refresh overlay holds while this is unchanged)."""
    with open(os.path.join(info["work_dir"], "DataModel"), "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def refresh_tables(alias: str, names: Sequence[str], *,
                   files: Optional[Callable[[str], bytes]] = None, web: Any = None,
                   python: Optional[Callable[[str, dict[str, bytes]], dict[str, bytes]]] = None) -> RefreshResult:
    """Refresh ``names`` (tables whose partitions are M) of the model open as ``alias``. ``files`` reads the files
    the M names (the caller's path mapping, raising UnmappedSource for one it doesn't map): a table whose M needs an
    unmapped file keeps its saved data and is listed in ``unmapped`` (ADR-0013), not failed. ``python`` runs its
    Python.Execute steps (pbix_mcp.m.python): a table whose step it doesn't run (ScriptNotRun) keeps its saved data
    and is listed in ``not_run``."""
    try:
        return _refresh(alias, list(names), files, python, web)
    except RefreshError:
        raise
    except Exception as e:  # noqa: BLE001 - whatever failed, the model is untouched; say so as a refresh error
        raise RefreshError(", ".join(names) or "(none)", f"{type(e).__name__}: {e}") from e


def _refresh(alias: str, names: list[str], files: Optional[Callable[[str], bytes]],
             python: Optional[Callable[[str, dict[str, bytes]], dict[str, bytes]]] = None,
             web: Any = None) -> RefreshResult:
    from pbix_mcp import server

    info = server._ensure_open(alias)
    ctx = server._get_dax_context(alias)
    fingerprint = datamodel_fingerprint(info)
    meta = _Metadata(info)
    result = RefreshResult()
    work: dict[str, dict] = dict(ctx["tables"])

    # 1. Every named table's data, before anything calculated reads it.
    section = _Section()                   # by name: the refreshed table's own read of itself is a cycle too

    def resolve(name: str, own: bool = False) -> Any:
        # own: the table being refreshed, whose source errors (#354: a duplicate name) fail it before it runs
        texts = meta.m.get(name)
        if not texts:
            raise MError("Expression.Error", f"The name '{name}' wasn't recognized.")
        if own:
            read = lambda t: compile_evaluated(t, meta.m.__contains__, _firewall_on(meta))  # noqa: E731
        else:
            read = referenced_document
        return section.member((name, own), name, lambda: _append(
            [evaluate(read(t), resolve=resolve, culture=meta.m_culture, files=files, web=web, python=python,
                      count_runes=meta.count_runes, members=list(meta.m)) for t in texts], name))

    graph = _partition_graph(meta.m) if _firewall_on(meta) else None
    for name in names:
        section.begin()                    # each table's partition is its own evaluation, as Desktop's
        if name not in meta.partition_m:
            raise RefreshError(name, "it has no M partition to refresh")
        if name in meta.other_partitions:
            raise RefreshError(name, "it has partitions that aren't M as well")
        data = meta.data_columns(name)
        try:
            _static_cycle(meta, meta.m, name, graph=graph)         # before it runs (#409)
            value = resolve(name, True)
            if not isinstance(value, Table):
                raise MError("Expression.Error", "The query doesn't return a table.")
            rows = load_rows(value, [(src, _LOAD_TYPE.get(t, "string")) for _, src, t in data],
                             errors_as_null=meta.errors_as_null)
        except UnmappedSource as e:
            result.unmapped[name] = e.path
            continue
        except (SourceUnsupported, Refusal) as e:   # the table keeps its data, reported unsupported (#399)
            result.unsupported[name] = e
            continue
        except ScriptNotRun as e:
            result.not_run[name] = e
            continue
        except (MError, MSyntaxError) as e:
            raise RefreshError(name, str(e)) from None
        except EngineFailure as e:                # Desktop's whole refresh fails with .NET's message (#396)
            raise RefreshError(name, e.message) from None
        except RecursionError:                    # a lazy value reading itself past evaluation (#398's review)
            raise RefreshError(name, f"[Expression.Error] {NESTED_TOO_DEEPLY}") from None
        rows = [[_stored(v) for v in r] for r in rows]
        work[name] = {"columns": [n for n, _, _ in data], "rows": rows}
        result.tables[name] = len(rows)

    names = [n for n in names if n not in result.unmapped and n not in result.not_run and n not in result.unsupported]
    _recalculate(server, alias, info, ctx, meta, work, names, [], result, fingerprint)
    return result


def recompute_volatile(alias: str) -> RefreshResult:
    """Recompute the calculated tables and columns of the model open as ``alias`` whose DAX calls TODAY, NOW,
    UTCTODAY or UTCNOW (directly or through a measure it names), and everything calculated over them, as of now.

    Desktop recomputes such a table on opening the file: a calculated table built from TODAY() and saved on one
    day answers, opened on a later day, as of that day (measured on Desktop 2.157, pivot-studio #316); its
    file holds the rows of the day it was saved. Whether Desktop does the same for a calculated column calling
    TODAY() isn't measured; it is recomputed here by the same rule. Nothing is read from M. A failure raises
    ``RefreshError`` naming the table, and the model keeps its saved rows."""
    try:
        from pbix_mcp import server

        info = server._ensure_open(alias)
        ctx = server._get_dax_context(alias)
        fingerprint = datamodel_fingerprint(info)
        meta = _Metadata(info)
        result = RefreshResult()
        seeds = _volatile_nodes(meta, ctx)
        if seeds:
            _recalculate(server, alias, info, ctx, meta, dict(ctx["tables"]), [], seeds, result, fingerprint)
        return result
    except RefreshError:
        raise
    except Exception as e:  # noqa: BLE001 - whatever failed, the model is untouched; say so as a refresh error
        raise RefreshError("(volatile calculations)", f"{type(e).__name__}: {e}") from e


def _recalculate(server: Any, alias: str, info: dict, ctx: dict, meta: "_Metadata", work: dict[str, dict], names: list[str],
                 seeds: list[tuple[str, str]], result: RefreshResult, fingerprint: str) -> None:
    """Steps 2 and 3 of a refresh: recompute what's calculated over the refreshed ``names`` and the ``seeds``
    (calculated nodes stale in themselves), in dependency order, and install the result."""
    # 2. What's calculated over them, in dependency order.
    nodes = _stale_nodes(meta, ctx, set(names), seeds)
    for kind, name in _ordered(nodes, meta, ctx):
        snapshot = dict(work)       # each step evaluates over its own mapping: engine caches key on its identity
        if kind == "columns":
            base = work[name] if name in names else _data_part(name, work[name], meta)
            work[name] = _with_calculated_columns(server, name, base, meta, snapshot, ctx)
            result.calculated_columns.append(name)
        else:
            work[name] = _calculated_table(server, name, meta, snapshot, ctx)
            result.calculated_tables.append(name)

    # Refreshed tables without calculated columns still need their stored column order.
    for name in names:
        if ("columns", name) not in nodes:
            work[name] = _in_order(name, work[name], ctx["tables"].get(name), meta)

    # 3. Install: a fresh mapping, kept as the model's refresh overlay.
    changed = {t: work[t] for t in [*names, *(n for _, n in nodes)]}
    overlay = info.get("refresh_overlay")
    tables = {**(overlay["tables"] if overlay and overlay["datamodel"] == fingerprint else {}), **changed}
    info["refresh_overlay"] = {"datamodel": fingerprint, "tables": tables}
    new_ctx = dict(ctx)
    new_ctx["tables"] = dict(work)
    server._dax_cache[alias] = new_ctx      # one assignment: readers see the old context or the new one


NESTED_TOO_DEEPLY = "Evaluation nested too deeply."


def _holds_delayed(value: Any) -> bool:
    """Whether a member's value holds a list literal's delayed items (``LazyItems``): in its lists, nested lists or
    computed record fields. A table's cells never do (its builders read their items)."""
    from pbix_mcp.m.values import LazyItems, Thunk
    stack, seen = [value], set()
    while stack:
        x = stack.pop()
        if id(x) in seen:
            continue
        seen.add(id(x))
        if isinstance(x, LazyItems):
            return True
        if isinstance(x, Record) and not isinstance(x, Table):
            stack.extend(t._value for t in x.fields.values() if isinstance(t, Thunk) and t._state == 2)
        elif isinstance(x, list) and not hasattr(x, "_source"):
            stack.extend(y for y in list.__iter__(x) if isinstance(y, (list, Record)))
    return False


class _Section:
    """The model's queries as one evaluation's section members (#398).

    A member read while it is being evaluated (by its own name, directly or through other queries) is Desktop's
    cyclic reference: RecordValue marks the slot while the member computes. The mark is checked before any cached
    value, so a member never reads a copy of itself. A finished member, such as a function value calling itself, is
    not a cycle.

    A member's M error is kept for the rest of the evaluation, as RecordInstruction.Force keeps a failure: a later
    read raises it again. The cyclic reference raised on entering a member in progress belongs to the reader, so it
    is never kept as that member's. Signals (a source, a script, a refusal) are not M errors and aren't kept.

    A refresh evaluates each table's partition on its own (``begin``), and a cycle depends on the path that met it.
    Failures, and values computed through a caught cycle, therefore last one evaluation. Other values are kept
    across the refresh's tables, as before."""

    def __init__(self) -> None:
        self.shared: dict[Any, Any] = {}
        self.begin()

    def begin(self) -> None:
        # a value holding delayed list items keeps what they computed in this evaluation, a caught cycle included:
        # the next table evaluates it again, as Desktop evaluates each partition on its own (#403, Opus's review)
        self.shared = {k: v for k, v in getattr(self, "shared", {}).items() if not _holds_delayed(v)}
        self.local: dict[Any, Any] = {}
        self.failed: dict[Any, MError] = {}
        self.running: set[str] = set()
        self.cycles = 0

    def member(self, key: Any, name: str, compute: Callable[[], Any]) -> Any:
        if name in self.running:
            self.cycles += 1
            raise MError("Expression.Error", CYCLIC_REFERENCE)
        for kept in (self.shared, self.local):
            if key in kept:
                return kept[key]
        if key in self.failed:
            raise self.failed[key]
        before = self.cycles
        self.running.add(name)
        try:
            value = compute()
        except MError as e:
            self.failed[key] = e
            raise
        finally:
            self.running.discard(name)
        (self.shared if self.cycles == before else self.local)[key] = value
        return value


def _append(tables: list[Any], name: str) -> Any:
    """A table's partitions, appended (column names must agree)."""
    if len(tables) == 1:
        return tables[0]
    for t in tables:
        if not isinstance(t, Table):
            raise MError("Expression.Error", f"A partition of '{name}' doesn't return a table.")
    first = tables[0]
    for t in tables[1:]:
        if sorted(t.columns) != sorted(first.columns):
            raise MError("Expression.Error", f"The partitions of '{name}' return different columns.")
    rows = [r for t in tables for r in ([r[t.columns.index(c)] for c in first.columns] for r in t.rows)]
    return Table(list(first.columns), rows, list(first.types))


def _stored(value: Any) -> Any:
    """A loaded value as the model's decoded data holds it: a datetime with its OLE serial."""
    if isinstance(value, dt.datetime) and not hasattr(value, "oa_serial"):
        from pbix_mcp.formats.vertipaq_decoder import _oa_date_to_python
        from pbix_mcp.m.library import datetime_to_ole
        return _oa_date_to_python(datetime_to_ole(value))
    return value


# --- what depends on what -------------------------------------------------------

def _stale_nodes(meta: "_Metadata", ctx: dict, refreshed: set[str],
                 seeds: Sequence[tuple[str, str]] = ()) -> list[tuple[str, str]]:
    """The calculated things a refresh must recompute: ("columns", table) for a table's calculated columns and
    ("table", name) for a calculated table, whenever what they read changed; and the ``seeds``, stale in
    themselves (a volatile function's answer changed)."""
    reads = _reads(meta, ctx)
    stale: list[tuple[str, str]] = list(dict.fromkeys(seeds))
    changed = set(refreshed) | {name for _, name in stale}
    grew = True
    while grew:
        grew = False
        for node, tables in reads.items():
            if node not in stale and tables & changed:
                stale.append(node)
                changed.add(node[1])
                grew = True
    return stale


def _reads(meta: "_Metadata", ctx: dict) -> dict[tuple[str, str], set[str]]:
    measures = ctx.get("measure_defs") or {}
    related = _related(ctx.get("relationships") or [])
    out: dict[tuple[str, str], set[str]] = {}
    for table in meta.tables_with_calculated_columns():
        exprs = [e for _, e, _ in meta.calculated_columns(table)]
        out[("columns", table)] = _closure(exprs, meta, measures, related) | {table}
    for table, expr in meta.calculated_tables.items():
        exprs = [expr] + [e for _, e, _ in meta.calculated_columns(table)]
        out[("table", table)] = _closure(exprs, meta, measures, related) - {table}
    return out


# DAX's functions whose answer changes with the clock: a calculation calling one is stale whenever it's read.
_VOLATILE = frozenset({"TODAY", "NOW", "UTCTODAY", "UTCNOW"})


def _volatile_nodes(meta: "_Metadata", ctx: dict) -> list[tuple[str, str]]:
    """The calculated nodes (as ``_reads`` keys them) whose own DAX, or a measure it names (and so on), calls a
    volatile function."""
    measures = ctx.get("measure_defs") or {}
    by_lower = {k.lower(): k for k in measures}
    memo: dict[str, bool] = {}

    def volatile(expr: str, seen: frozenset[str]) -> bool:
        _, brackets, calls = _scan(expr, meta.table_names)
        if calls & _VOLATILE:
            return True
        for b in brackets:
            m = by_lower.get(b.lower())
            if m is None or m in seen:
                continue
            if m not in memo:
                memo[m] = volatile(measures[m] or "", seen | {m})
            if memo[m]:
                return True
        return False

    out: list[tuple[str, str]] = []
    for table in meta.tables_with_calculated_columns():
        if any(volatile(e, frozenset()) for _, e, _ in meta.calculated_columns(table)):
            out.append(("columns", table))
    for table, expr in meta.calculated_tables.items():
        if volatile(expr, frozenset()) or any(volatile(e, frozenset()) for _, e, _ in meta.calculated_columns(table)):
            out.append(("table", table))
    return out


def _closure(exprs: list[str], meta: "_Metadata", measures: dict[str, str], related: dict[str, set[str]]) -> set[str]:
    """The tables some DAX reads: those it names, through the measures it names, and the many-side tables of
    those."""
    tables: set[str] = set()
    seen: set[str] = set()
    todo = list(exprs)
    by_lower = {k.lower(): k for k in measures}
    while todo:
        names, brackets = _dax_names(todo.pop(), meta.table_names)
        tables |= names
        for b in brackets:
            m = by_lower.get(b.lower())
            if m is not None and m not in seen:
                seen.add(m)
                todo.append(measures[m] or "")
    out = set(tables)
    for t in tables:
        out |= related.get(t, set())
    return out


def _related(relationships: list[dict]) -> dict[str, set[str]]:
    """Each one-side table's many-side tables: what a VALUES or ALL over the one side reads besides it (the
    blank row its unmatched keys add)."""
    out: dict[str, set[str]] = {}
    for r in relationships:
        many, one = r.get("FromTable"), r.get("ToTable")
        if many and one and (r.get("FromCardinality") or 2) == 2 and (r.get("ToCardinality") or 1) == 1:
            out.setdefault(one, set()).add(many)
    return out


def _ordered(nodes: list[tuple[str, str]], meta: "_Metadata", ctx: dict) -> list[tuple[str, str]]:
    """``nodes`` so that each comes after the stale nodes whose tables it reads; a cycle is refused."""
    reads = _reads(meta, ctx)
    by_table: dict[str, tuple[str, str]] = {n[1]: n for n in nodes}
    out: list[tuple[str, str]] = []

    def visit(node: tuple[str, str], path: tuple[tuple[str, str], ...]) -> None:
        if node in out:
            return
        if node in path:
            raise RefreshError(node[1], "calculated columns and tables depend on each other in a cycle")
        for t in sorted(reads.get(node, set())):
            dep = by_table.get(t)
            if dep is not None and dep != node:
                visit(dep, path + (node,))
        out.append(node)
    for n in nodes:
        visit(n, ())
    return out


def _dax_names(expression: str, known: set[str]) -> tuple[set[str], list[str]]:
    """The model tables a DAX expression names ('quoted', or a bare word not followed by "(") and the
    [bracketed] names in it, outside strings and comments. Table names compare without case, as DAX does."""
    found, brackets, _ = _scan(expression, known)
    return found, brackets


def _scan(expression: str, known: set[str]) -> tuple[set[str], list[str], set[str]]:
    """``_dax_names``'s two, and the functions the expression calls (a bare word followed by "("), upper-cased."""
    by_lower = {k.lower(): k for k in known}
    found: set[str] = set()
    brackets: list[str] = []
    calls: set[str] = set()
    i, n = 0, len(expression)
    while i < n:
        ch = expression[i]
        if ch == '"':
            i += 1
            while i < n:
                if expression[i] == '"':
                    if i + 1 < n and expression[i + 1] == '"':
                        i += 2
                        continue
                    break
                i += 1
            i += 1
        elif expression.startswith("//", i) or expression.startswith("--", i):
            while i < n and expression[i] != "\n":
                i += 1
        elif expression.startswith("/*", i):
            j = expression.find("*/", i + 2)
            i = n if j < 0 else j + 2
        elif ch in "'[":
            close = "'" if ch == "'" else "]"
            j = i + 1
            name = []
            while j < n:
                if expression[j] == close:
                    if j + 1 < n and expression[j + 1] == close:   # '' and ]] escape themselves
                        name.append(close)
                        j += 2
                        continue
                    break
                name.append(expression[j])
                j += 1
            text = "".join(name)
            if ch == "'":
                hit = by_lower.get(text.lower())
                if hit:
                    found.add(hit)
            else:
                brackets.append(text)
            i = j + 1
        elif ch.isalpha() or ch == "_":
            j = i
            while j < n and (expression[j].isalnum() or expression[j] in "_."):
                j += 1
            k = j
            while k < n and expression[k] in " \t\r\n":
                k += 1
            called = k < n and expression[k] == "("
            hit = by_lower.get(expression[i:j].lower())
            if hit and not called:
                found.add(hit)
            if called:
                calls.add(expression[i:j].upper())
            i = j
        else:
            i += 1
    return found, brackets, calls


def _dax_table_names(expression: str, known: set[str]) -> set[str]:
    return _dax_names(expression, known)[0]


# --- recomputing ---------------------------------------------------------------

def _data_part(name: str, table: dict, meta: "_Metadata") -> dict:
    """A table's data columns only (its stored calculated columns are about to be recomputed)."""
    cols = [n for n, _, _ in meta.data_columns(name)]
    idx = []
    for c in cols:
        if c not in table["columns"]:
            raise RefreshError(name, f"its data has no column {c!r}")
        idx.append(table["columns"].index(c))
    return {"columns": cols, "rows": [[r[i] for i in idx] for r in table["rows"]]}


def _with_calculated_columns(server: Any, name: str, base: dict, meta: "_Metadata", tables: dict,
                             ctx: dict) -> dict:
    """``base`` (a table's data columns) with its calculated columns recomputed and type-checked, in the column
    order the engine had."""
    specs = [{"column": c, "expression": e, "declared_type": _CALC_TYPE.get(t)}
             for c, e, t in meta.calculated_columns(name)]
    types = {n: t for n, _, t in meta.data_columns(name)}
    columns = [{"name": c, "data_type": _CALC_TYPE.get(types.get(c, 2), "String")} for c in base["columns"]]
    dict_rows = [dict(zip(base["columns"], r)) for r in base["rows"]]
    try:
        columns, dict_rows, _ = server._materialize_table_calc_columns(
            name, columns, dict_rows, specs, ctx["relationships"],
            lookup_provider=lambda t: tables.get(t), culture=ctx.get("culture"))
    except ValueError as e:
        raise RefreshError(name, f"a calculated column can't be recomputed: {e}") from None
    for c, _, amo in meta.calculated_columns(name):
        for r in dict_rows:
            r[c] = _typed(r.get(c), amo, name, c)
    return _in_order(name, {"columns": [c["name"] for c in columns],
                            "rows": [[r.get(c["name"]) for c in columns] for r in dict_rows]},
                     ctx["tables"].get(name), meta)


def _in_order(name: str, table: dict, before: Optional[dict], meta: "_Metadata") -> dict:
    """``table`` in the column order the engine had (or the model's), every column present."""
    order = list(before["columns"]) if before else []
    order += [c for c in meta.column_order(name) if c not in order]
    missing = [c for c in order if c not in table["columns"]]
    if missing:
        raise RefreshError(name, f"columns {missing} aren't produced by the refresh")
    idx = [table["columns"].index(c) for c in order]
    return {"columns": order, "rows": [[r[i] for i in idx] for r in table["rows"]]}


def _calculated_table(server: Any, name: str, meta: "_Metadata", tables: dict, ctx: dict) -> dict:
    """A calculated table from its own DAX expression and its calculated columns."""
    from pbix_mcp.dax.calc_tables import evaluate_calc_table_expression

    got, err = evaluate_calc_table_expression(
        meta.calculated_tables[name], tables, ctx.get("measure_defs") or {}, ctx["relationships"],
        culture=ctx.get("culture"), measure_tables=ctx.get("measure_tables"), model_columns=ctx.get("model_columns"))
    if err:
        raise RefreshError(name, f"its expression can't be recomputed: {err}")
    assert got is not None
    keys = {_column_key(c): i for i, c in enumerate(got["columns"])}
    own = meta.expression_columns(name)
    idx = []
    for col, source, _ in own:
        k = _column_key(source or col)
        if k not in keys:
            raise RefreshError(name, f"its expression doesn't produce the column {col!r}")
        idx.append(keys[k])
    rows = [[_typed(r[i], amo, name, col) for i, (col, _, amo) in zip(idx, own)] for r in got["rows"]]
    base = {"columns": [c for c, _, _ in own], "rows": rows}
    if meta.calculated_columns(name):
        return _with_calculated_columns(server, name, base, meta, tables, ctx)
    return _in_order(name, base, ctx["tables"].get(name), meta)


def _column_key(name: str) -> str:
    """A result column's name as a key: without a table prefix and brackets, ignoring case (as DAX does)."""
    n = name.strip()
    if n.endswith("]") and "[" in n:
        n = n[n.rindex("[") + 1:-1]
    return n.lower()


def _typed(value: Any, amo: int, table: str, column: str) -> Any:
    """A calculated value as its declared type stores it; another type is refused."""
    if value is None:
        return None
    if amo == 9:
        if isinstance(value, str):
            try:
                value = dt.datetime.fromisoformat(value)
            except ValueError:
                raise RefreshError(table, f"{column}: {value!r} isn't a date") from None
        if isinstance(value, dt.datetime):
            return _stored(value)
        if isinstance(value, dt.date):
            return _stored(dt.datetime(value.year, value.month, value.day))
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            from pbix_mcp.formats.vertipaq_decoder import _oa_date_to_python
            got = _oa_date_to_python(float(value))     # the engine's date arithmetic yields the OLE serial
            if isinstance(got, dt.datetime):
                return got
    elif amo == 6 and isinstance(value, (int, float)) and not isinstance(value, bool) and float(value).is_integer():
        return int(value)
    elif amo == 6 and isinstance(value, dt.datetime):
        # a date difference (BASEDATE - TODAY()) is a datetime in DAX; a whole number column holds its OLE serial
        from pbix_mcp.m.library import datetime_to_ole
        serial = datetime_to_ole(value)
        if float(serial).is_integer():
            return int(serial)
    elif amo in (8, 10) and isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    elif amo == 2 and isinstance(value, str):
        return value
    elif amo == 11 and isinstance(value, bool):
        return value
    raise RefreshError(table, f"{column}: a {type(value).__name__} value for a column of type "
                              f"{_CALC_TYPE.get(amo, amo)}")


# --- the model's metadata ------------------------------------------------------

def _counts_runes(work_dir: str) -> bool:
    """Whether the pbix's section document (its DataMashup's Section1.m) says ``[CountSupplementaryCodePoints = true]``
    (audit K2/K17): its queries then count text in runes, else in UTF-16 units. Whether Desktop's own refresh, which
    evaluates the model's partitions, carries the attribute over is not settled (hyp: taken as it does)."""
    from pbix_mcp import server
    from pbix_mcp.m.evaluate import section_counts_runes
    text = server._read_datamashup_m_code(work_dir)
    if text is None or text.startswith(("[No Section1.m found.", "[Could not parse inner DataMashup ZIP]")):
        return False
    return section_counts_runes(text) is True


class _Metadata:
    """What a refresh reads from the model's metadata."""

    def __init__(self, info: dict):
        from pbix_mcp.formats.abf_rebuild import read_metadata_sqlite
        from pbix_mcp.formats.datamodel_roundtrip import decompress_datamodel

        with open(os.path.join(info["work_dir"], "DataModel"), "rb") as f:
            meta = read_metadata_sqlite(decompress_datamodel(f.read()))
        tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        tmp.write(meta)
        tmp.close()
        try:
            conn = sqlite3.connect(tmp.name)
            try:
                self._read(conn)
            finally:
                conn.close()
        finally:
            os.unlink(tmp.name)
        self._work_dir = info["work_dir"]
        self._count_runes: Optional[bool] = None

    @property
    def count_runes(self) -> bool:
        """Section1's rune attribute, read when M is first evaluated: an invalid one fails that evaluation (an M
        error where it is caught), not what reads no M (review 2026-12-01, D-O1)."""
        if self._count_runes is None:
            self._count_runes = _counts_runes(self._work_dir)
        return self._count_runes

    def _read(self, conn: sqlite3.Connection) -> None:
        conn.row_factory = sqlite3.Row
        model = conn.execute("select * from Model").fetchone()
        keys = model.keys()
        options = json.loads(model["DataAccessOptions"]) if "DataAccessOptions" in keys and model["DataAccessOptions"] else {}
        # Absent, Analysis Services' default: an error cell fails its table.
        self.errors_as_null = bool(options.get("returnErrorValuesAsNull", False))
        # Ignore privacy levels: no formula firewall, so no static cycle check (#409)
        self.fast_combine = bool(options.get("fastCombine", False))
        # The culture M reads source text in (Desktop's "regional settings" for the file), else the model's.
        self.m_culture: str = ((model["SourceQueryCulture"] if "SourceQueryCulture" in keys else None)
                               or (model["Culture"] if "Culture" in keys else None) or "en-US")
        self.table_names = {r["Name"] for r in conn.execute("select Name from [Table]")}
        self.partition_m: dict[str, list[str]] = {}
        self.other_partitions: set[str] = set()
        self.calculated_tables: dict[str, str] = {}
        for r in conn.execute("select t.Name, p.Type, p.QueryDefinition from Partition p join [Table] t "
                              "on t.ID = p.TableID order by p.ID"):
            if r["Type"] == 4 and r["QueryDefinition"]:
                self.partition_m.setdefault(r["Name"], []).append(r["QueryDefinition"])
            elif r["Type"] == 2 and r["QueryDefinition"]:
                self.calculated_tables[r["Name"]] = r["QueryDefinition"]
            else:
                self.other_partitions.add(r["Name"])
        has_expressions = conn.execute("select 1 from sqlite_master where name = 'Expression'").fetchone()
        shared = {r["Name"]: [r["Expression"]] for r in conn.execute("select Name, Expression from Expression")
                  if r["Expression"]} if has_expressions else {}
        self.m: dict[str, list[str]] = {**shared, **self.partition_m}
        self._columns: dict[str, list[sqlite3.Row]] = {}
        for r in conn.execute("select t.Name as TableName, c.ExplicitName, c.InferredName, c.SourceColumn, c.Type, "
                              "c.ExplicitDataType, c.InferredDataType, c.Expression from [Column] c join [Table] t "
                              "on t.ID = c.TableID order by c.ID"):
            self._columns.setdefault(r["TableName"], []).append(r)

    def data_columns(self, table: str) -> list[tuple[str, str, int]]:
        """(model name, source column in the query, AMO data type) of each data column."""
        out = []
        for r in self._columns.get(table, []):
            if r["Type"] == 1:
                name = r["ExplicitName"] or r["InferredName"]
                out.append((name, r["SourceColumn"] or name, _data_type(r)))
        return out

    def expression_columns(self, table: str) -> list[tuple[str, str, int]]:
        """A calculated table's columns its expression produces: (name, source name, AMO data type)."""
        return [(r["ExplicitName"] or r["InferredName"], (r["SourceColumn"] or "").strip(), _data_type(r))
                for r in self._columns.get(table, []) if r["Type"] == 4]

    def calculated_columns(self, table: str) -> list[tuple[str, str, int]]:
        return [(r["ExplicitName"] or r["InferredName"], r["Expression"], _data_type(r))
                for r in self._columns.get(table, []) if r["Type"] == 2 and r["Expression"]]

    def tables_with_calculated_columns(self) -> list[str]:
        return [t for t in self._columns if t not in self.calculated_tables and self.calculated_columns(t)]

    def column_order(self, table: str) -> list[str]:
        return [r["ExplicitName"] or r["InferredName"] for r in self._columns.get(table, []) if r["Type"] in (1, 2, 4)]


def _data_type(column: sqlite3.Row) -> int:
    """A column's AMO data type: the declared one, or the inferred one when it is declared Automatic (1)."""
    return int(column["InferredDataType"] if column["ExplicitDataType"] == 1 else column["ExplicitDataType"])


def unchanged(alias: str, before: dict, names: Optional[Sequence[str]] = None) -> dict[str, bool]:
    """For a test: whether each table in ``before`` (an earlier context's tables) holds the same rows now,
    compared as multisets."""
    from collections import Counter

    from pbix_mcp import server
    now = server._get_dax_context(alias)["tables"]
    out = {}
    for t in names or before:
        a, b = before.get(t), now.get(t)
        if a is None or b is None or a["columns"] != b["columns"]:
            out[t] = False
            continue
        out[t] = Counter(map(_row_key, a["rows"])) == Counter(map(_row_key, b["rows"]))
    return out


def _row_key(row: list[Any]) -> tuple:
    out: list[Any] = []
    for v in row:
        if hasattr(v, "hour") and hasattr(v, "year"):
            out.append(("datetime", v.year, v.month, v.day, v.hour, v.minute, v.second, v.microsecond))
        elif isinstance(v, (int, float)) and not isinstance(v, bool):
            out.append(round(float(v), 9))
        else:
            out.append(v)
    return tuple(out)
