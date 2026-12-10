"""Evaluate an M expression or section document (the M language specification's
"Basic Concepts", "Values", "Operators", "Let", "Functions" and "Error Handling").

``let`` variables and record fields are computed on first use and kept, so an
unused step never runs and a step refers to itself only as an error. Names are
looked up in the innermost scope first, then the library, then ``resolve`` (the
other queries of a model or section). Function arguments are evaluated before
the call. What the library holds is ``library.LIBRARY``; a name outside it is an
``Expression.Error``, never a guess.
"""
from __future__ import annotations

import dataclasses
import datetime as dt
import math
import time
from typing import Any, Callable, Optional

from . import ast, ticks
from .check import compile_document
from .library import LIBRARY
from .values import EngineValue
from .values import (
    ANY,
    CellError,
    Delayed,
    ErrorRow,
    Function,
    LazyItems,
    MError,
    MType,
    Record,
    Refusal,  # noqa: E402  (#399: refusals aren't M errors)
    Table,
    Thunk,
    bare,
    force,
    kind_of,
)

Resolver = Callable[[str], Any]
_monotonic = time.monotonic          # the elapsed-time clock DateTime.LocalNow adds to the base (tests replace it)

RUNES_ATTRIBUTE = "CountSupplementaryCodePoints"


def runes_attribute(tree: ast.Section) -> Optional[bool]:
    """The section's ``[CountSupplementaryCodePoints = …]`` (K2): its first field of that name must be a literal; null
    or no such field says nothing (the host's default stands), a logical sets the mode, anything else fails the
    document (Power Query raises it as an engine error, not an M error)."""
    for f in (tree.attributes.fields if tree.attributes is not None else []):
        if f.name == RUNES_ATTRIBUTE:
            v = f.value
            if isinstance(v, ast.Literal) and v.kind == "null":
                return None
            if isinstance(v, ast.Literal) and v.kind == "logical":
                return bool(v.value)
            raise MError("Expression.Error", f"Module '{tree.name}' contains an invalid value for attribute "
                                             f"'{RUNES_ATTRIBUTE}'.")
    return None


def section_counts_runes(text: Optional[str]) -> Optional[bool]:
    """``runes_attribute`` of a section document given as text (a pbix's Section1.m), read from its header alone (the
    attributes, ``section`` and its name), so a member the parser can't read doesn't hide it. None: no section."""
    from .check import tokenize
    if not text:
        return None
    toks = tokenize(text)
    for i, t in enumerate(toks):
        if text[t.start:t.end] == "section":
            end = next((u.end for u in toks[i + 1:] if text[u.start:u.end] == ";"), None)
            if end is None:
                return None
            tree = compile_document(text[:end])
            return runes_attribute(tree) if isinstance(tree, ast.Section) else None
    return None


def evaluate(source: str | ast.Node, *, resolve: Optional[Resolver] = None, culture: str = "en-US",
             files: Optional[Callable[[str], bytes]] = None, web: Any = None,
             python: Optional[Callable[[str, dict[str, bytes]], dict[str, bytes]]] = None,
             now_utc: Optional[dt.datetime] = None, time_zone: Optional[dt.tzinfo] = None,
             throw_on_volatile_functions: bool = False, count_runes: bool = False,
             known: Optional[Callable[[str], bool]] = None, members: Optional[list[str]] = None) -> Any:
    """The value of an M expression. A section document evaluates to a record of its members. ``files`` reads a
    file File.Contents names (the caller's mapping; it raises sources.UnmappedSource for one it doesn't map); ``web``
    is the host Web.Contents asks (web.WebHost: the caller's allowlist; none: every URL is unmapped).
    ``python`` runs a Python.Execute script (python.Runner; without one the step raises python.ScriptNotRun).
    ``now_utc`` (an aware datetime; default the real clock) is the evaluation's fixed instant: FixedLocalNow is it,
    LocalNow it plus the time elapsed since; ``time_zone`` (default the machine's) is the engine's zone, which they
    and Date.From of a datetimezone read in (W6, W20-W23). ``throw_on_volatile_functions`` is the host's folding
    setting under which LocalNow and FixedLocalNow are errors (W24; a Desktop refresh leaves it off). ``known``
    (whether a name is one of the model's queries) checks a text source's free names before it runs, as a refresh of
    it as a query does (``check.compile_document``, #369). ``members`` names the section's members (the model's
    queries, in the section's order) for #shared and #sections (#378); each is read through ``resolve``."""
    tree = compile_document(source, known=known) if isinstance(source, str) else source
    ev = _Evaluator(resolve, culture, files=files, web=web, python=python, now_utc=now_utc, time_zone=time_zone,
                    throw_on_volatile_functions=throw_on_volatile_functions)
    ev.members = list(members or ())
    # Text counts UTF-16 units unless the document says [CountSupplementaryCodePoints = true] (rune mode; audit K2)
    ev.count_runes = count_runes
    if isinstance(tree, ast.Section):
        runes = runes_attribute(tree)
        if runes is not None:
            ev.count_runes = runes
    if isinstance(tree, ast.Section):
        scope = _Scope({}, None)
        for m in tree.members:
            scope.names[m.name] = ev.thunk(m.value, scope)
        ev.section_doc = (tree.name or "Section1", scope, [m.name for m in tree.members if m.shared])
        return Record(dict(scope.names))
    try:
        return ev.eval(tree, _Scope({}, None))
    except RecursionError:
        raise MError("Expression.Error", "Evaluation nested too deeply.") from None


def _can_throw(node: Any) -> bool:
    """Compiler.CanThrow: whether a list item is delayed (CreateElementClosure). A constant, a function, an identifier,
    a list (one with no range: ReducingVisitor makes a range list concatenations) or a record is made at once; ``=`` and ``<>`` over two of those too; anything else may fail, so it is run
    when read (#403)."""
    if isinstance(node, ast.ListExpr):              # one holding a range is `&` concatenations (ReducingVisitor)
        return any(isinstance(x, ast.Range) for x in node.items)
    if isinstance(node, (ast.Literal, ast.Function, ast.Identifier, ast.RecordExpr)):
        return False
    if isinstance(node, ast.Binary) and node.op in ("=", "<>"):
        return _can_throw(node.left) or _can_throw(node.right)
    return True


def _item(ev: "_Evaluator", node: Any, scope: "_Scope") -> Callable[[], Any]:
    return lambda: ev.eval(node, scope)


def force_table(table: Table, *, errors_as_null: bool) -> list[list[Any]]:
    """Every cell's value. A failed cell is null when ``errors_as_null`` (the model's
    returnErrorValuesAsNull), otherwise its error is raised."""
    out = []
    for row in table.rows:
        if isinstance(row, ErrorRow):              # a row that is an error (#370): each cell fails with it
            if not errors_as_null and len(row):    # no cell, nothing read: an empty row
                raise row.error
            out.append([None] * len(row))
            continue
        cells = []
        for cell in row:
            if isinstance(cell, CellError):
                if not errors_as_null:
                    raise cell.error
                cell = None
            cells.append(cell)
        out.append(cells)
    return out


class _Scope:
    __slots__ = ("names", "parent", "fields")

    def __init__(self, names: dict[str, Thunk], parent: Optional["_Scope"], fields: bool = False):
        self.names, self.parent = names, parent
        self.fields = fields          # a let's or a record's names: Power Query compiles a let to a record (MN1)

    def find(self, name: str) -> Optional[Thunk]:
        s: Optional[_Scope] = self
        while s is not None:
            if name in s.names:
                return s.names[name]
            s = s.parent
        return None


class _Evaluator:
    def __init__(self, resolve: Optional[Resolver], culture: str, files: Optional[Callable[[str], bytes]] = None,
                 web: Any = None, python: Optional[Callable[[str, dict[str, bytes]], dict[str, bytes]]] = None,
                 now_utc: Optional[dt.datetime] = None, time_zone: Optional[dt.tzinfo] = None,
                 throw_on_volatile_functions: bool = False):
        self.throw_on_volatile_functions = throw_on_volatile_functions
        self.resolve = resolve
        from . import cultures
        # .NET's culture names are case-insensitive: the default in its own spelling, as an argument is (review
        # 2026-12-01, D-N1)
        self.culture = cultures.canonical(culture) if isinstance(culture, str) else culture
        self.files = files
        self.web = web
        self.python = python
        if now_utc is None:
            now_utc = dt.datetime.now(dt.timezone.utc)
        elif now_utc.utcoffset() is None:
            raise ValueError("now_utc must be an aware datetime")
        self.now_utc = now_utc.astimezone(dt.timezone.utc)
        self.time_zone = time_zone
        self._started = _monotonic()

    def _local(self, utc: dt.datetime) -> dt.datetime:
        zoned = utc.astimezone(self.time_zone) if self.time_zone is not None else utc.astimezone()
        return zoned.replace(tzinfo=None)

    def _volatile(self) -> None:
        if self.throw_on_volatile_functions:              # W24
            raise MError("Expression.Error", "We don't support volatile functions in this context.")

    def fixed_local_now(self) -> "ticks.MDateTime":
        """W21: the evaluation's fixed instant, in the engine's zone."""
        self._volatile()
        return ticks.MDateTime.from_py(self._local(self.now_utc))

    def local_now(self) -> "ticks.MDateTime":
        """W20, W23: the clock read again at each call, started at the fixed instant."""
        self._volatile()
        return ticks.MDateTime.from_py(self._local(self.now_utc + dt.timedelta(seconds=_monotonic() - self._started)))

    def thunk(self, node: ast.Node, scope: _Scope) -> Thunk:
        return Thunk(lambda: self.eval(node, scope))

    def lookup(self, name: str, scope: _Scope, predefined: bool = False) -> Any:
        """``predefined``: a #-keyword (#date, #infinity, …), which Desktop reads as a literal at parse time
        (DocumentReader.ReadLiteralExpression, LiteralValue.TryGetPredefinedIdentifier), so no member or host name
        hides it (review of #105y)."""
        t = scope.find(name)
        if t is not None:
            return t.get()
        if not predefined and self.resolve is not None and name in getattr(self, "members", ()):
            return ticks.of_py(self.resolve(name))     # the section's own export binds before the library (#378)
        if name in LIBRARY:
            value = LIBRARY[name]
            if isinstance(value, EngineValue):        # a value read from the evaluation itself (Culture.Current)
                return value.of(self)
            if callable(value) and not isinstance(value, (Function, MType)):
                # a host-bound function is built once per host (Library.cs 1217, 1239), so it equals itself however
                # it's reached (FunctionValue.cs 149-156: equality is the function's identity)
                bound = self.__dict__.setdefault("_bound", {})
                if name not in bound:
                    from .metadata import document_function
                    bound[name] = document_function(value(self), name)    # documented as an export (MD29)
                return bound[name]
            return value
        if not predefined and self.resolve is not None:
            return ticks.of_py(self.resolve(name))     # a host's Python datetime is M's ticks (#407)
        raise MError("Expression.Error", f"The name '{name}' wasn't recognized.")

    def eval(self, node: ast.Node, scope: _Scope) -> Any:
        method = getattr(self, "_" + type(node).__name__, None)
        if method is None:
            raise MError("Expression.Error", f"{type(node).__name__} isn't evaluated yet.")
        return method(node, scope)

    # --- expressions --------------------------------------------------------

    def _Literal(self, n: ast.Literal, scope: _Scope) -> Any:
        if n.kind == "verbatim":
            raise MError("Expression.Error", "A verbatim literal can't be evaluated.")
        return n.value

    def _Identifier(self, n: ast.Identifier, scope: _Scope) -> Any:
        if n.predefined and n.name in ("#shared", "#sections"):     # ExportsExpression: the environment's record
            return self._exports(n.name)
        return self.lookup(n.name, _Scope({}, None) if n.predefined else scope, n.predefined)

    def _exports(self, name: str) -> Record:
        """#shared and #sections (#378), as Linker.Link makes them: lazy records, one object per evaluation.
        #sections is [Section1 = the section's members]; #shared is the section's members, then the library in
        Desktop's order (measured: ``_desktop_names.DESKTOP_ORDER``). A library name the evaluator lacks is refused
        when read, never guessed. A member named like a library export keeps the member's place, and reading it from
        #shared is "The export … was exported multiple times." (measured z378_members); the query's own free name
        still reaches the member."""
        made = self.__dict__.setdefault("_exports_made", {})
        if name in made:
            return made[name]

        doc = getattr(self, "section_doc", None)     # a section document evaluated itself: (name, scope, shared)

        def member(m: str) -> Thunk:
            def read() -> Any:
                if doc is not None:
                    return doc[1].names[m].get()
                if self.resolve is None:
                    raise MError("Expression.Error", f"The name '{m}' wasn't recognized.")
                return ticks.of_py(self.resolve(m))
            return Thunk(read)

        def library(lib: str) -> Thunk:
            def read() -> Any:
                if lib not in LIBRARY:
                    raise Refusal("Expression.Error", f"{lib} isn't supported yet.")
                return self.lookup(lib, _Scope({}, None))
            return Thunk(read)

        if doc is not None:     # #sections holds every member, #shared the shared ones (the M specification)
            section = {m: member(m) for m in doc[1].names}
            shared = {m: section[m] for m in doc[2]}
        else:
            section = {m: member(m) for m in getattr(self, "members", ())}
            shared = section
        if name == "#sections":     # keyed by the section's name (Linker.SectionRecordValue)
            out = Record({(doc[0] if doc is not None else "Section1"): Thunk.of(Record(section))})
        else:
            from ._desktop_names import DESKTOP_ORDER

            def twice(name: str) -> Thunk:          # SharedRecordValue: a name exported twice (index -1)
                def read() -> Any:
                    raise MError("Expression.Error", f"The export {name} was exported multiple times.", None)
                return Thunk(read)
            fields = dict(shared)
            for lib in DESKTOP_ORDER:
                if lib in fields:                   # a member named like a library export keeps its place
                    fields[lib] = twice(lib)
                else:
                    fields[lib] = library(lib)
            out = Record(fields)
        made[name] = out
        return out

    def _SectionAccess(self, n: ast.SectionAccess, scope: _Scope) -> Any:
        if self.resolve is None:
            raise MError("Expression.Error", f"The name '{n.section}!{n.member}' wasn't recognized.")
        return ticks.of_py(self.resolve(n.member))

    def _ListExpr(self, n: ast.ListExpr, scope: _Scope) -> list:
        out: list = []
        delayed = False
        for item in n.items:
            if isinstance(item, ast.Range):
                first, last = self.eval(item.first, scope), self.eval(item.last, scope)
                if not (_is_whole(first) and _is_whole(last)):
                    raise MError("Expression.Error", "A list range needs whole numbers.")
                out.extend(range(int(first), int(last) + 1))
            elif _can_throw(item):                      # delayed: run when read (CompileList, #403)
                out.append(Delayed(_item(self, item, scope)))
                delayed = True
            else:
                try:
                    out.append(self.eval(item, scope))
                except MError as e:
                    out.append(CellError(e))
        return LazyItems(out) if delayed else out

    def _RecordExpr(self, n: ast.RecordExpr, scope: _Scope) -> Record:
        inner = _Scope({}, scope, True)
        for f in n.fields:
            if f.name in inner.names:
                raise MError("Expression.Error", f"The field '{f.name}' already exists in the record.")
            inner.names[f.name] = self.thunk(f.value, inner)
        return Record(dict(inner.names))

    def _FieldAccess(self, n: ast.FieldAccess, scope: _Scope) -> Any:
        target = self.lookup("_", scope) if n.target is None else self.eval(n.target, scope)
        if isinstance(target, Record):
            if n.optional and n.name not in target:
                return None
            return target.get_keep(n.name)                           # the field's object (MD24)
        if isinstance(target, Table):
            if n.optional and n.name not in target.columns:
                return None
            i = target.index(n.name)
            from .list_types import ColumnList
            return ColumnList([row[i] for row in target.rows], target.types[i])   # TY5
        raise MError("Expression.Error", f"Can't access field '{n.name}' of a {kind_of(target)} value.")

    def _FieldProjection(self, n: ast.FieldProjection, scope: _Scope) -> Any:
        target = self.lookup("_", scope) if n.target is None else self.eval(n.target, scope)
        if isinstance(target, Record):
            fields = {}
            for x in n.names:
                if x in target:
                    fields[x] = target.fields[x]
                elif n.optional:
                    fields[x] = Thunk.of(None)
                else:
                    raise MError("Expression.Error", f"The field '{x}' of the record wasn't found.")
            return Record(fields)
        if isinstance(target, Table):
            cols: list[Optional[int]] = []
            for x in n.names:
                if x in target.columns or not n.optional:
                    cols.append(target.index(x))
                else:
                    cols.append(None)
            rows = [[None if i is None else row[i] for i in cols] for row in target.rows]
            types = [ANY if i is None else target.types[i] for i in cols]
            return Table(list(n.names), rows, types)
        raise MError("Expression.Error", f"Can't project the fields of a {kind_of(target)} value.")

    def _ItemAccess(self, n: ast.ItemAccess, scope: _Scope) -> Any:
        from .dates import _KIND_NAME, _int32, cast_error
        target, index = self.eval(n.target, scope), self.eval(n.index, scope)
        if not (_is_number(index) or isinstance(index, Record)):      # M50: checked first, even with ?
            raise MError("Expression.Error", f"We cannot apply an index of type {_KIND_NAME[kind_of(index)]}.",
                         Record.of({"Value": target, "Index": index}))   # ElementAccessIndexTypeMismatch
        if not isinstance(target, Table):
            if bare(target) is None and n.optional:                    # M51: null{i}? is null
                return None
            if not isinstance(target, list):                           # M54
                raise cast_error(target, "List")
            i = _int32(index)                                          # M52: a record is a cast error
            if i < 0:
                raise MError("Expression.Error", "The index cannot be negative.",
                             Record.of({"Value": target, "Index": index}))
            from .covid_lists import MISSING, element
            hit = element(target, i)                                   # M53, M19: read up to item i only
            if hit is not MISSING:
                return hit
        elif isinstance(index, Record):
            keys = [(target.index(k), index[k]) for k in index.fields]
            where = Record.of({"Key": index, "Table": target})
            match = None
            for row in target.rows:                                    # SelectRows(key).Take(2): no further
                if all(_equal(force(row[i]), v) for i, v in keys):
                    if match is None and isinstance(row, ErrorRow):   # the first match's value is read before
                        raise row.error                    # a second is looked for (``TV`` 613-627; D-N3)
                    if match is not None:
                        raise MError("Expression.Error", "The key matched more than one row in the table.", where)
                    match = row
            if match is not None:
                return _row_record(target, match)
            if n.optional:
                return None
            raise MError("Expression.Error", "The key didn't match any rows in the table.", where)
        else:
            i = _int32(index)                                          # TableValue: AsInteger32, negative even with ?
            if i < 0:
                raise MError("Expression.Error", "The index cannot be negative.",
                             Record.of({"Value": target, "Index": i}))
            if i < len(target.rows):
                return _row_record(target, target.rows[i])
        if n.optional:
            return None
        raise MError("Expression.Error", "There weren't enough elements in the enumeration to complete the operation.",
                     target)                                           # InsufficientElements(list)

    def _Invoke(self, n: ast.Invoke, scope: _Scope) -> Any:
        fn = self.eval(n.function, scope)
        if not isinstance(fn, Function):
            raise MError("Expression.Error", f"A {kind_of(fn)} value can't be invoked.")
        return fn.invoke([self.eval(a, scope) for a in n.arguments])

    def _Unary(self, n: ast.Unary, scope: _Scope) -> Any:
        v = self.eval(n.operand, scope)
        b = bare(v)                                       # IsNull, AsBoolean (MD2, MD3)
        if n.op == "not":
            if b is None or isinstance(b, bool):
                return None if b is None else not b       # the plain true/false (MD22)
        elif b is None:
            return None                                   # every operator on null answers the plain null (MD2)
        elif _is_number(v):
            if n.op == "-":
                return -v                                 # builds a plain number (MD26)
            from .metadata import subtract
            return subtract(v)                            # Identity: metadata dropped, the ascribed type kept (MD26)
        elif kind_of(b) == "duration":                    # TK21: Negate (MinValue fails); Identity drops the metadata
            return ticks.negate(b) if n.op == "-" else ticks.MDuration(b.ticks)
        raise MError("Expression.Error", f"The operator {n.op} can't be applied to a {kind_of(v)} value.")

    def _Binary(self, n: ast.Binary, scope: _Scope) -> Any:
        op = n.op
        if op in ("and", "or"):
            from .dates import cast_error
            left = bare(self.eval(n.left, scope))               # AsNullableBool: a carrier read plain (MD22)
            if left is not None and not isinstance(left, bool):
                raise cast_error(left, "Logical")                 # BinaryOperator.AsNullableBool
            if op == "and" and left is False or op == "or" and left is True:
                return left                                       # the plain false/true, left's metadata dropped
            right = self.eval(n.right, scope)  # type: ignore[arg-type]
            rb = bare(right)
            if rb is not None and not isinstance(rb, bool):
                raise cast_error(right, "Logical")
            if left is None:
                return None if rb is None or rb is (op == "and") else rb   # And(null, b): plain false or null
            return None if rb is None else right                  # b's own object, its metadata kept (MD22)
        if op == "??":
            left = self.eval(n.left, scope)
            # an annotated null counts as null; a non-null left is returned as itself (MD23)
            return self.eval(n.right, scope) if bare(left) is None else left  # type: ignore[arg-type]
        if op == "meta":
            value = self.eval(n.left, scope)   # x first, then r (MD16)
            meta = self.eval(n.right, scope)  # type: ignore[arg-type]
            from .metadata import add_meta
            return add_meta(value, meta)
        left = self.eval(n.left, scope)
        if op in ("as", "is"):
            t = self.type_value(n.right, scope)  # type: ignore[arg-type]
            ok = _conforms(left, t)
            if op == "is":
                return ok
            if not ok:                           # `as` is Value.As: value.As(type) (TypeRemovalVisitor, #393)
                from .helpers2 import cast_type_mismatch
                raise cast_type_mismatch(left, t)
            return left                        # x itself, its metadata kept (MD23)
        right = self.eval(n.right, scope)  # type: ignore[arg-type]
        return _binary(op, left, right)

    def _Let(self, n: ast.Let, scope: _Scope) -> Any:
        inner = _Scope({}, scope, True)
        for b in n.bindings:
            inner.names[b.name] = self.thunk(b.value, inner)
        return self.eval(n.body, inner)

    def _If(self, n: ast.If, scope: _Scope) -> Any:
        cond = bare(self.eval(n.condition, scope))       # AsBoolean (MD22)
        if not isinstance(cond, bool):
            raise MError("Expression.Error", f"An if condition must be logical, not {kind_of(cond)}.")
        return self.eval(n.then if cond else n.otherwise, scope)

    def _Function(self, n: ast.Function, scope: _Scope) -> Function:
        params = n.parameters
        required = sum(1 for p in params if not p.optional)
        types = [None if p.type is None else self.type_value(p.type, scope) for p in params]
        returns = None if n.return_type is None else self.type_value(n.return_type, scope)

        # TypeRemovalVisitor.VisitFunction (#393, J13): a typed function runs untyped, invoked with Value.As(x, T) per
        # typed parameter (`nullable T` past Min), evaluated first to last before the body, its result `as R`
        checks = [None if t is None else (t.with_nullable() if p.optional else t) for p, t in zip(params, types)]

        def call(*args: Any) -> Any:
            from .helpers2 import cast_type_mismatch
            names = {}
            for i, p in enumerate(params):
                value = args[i] if i < len(args) else None
                t = checks[i]
                if t is not None and not _conforms(value, t):
                    raise cast_type_mismatch(value, t)
                names[p.name] = Thunk.of(value)
            result = self.eval(n.body, _Scope(names, scope))
            if returns is not None and not _conforms(result, returns):
                raise cast_type_mismatch(result, returns)
            return result
        fn = Function("each" if n.each_ else "function", call, required, len(params), node=n, returns=returns,
                      closure=(self, scope))
        from .records_types import own_function_type
        if returns is None and all(t is None for t in types):
            # RT14: an untyped function's type is compiled once per function expression (Compiler.CompileFunction)
            # and every closure of it shares that object
            own = n.__dict__.get("_own_function_type")
            if own is None:
                own = own_function_type(params, types, None)
                n.__dict__["_own_function_type"] = own
            fn._own_type = own
        else:                                            # Value.ReplaceType's rewrite: its type expression per call
            fn._own_type = own_function_type(params, types, returns)
        # A query rewrite's part of the body as a function in the same scope (a filter split around a join, J25).
        fn.rebody = lambda body: self._Function(dataclasses.replace(n, body=body), scope)  # type: ignore[attr-defined]
        return fn

    def _Const(self, n: Any, scope: _Scope) -> Any:
        return n.value                                 # a normalizer's constant (normalize.Const)

    def _ErrorRaise(self, n: ast.ErrorRaise, scope: _Scope) -> Any:
        v = self.eval(n.value, scope)
        if isinstance(v, str):
            raise MError("Expression.Error", v)
        if isinstance(v, Record):
            get = lambda k: v[k] if k in v else None  # noqa: E731
            message = get("Message")
            if "Message.Format" in v:
                message = _format_message(get("Message.Format"), get("Message.Parameters"))
            raise MError(get("Reason"), message, get("Detail"))
        raise MError("Expression.Error", f"An error needs a text or record, not {kind_of(v)}.")

    def _Try(self, n: ast.Try, scope: _Scope) -> Any:
        try:
            value = self.eval(n.protected, scope)
        except MError as e:
            error = Record.of({"Reason": e.reason, "Message": e.message, "Detail": e.detail,
                               "Message.Format": None, "Message.Parameters": None, "ErrorCode": None})
            if n.otherwise is not None:
                return self.eval(n.otherwise, scope)
            if n.catch is not None:
                handler = self._Function(n.catch, scope)
                return handler.invoke([error] if n.catch.parameters else [])
            return Record.of({"HasError": True, "Error": error})
        if n.otherwise is not None or n.catch is not None:
            return value
        return Record.of({"HasError": False, "Value": value})

    def _TypeExpr(self, n: ast.TypeExpr, scope: _Scope) -> MType:
        return self.type_value(n.type, scope)

    def _NotImplementedExpr(self, n: ast.NotImplementedExpr, scope: _Scope) -> Any:
        raise MError("Expression.Error", "Not implemented.")

    # --- types --------------------------------------------------------------

    def type_value(self, t: ast.Node, scope: _Scope) -> MType:
        if isinstance(t, ast.PrimitiveType):
            return MType(t.name, t.name in ("any", "null"))
        if isinstance(t, ast.NullableType):
            return self.type_value(t.inner, scope).with_nullable()
        if isinstance(t, ast.RecordType):
            if t.open and not t.fields:
                return MType("record")         # `type [...]` is `type record` (RecordTypeValue.New: the Any static)
            return MType("record", fields=self.field_types(t, scope), open=t.open,
                         optional=tuple(f.name for f in t.fields if f.optional))
        if isinstance(t, ast.ListType):
            from .list_types import new_list_type
            return new_list_type(self.type_value(t.item, scope))   # TY12: a new list type, `{any}` is `type list`
        if isinstance(t, ast.FunctionType):
            # its parameters, so Value.ReplaceType can count them (HX39); `type function` alone has none (abstract);
            # FunctionTypeValue.New makes the optional ones nullable (RT12)
            from .records_types import function_type
            params = tuple((p.name, ANY if p.type is None else self.type_value(p.type, scope)) for p in t.parameters)
            return function_type(params, sum(1 for p in t.parameters if not p.optional),
                                 self.type_value(t.return_type, scope))
        if isinstance(t, ast.TableType):
            row = self.type_value(t.row, scope) if isinstance(t.row, ast.RecordType) else self.eval(t.row, scope)
            if not isinstance(row, MType) or row.kind != "record":
                raise MError("Expression.Error", "A table type needs a record type for its row.")
            return MType("table", fields=row.fields)
        if isinstance(t, ast.ExprType):
            v = self.eval(t.expr, scope)
            if not isinstance(v, MType):
                raise MError("Expression.Error", f"A {kind_of(v)} value isn't a type.")
            return v
        raise MError("Expression.Error", f"{type(t).__name__} isn't a type.")

    def field_types(self, t: ast.RecordType, scope: _Scope) -> tuple[tuple[str, MType], ...]:
        return tuple((f.name, ANY if f.type is None else self.type_value(f.type, scope)) for f in t.fields)


# --- helpers -------------------------------------------------------------------

def _format_message(fmt: Any, params: Any) -> Any:
    """Message.Format's #{n} placeholders filled from Message.Parameters (the specification's error records)."""
    if fmt is None:
        return None
    if not isinstance(fmt, str) or not (params is None or isinstance(params, list)):
        raise MError("Expression.Error", "Message.Format needs text and Message.Parameters a list.")
    out = fmt
    for i, p in enumerate(params or []):
        p = force(p)
        if not isinstance(p, (str, int, float)) or isinstance(p, bool):
            raise Refusal("Expression.Error", f"A {kind_of(p)} message parameter isn't supported yet.")
        out = out.replace("#{" + str(i) + "}", p if isinstance(p, str) else str(p))
    return out


def _row_record(table: Table, row: list[Any]) -> Record:
    if isinstance(row, ErrorRow):                  # a row that is an error (#370): reading it fails
        raise row.error
    fields = {}
    for name, cell in zip(table.columns, row):
        if isinstance(cell, CellError):
            fields[name] = Thunk(_raiser(cell.error))
        else:
            fields[name] = Thunk.of(cell)
    return Record(fields)


def _raiser(error: MError) -> Callable[[], Any]:
    def raise_it() -> Any:
        raise error
    return raise_it


def _is_number(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _is_whole(v: Any) -> bool:
    return _is_number(v) and float(v).is_integer()


def _equal(a: Any, b: Any) -> bool:
    if _is_number(a) and _is_number(b):
        return bool(a == b)
    ka, kb = kind_of(a), kind_of(b)
    if ka != kb:
        return False
    if ka == "list":
        return len(a) == len(b) and all(_equal(force(x), force(y)) for x, y in zip(a, b))
    if ka == "type":
        from .helpers import type_equal
        return type_equal(a, b)                       # by identity (HL6)
    if ka == "record":
        return set(a.fields) == set(b.fields) and all(_equal(a[k], b[k]) for k in a.fields)
    if ka == "table":
        # Same column names in any order, and the same rows in order (the specification's table equality).
        if sorted(a.columns) != sorted(b.columns) or len(a.rows) != len(b.rows):
            return False
        order = [b.columns.index(c) for c in a.columns]
        return all(_equal(force(x), force(rb[j])) for ra, rb in zip(a.rows, b.rows) for x, j in zip(ra, order))
    return bool(a == b)


_ORDERED = ("number", "text", "date", "datetime", "datetimezone", "time", "duration", "logical", "binary")
_ARITHMETIC = ("null", "number", "date", "datetime", "datetimezone", "time", "duration")


_STRUCTURES = ("list", "record", "table", "function", "type")


def _mismatch(op: str, left: Any, right: Any) -> MError:
    """ValueException.BinaryOperatorTypeMismatch: the operator and both kinds, detail [Operator, Left, Right]; + of
    two lists, records or tables suggests &."""
    from .dates import _KIND_NAME
    kl, kr = kind_of(left), kind_of(right)
    text = f"We cannot apply operator {op} to types {_KIND_NAME[kl]} and {_KIND_NAME[kr]}."
    if op == "+" and kl == kr and kl in ("list", "record", "table"):
        text = text[:-1] + " - consider using operator &."
    return MError("Expression.Error", text, Record.of({"Operator": op, "Left": left, "Right": right}))


def _compare_mismatch(op: str, left: Any, right: Any) -> MError:
    """Which comparison fails, and how Power Query names it: a structure on the left raises its own operator
    (StructureValue.NullableX); null on the left asks the right with the operands swapped (NullValue); a primitive
    on the left asks the right to compare with it (PrimitiveValue: x > y is y.LessThan(x)), and the strict
    comparer names the kinds' mismatch as < from the right (_ValueComparer.CompareKinds, StructureValue.CompareTo)."""
    swapped = {"<": ">", ">": "<", "<=": ">=", ">=": "<="}[op]
    if kind_of(left) in _STRUCTURES:
        return _mismatch(op, left, right)
    if left is None:
        return _mismatch(swapped, right, None)
    return _mismatch("<", right, left)


def _binary(op: str, left: Any, right: Any) -> Any:
    left, right = bare(left), bare(right)          # operators read IsNull and AsBoolean; they build plain values (MD26)
    if op == "=":
        return _equal(left, right)
    if op == "<>":
        return not _equal(left, right)
    kl, kr = kind_of(left), kind_of(right)
    if op in ("<", ">", "<=", ">="):
        if not (kl in _ORDERED + ("null",) and kr in _ORDERED + ("null",)) or "null" not in (kl, kr) and kl != kr:
            raise _compare_mismatch(op, left, right)
        if left is None or right is None:
            return None
        return {"<": left < right, ">": left > right, "<=": left <= right, ">=": left >= right}[op]
    if left is None or right is None:
        other = kr if left is None else kl
        allowed = ("null", "text", "date", "time") if op == "&" else _ARITHMETIC
        if other not in allowed:
            raise _mismatch(op, right, left) if left is None else _mismatch(op, left, right)   # null op x is x op null
        return None
    if op == "&":
        if kl == kr == "text":
            from .text import join_text
            return join_text(left, right)                  # UTF-16 String + String (TextValue.cs 108-117)
        if kl == kr == "list":
            from .list_types import CombinedList
            return CombinedList(left + right, (left, right))   # TY11: typed by the union of the item types
        if kl == kr == "record":
            return Record({**left.fields, **right.fields})
        if kl == "date" and kr == "time":                # TK22: both orders; 24:00 is the next day
            return ticks.date_and_time(left, right)
        if kl == "time" and kr == "date":
            return ticks.date_and_time(right, left)
        raise _mismatch("&", left, right)
    if kl == kr == "number":
        if op in ("+", "-", "*"):                      # N7: the doubles' result; a decimal operand gives its double
            r = left + right if op == "+" else left - right if op == "-" else left * right
            if type(r) is int and abs(r) > 2 ** 53:    # past 2^53 the exact int isn't the doubles' result
                a, b = float(left), float(right)
                r = a + b if op == "+" else a - b if op == "-" else a * b
            return r
        if op == "/":
            if right == 0:   # IEEE 754, as the specification's division table
                if left == 0 or math.isnan(left):
                    return float("nan")
                return math.copysign(float("inf"), left) * math.copysign(1.0, right)
            return left / right
    if op in ("+", "-") and kr == "duration" and kl in ("date", "datetime", "datetimezone", "time", "duration"):
        return add_duration(left, right if op == "+" else ticks.negate(right))   # x - d is x + Negate(d) (TK14)
    if op == "+" and kl == "duration" and kr in ("date", "datetime", "datetimezone", "time"):
        return add_duration(right, left)               # duration + x is x moved
    if op == "-" and kl == kr and kl in ("datetime", "datetimezone"):
        return ticks.MDuration((left.utc_ticks - right.utc_ticks) if kl == "datetimezone" else left.ticks - right.ticks)
    if op == "-" and kl == kr == "date":
        return ticks.MDuration((left.toordinal() - right.toordinal()) * ticks.TICKS_PER_DAY)
    if op == "-" and kl == kr == "time":               # TK15: the C# remainder of the difference, never wrapped
        return ticks.time_sub(left, right)
    if kl == "duration" and kr == "number" and op in ("*", "/"):    # TK20: truncated, checked
        return ticks.duration_mul(left, right) if op == "*" else ticks.duration_div(left, right)
    if kl == "number" and kr == "duration" and op == "*":
        return ticks.duration_mul(right, left)
    if kl == kr == "duration" and op == "/":
        return ticks.duration_ratio(left, right)
    if op == "-" and kl == "date":                     # W29
        from .dates import _KIND_NAME
        raise MError("Expression.Error", f"We cannot apply operator - to types Date and {_KIND_NAME[kr]}.",
                     Record.of({"Operator": "-", "Left": left, "Right": right}))
    raise _mismatch(op, left, right)


def add_duration(left: Any, d: "ticks.MDuration") -> Any:
    """``left + d`` as Power Query's values add a duration (TK14, TK16-TK19): each kind's range error; a time wraps
    around midnight; a date floors to its day."""
    left = bare(left)
    kind = kind_of(left)
    if kind == "duration":
        return ticks.duration_add(left, d)
    if kind == "time":
        return ticks.time_add(left, d)
    if kind == "date":
        return ticks.date_add(left, d)
    if kind == "datetimezone":
        return ticks.datetimezone_add(left, d)
    return ticks.datetime_add(left, d)


def _conforms(value: Any, t: MType) -> bool:
    value = bare(value)                            # Is(T) reads IsNull and the kind (MD23)
    if value is None:
        return t.nullable or t.kind in ("any", "null")
    if t.kind == "any":
        return True
    if t.kind == "anynonnull":
        return True
    return kind_of(value) == t.kind
