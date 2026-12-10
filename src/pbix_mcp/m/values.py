"""M values as the evaluator holds them.

null is ``None``, logical ``bool``, number ``int``/``float``, text ``str``,
binary ``bytes``, date/datetime/time/duration the ``datetime`` module's types.
Lists are Python lists; records, tables, types and functions are the classes
below. An error is the ``MError`` exception; a table cell whose value failed
holds a ``CellError`` until something reads it (the specification's "Error
handling": a failed cell doesn't stop its row from existing).
"""
from __future__ import annotations

import datetime as dt
import sys
from dataclasses import dataclass, field, replace
from decimal import Decimal
from typing import Any, Callable, Optional

from .ticks import MDateTime, MDateTimeZone, MDuration, MTime, _Ticks


class MError(Exception):
    """An M error value: ``[Reason, Message, Detail]``."""

    def __init__(self, reason: Optional[str], message: Optional[str], detail: Any = None):
        super().__init__(f"[{reason}] {message}")
        self.reason, self.message, self.detail = reason, message, detail


class Refusal(Exception):
    """What the fork hasn't ported, refused by name and never guessed (pivot-studio #399). Deliberately not an MError:
    no ``try``, Table.ReplaceErrorValues, row-error step or ``errors_as_null`` load absorbs it, so a refusal never
    becomes a made-up value (ADR-0007: unsupported always visible). A refresh refuses the table and keeps its data, as
    for ``SourceUnsupported``; a preview says the step is refused. Its fields read as an MError's."""

    def __init__(self, reason: Optional[str], message: Optional[str], detail: Any = None):
        super().__init__(f"[{reason}] {message}")
        self.reason, self.message, self.detail = reason, message, detail


def refused(error: MError) -> Refusal:
    """A module's error helper's MError as a refusal, its reason, message and detail kept."""
    return Refusal(error.reason, error.message, error.detail)


# A value read while it is computed: RecordInstruction.Force and RecordValue's recursion guard, the linker's
# exports and the firewall's cyclic partition all say this (ValueException_CyclicReference; #398)
CYCLIC_REFERENCE = "A cyclic reference was encountered during evaluation."


class EngineFailure(Exception):
    """A .NET exception escaping Power Query's engine (not an M error): Desktop's whole refresh fails with its message
    (pivot-studio #396: FirstN's accumulator with a negative count). Deliberately not an MError: no ``try`` absorbs it."""

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


@dataclass(frozen=True)
class CellError:
    """A list item or table cell whose value is an error: raised when it is read."""
    error: MError


class ErrorRow(list):
    """A table row that is itself an error (Table.FromList's row with too many values, #370): reading the row --
    row access, a row-wise function, the load -- raises ``error``. Each cell holds the error too, so reading one
    cell fails as it does on Desktop."""

    def __init__(self, error: "MError", width: int):
        super().__init__([CellError(error)] * width)
        self.error = error


class ReadErrorRow(ErrorRow):
    """A row whose reading itself fails (the enumerator's current row can't be made: a LeftOuter nested join's key
    cell error, audit J7), as against a row whose value is an error: a consumer catching a row's error
    (Table.RemoveRowsWithErrors, Table.SelectRowsWithErrors) lets it through."""


class ExtraValuesRow(ErrorRow):
    """Table.FromList's row with more values than columns (#370; measured 2026-12-01, #105d): enumerated as a row
    (row access, a row-wise step, Table.Buffer) it is the error; read cell by cell, as the load's reader and a
    projection that drops a column read it, it is its first values: neither reads past the last column, where the
    extra-values check sits."""

    def __init__(self, error: "MError", values: list, source: Optional[list] = None, width: Optional[int] = None):
        super().__init__(error, len(values))
        self.values = values
        # per value, the Table.FromList column it reads (None: a MissingField.UseNull null column added above it),
        # and how many columns Table.FromList declared: a projection keeping them all still meets the check
        self.source = list(range(len(values))) if source is None else source
        self.width = len(values) if width is None else width


def project_row(row: Any, idx: list) -> list:
    """``row`` projected to the source columns ``idx`` (None: a missing column, null). Over an ``ExtraValuesRow``
    a projection that drops a column reads through a narrower selection, which never checks the extra values: a
    plain row; one keeping every column (a reorder) still meets the check. A missing column (MissingField.UseNull)
    is a null column added first, then selected with the rest (``TV`` 660-663): it narrows nothing below, so only the
    source columns kept count (``AddColumnsQuery.SelectColumns``; review 2026-12-01, A-S3): a later projection
    dropping only such a null column keeps every source column, so the check is still met (R10-N2)."""
    if isinstance(row, ExtraValuesRow):
        values = [None if i is None else row.values[i] for i in idx]
        source = [None if i is None else row.source[i] for i in idx]
        kept = {s for s in source if s is not None}
        return values if len(kept) < row.width else ExtraValuesRow(row.error, values, source, row.width)
    return keep_row(row, [None if i is None else row[i] for i in idx])


def row_error(row: Any) -> Optional["MError"]:
    """The error a row is, or None."""
    return row.error if isinstance(row, ErrorRow) else None


def keep_row(row: Any, cells: list[Any]) -> list[Any]:
    """``cells``, a row derived from ``row`` (a projection, an added cell): an error row stays an error row; a row
    whose read fails (``ReadErrorRow``) stays one: the step's own enumeration fails at that row, when it is read,
    not when the step is made (J7, ``INJ`` 64-68; review 2026-12-01, A-O2)."""
    if isinstance(row, ReadErrorRow):
        return ReadErrorRow(row.error, len(cells))
    return ErrorRow(row.error, len(cells)) if isinstance(row, ErrorRow) else cells


class Delayed:
    """A list item Desktop delays (pivot-studio #403): Compiler.CompileList wraps each item ``CanThrow`` holds in a
    closure, and ListInstruction's RuntimeListValue runs it when the item is first read (Force, LI4-LI6). Read again
    while it runs, it is a cyclic reference, and that error is left in the slot; the run's own value then replaces it,
    while the run's own M error leaves a slot already holding one as it is (``ExceptionFunctionValue``), so a later
    read raises the first. Any other exception (a refusal, #399) restores the closure: each read runs it again.
    It lives only in a ``LazyItems``' storage, whose reads settle it; ``force`` and ``force_keep`` run one
    passed on as a reference (``list_slices._refs``)."""

    __slots__ = ("_compute", "_state", "_value", "_error")

    def __init__(self, compute: Callable[[], Any]):
        self._compute: Any = compute
        self._state = 0        # 0 not run, 1 running, 2 done
        self._value: Any = None
        self._error: Optional[MError] = None

    @property
    def done(self) -> bool:
        return self._state == 2

    def get(self) -> Any:
        if self._state == 1:
            e = MError("Expression.Error", CYCLIC_REFERENCE)
            if self._error is None:
                self._error = e                     # the ExceptionFunctionValue the inner read leaves
            raise e
        if self._state == 0:
            self._state = 1
            try:
                value = self._compute()
            except (MError, RecursionError) as e:
                err = e if isinstance(e, MError) else MError("Expression.Error", "Evaluation nested too deeply.")
                if self._error is None:
                    self._error = err
                self._state, self._compute = 2, None
                raise err from None
            except BaseException:
                self._state, self._error = 0, None  # `values[index] = value`: the closure back
                raise
            self._state, self._value, self._error, self._compute = 2, value, None, None   # the value replaces it
        if self._error is not None:
            raise self._error
        return self._value


def settle(v: Any) -> Any:
    """``v`` with a delayed item run: its value, or its error as a ``CellError``; a refusal raises. Any other value,
    a ``CellError`` too, is itself. The item keeps what it computed (``Delayed``), so its slot stays as it is."""
    if type(v) is Delayed:
        try:
            return v.get()
        except MError as e:
            return CellError(e)
    return v


class LazyItems(list):
    """A list literal holding delayed items (#403, LI1-LI6): its storage holds ``Delayed`` references. Every Python
    read of an item (index, iteration, equality, a slice copied out, ``+``) settles the item it reads: its value, or
    its M error as the ``CellError`` the fork's lists have always held, a refusal raising. Only the length and
    ``list_slices._refs`` (Desktop's GetReference: a slice, Skip, Reverse, Buffer moving items unread) see the
    references, so ``List.Count`` reads none and ``List.First`` reads one. A slice or concatenation of one is another
    (the references, none read)."""

    def __getitem__(self, i: Any) -> Any:
        if isinstance(i, slice):
            return LazyItems(list.__getitem__(self, i))
        return settle(list.__getitem__(self, i))

    def __iter__(self):
        for x in list.__iter__(self):
            yield settle(x)

    def __reversed__(self):
        for x in list.__reversed__(self):
            yield settle(x)

    def __contains__(self, value: Any) -> bool:
        return any(x == value for x in self)

    def index(self, value: Any, start: int = 0, stop: int = sys.maxsize) -> int:
        for i in range(*slice(start, stop).indices(list.__len__(self))):   # only the items searched are read
            if self[i] == value:
                return i
        raise ValueError(f"{value!r} is not in list")

    def count(self, value: Any) -> int:
        return list(self).count(value)

    def remove(self, value: Any) -> None:
        list.__delitem__(self, self.index(value))

    def pop(self, i: int = -1) -> Any:
        return settle(list.pop(self, i))

    def sort(self, *, key: Any = None, reverse: bool = False) -> None:
        list.__setitem__(self, slice(None), sorted(self, key=key, reverse=reverse))

    def __eq__(self, other: Any) -> Any:
        if not isinstance(other, list):
            return NotImplemented
        if list.__len__(self) != len(other):     # a length differs: no item read
            return False
        return all(a == b for a, b in zip(self, other))   # read pairwise, to the first difference

    def __ne__(self, other: Any) -> Any:
        eq = self.__eq__(other)
        return eq if eq is NotImplemented else not eq

    def __lt__(self, other: Any) -> Any:
        return list(self) < list(other) if isinstance(other, list) else NotImplemented

    def __le__(self, other: Any) -> Any:
        return list(self) <= list(other) if isinstance(other, list) else NotImplemented

    def __gt__(self, other: Any) -> Any:
        return list(self) > list(other) if isinstance(other, list) else NotImplemented

    def __ge__(self, other: Any) -> Any:
        return list(self) >= list(other) if isinstance(other, list) else NotImplemented

    __hash__ = None  # type: ignore[assignment]

    def __add__(self, other: Any) -> Any:
        return LazyItems(_references(self) + _references(other)) if isinstance(other, list) else NotImplemented

    def __radd__(self, other: Any) -> Any:
        return LazyItems(_references(other) + _references(self)) if isinstance(other, list) else NotImplemented

    def __mul__(self, n: Any) -> Any:
        return LazyItems(list.__mul__(self, n))

    __rmul__ = __mul__

    def copy(self) -> "LazyItems":
        return LazyItems(list.__iter__(self))

    __copy__ = copy                                 # copy.copy: the references, none read

    def __repr__(self) -> str:
        return f"LazyItems({list.__repr__(self)})"            # references: a repr reads nothing


def _references(value: list) -> list:
    """A list's items as references: a LazyItems' storage, a streamed slice's own references, any other list's items
    as it reads them."""
    if isinstance(value, LazyItems):
        return list(list.__iter__(value))
    from .list_slices import _refs, _Streamed
    return list(_refs(value)) if isinstance(value, _Streamed) else list(value)


def force(v: Any) -> Any:
    """``v`` read as data: the error a failed item or cell holds raises; a null or logical carrier is its plain value
    (IsNull, AsBoolean, #392). A site passing the object along as Desktop does (MD24, MD27) reads ``force_keep``."""
    if type(v) is Delayed:
        v = v.get()
    if isinstance(v, CellError):
        raise v.error
    t = type(v)
    if t is MetaNull:
        return None
    if t is MetaLogical:
        return v.value
    return v


def force_keep(v: Any) -> Any:
    """``v`` itself, its metadata kept (a list item, cell or result passed along, MD24), or its failed item's error."""
    if type(v) is Delayed:
        return v.get()
    if isinstance(v, CellError):
        raise v.error
    return v


class EngineValue:
    """A library value that is the evaluation's own (Culture.Current: the engine's default culture name,
    Culture.GetDefaultCultureName(host)), read at each lookup."""

    def __init__(self, of: Callable[[Any], Any]):
        self.of = of


class Thunk:
    """A value computed on first use and kept, error included (let variables, record fields, cells)."""

    __slots__ = ("_compute", "_value", "_error", "_state")

    def __init__(self, compute: Callable[[], Any]):
        self._compute = compute
        self._state = 0        # 0 not run, 1 running, 2 done
        self._value: Any = None
        self._error: Optional[MError] = None

    @classmethod
    def of(cls, value: Any) -> "Thunk":
        t = cls(lambda: value)
        t._state, t._value = 2, value
        return t

    def get(self) -> Any:
        if self._state == 1:
            raise MError("Expression.Error", CYCLIC_REFERENCE)
        if self._state == 0:
            self._state = 1
            try:
                self._value = self._compute()
            except MError as e:
                self._error = e
            except RecursionError:
                self._error = MError("Expression.Error", "Evaluation nested too deeply.")
            except BaseException:
                self._state = 0     # not an M error (a bug or an interrupt): let it be retried, not called a cycle
                raise
            self._state = 2
            self._compute = None  # type: ignore[assignment]
        if self._error is not None:
            raise self._error
        return self._value


class Record:
    """Ordered fields, each a thunk."""

    def __init__(self, fields: dict[str, Thunk]):
        self.fields = fields

    @classmethod
    def of(cls, values: dict[str, Any]) -> "Record":
        return cls({k: Thunk.of(v) for k, v in values.items()})

    def __getitem__(self, name: str) -> Any:
        """A field read as data (an option, a key): a null or logical carrier is its plain value (#392)."""
        return bare(self.get_keep(name))

    def get_keep(self, name: str) -> Any:
        """A field's value itself, its metadata kept (``r[f]``, Record.Field: MD24, MD27)."""
        if name not in self.fields:
            raise MError("Expression.Error", f"The field '{name}' of the record wasn't found.")
        return self.fields[name].get()

    def __contains__(self, name: str) -> bool:
        return name in self.fields

    def __repr__(self) -> str:
        return f"Record({list(self.fields)})"


@dataclass(frozen=True)
class MType:
    """A type value. ``kind`` is a primitive type name ("number", "text", "table", ...); ``facet`` names a
    number type such as "Int64.Type"; ``fields`` are a record or table type's ``(name, type)`` pairs."""
    kind: str
    nullable: bool = False
    facet: Optional[str] = None
    fields: Optional[tuple[tuple[str, "MType"], ...]] = None
    open: bool = False                       # a record type's ``...`` (HX37)
    optional: tuple[str, ...] = ()           # a record type's optional fields, a function type's optional parameters
    # a list type's item type (TY12); None is ``type list``'s, the any type
    item: Optional["MType"] = field(default=None, compare=False)
    # a list type with an item type is its own object (TY12, TY14): equal only to itself and its nullable forms
    ident: Optional[int] = None
    # a function type's return type (FunctionTypeValue.ReturnType, #390); None is `type function`'s, any
    returns: Optional["MType"] = None
    # its metadata record (#392, MD13): None is ``[]``. A type carrying metadata is a carrier of another type object
    # (``_identity``, the inner type): equality, hashing and Type.Is are the inner type's (MD32)
    meta: Optional["Record"] = field(default=None, compare=False, repr=False)

    def with_nullable(self) -> "MType":
        """The nullable form, built once per type and kept (TY12: a list type's cached nullable form; its
        non-nullable form is this object again, TY20). A carrier's is its inner type's: Nullable drops the
        metadata (MD13, MD35), except an enum type's, which keeps its documentation (MD14)."""
        inner = self.__dict__.get("_identity")
        if inner is not None and not self.__dict__.get("_enum_doc"):
            return inner.with_nullable()
        if self.nullable:
            return self
        if self.kind == "anynonnull":                    # AnyNonNull.Nullable is Any; None.Nullable is Null
            return ANY
        if self.kind == "none":
            return MType("null", True)
        cached = self.__dict__.get("_nullable_form")
        if cached is None and inner is not None:        # an enum type: Nullable.NewMeta(MetaValue), cached
            base = inner.with_nullable()
            cached = replace(base, meta=self.meta)
            object.__setattr__(cached, "_identity", base)
            object.__setattr__(self, "_nullable_form", cached)
            return cached
        if cached is None:
            cached = replace(self, nullable=True)
            object.__setattr__(cached, "_non_nullable_form", self)
            object.__setattr__(self, "_nullable_form", cached)
        return cached


ANY = MType("any", True)


@dataclass
class Table:
    """Columns, their types, and rows of cells (a cell is a value or a ``CellError``)."""
    columns: list[str]
    rows: list[list[Any]]
    types: list[MType] = field(default_factory=list)

    def __post_init__(self) -> None:
        if not self.types:
            self.types = [ANY] * len(self.columns)

    def index(self, name: str) -> int:
        try:
            return self.columns.index(name)
        except ValueError:
            raise MError("Expression.Error", f"The column '{name}' of the table wasn't found.", name) from None


@dataclass
class Function:
    """A function value: ``call`` takes evaluated arguments."""
    name: str
    call: Callable[..., Any]
    min_args: int = 0
    max_args: int = 0
    node: Any = None                    # an M-defined function's AST (``ast.Function``); None for the library's
    returns: Optional["MType"] = None   # its declared return type, when it has one
    closure: Any = field(default=None, compare=False, repr=False)  # an M-defined one's (evaluator, scope)
    # a library function given its arguments' metadata (#392): one that returns or stores an argument as it is
    # (Value.Metadata, Value.ReplaceType, a default value, ...). Every other library function reads its arguments as
    # data, so a null or logical carrier reaches it plain (IsNull, AsBoolean); an M function's arguments are the
    # objects themselves (MD24)
    keeps: bool = field(default=False, compare=False, repr=False)

    def invoke(self, args: list[Any]) -> Any:
        if not self.min_args <= len(args) <= self.max_args:
            raise arity_error(self.min_args, self.max_args, args)
        if self.node is None and not self.keeps:
            first = args[0] if args else None
            out = self.call(*bare_all(args))
            if out is None and isinstance(first, MetaNull) and self.name in NULL_ARGUMENT_KEPT:
                return first                     # `ValueKind.Null => value`: the argument object (#392)
            return out
        out = self.call(*args)
        if out is None and args and isinstance(args[0], MetaNull) and self.name in NULL_ARGUMENT_KEPT:
            return args[0]
        return out


# The library functions that return a null first argument as the object itself, its metadata kept (Library.cs:
# `ValueKind.Null => value` in Logical/Number/Binary/Text/Date/DateTime/DateTimeZone/Time/Duration.From,
# Currency/Percentage.From's Number.From result, Text.Replace's `if (text.IsNull) return text`). Int64.From and
# the other NumberAliasTypes return Value.Null: plain.
NULL_ARGUMENT_KEPT = frozenset({
    "Logical.From", "Number.From", "Currency.From", "Percentage.From", "Binary.From", "Text.From", "Date.From",
    "DateTime.From", "DateTimeZone.From", "Time.From", "Duration.From", "Text.Replace"})


def arity_error(lo: int, hi: int, args: list) -> MError:
    """ValueException.InvalidArguments(function, args): Exact when Min = Max, else between Min and Max (at least
    Min when unbounded); detail [Pattern = null, Arguments = the arguments]."""
    n = len(args)
    if lo == hi:
        text = f"{n} arguments were passed to a function which expects {lo}."
    elif hi < 2 ** 31 - 1:
        text = f"{n} arguments were passed to a function which expects between {lo} and {hi}."
    else:
        text = f"{n} arguments were passed to a function which expects at least {lo}."
    return MError("Expression.Error", text, Record.of({"Pattern": None, "Arguments": list(args)}))


# --- number values (audit N) ----------------------------------------------------------------------------------------

class DoubleDecimal(float):
    """A number of the decimal kind (N1): its decimal, beside the double that compares, hashes and computes (N6, N7).
    A literal of more than 15 significant digits keeps both as it was read (N4); a decimal made from a whole number
    or a sum (N2, N5, N10) holds its conversion to a double. Text.From writes the decimal (N9)."""
    decimal: Decimal

    def __new__(cls, value: float, d: Decimal) -> "DoubleDecimal":
        obj = super().__new__(cls, value)
        obj.decimal = d
        return obj

    def __getnewargs__(self) -> tuple:
        return float(self), self.decimal

    def __neg__(self) -> "DoubleDecimal":          # N8: both halves negate
        return DoubleDecimal(-float(self), self.decimal.copy_negate())   # exact: -d rounds to 28 digits

    def __repr__(self) -> str:
        return f"DoubleDecimal({float(self)!r}, {self.decimal!r})"


INT32_MAX = 2 ** 31 - 1
MAX_DOUBLE_INT = 2 ** 52                          # N5: the largest whole number a whole number is kept as a double
DECIMAL_MAX = Decimal("79228162514264337593543950335")


def decimal_number(d: Decimal) -> DoubleDecimal:
    """A decimal-kind number from a decimal alone (N5); its double is the decimal converted (probe N-P3)."""
    return DoubleDecimal(float(d), d)


def number_from_whole(n: int) -> Any:
    """A whole number as Power Query makes one from a long or ulong (N5): Int32, a double up to 2^52, else a decimal.
    A whole double within 2^53 is held as an int, as the evaluator holds every whole double."""
    if abs(n) <= MAX_DOUBLE_INT:
        return n
    return decimal_number(Decimal(n))


def decimal_text(d: Decimal) -> str:
    """A decimal's "G" text in a culture writing "-" and ".": every digit of its scale, never an exponent (N9)."""
    if d.is_zero():
        d = abs(d)
    return format(d, "f")


def over_15_digits(d: Decimal) -> bool:
    """N4: whether a decimal's invariant text has more than 15 digits once leading zeros and the fraction's trailing
    zeros are skipped."""
    text = format(d, "f").lstrip("-")
    if len(text) <= 15:
        return False
    i = 0
    while i < len(text) and text[i] == "0":
        i += 1
    dot = text.find(".", i)
    last = len(text) - 1
    if dot >= 0:
        while last > i and last > dot and text[last] == "0":
            last -= 1
    whole = (dot if dot >= 0 else last + 1) - i
    frac = last - dot if dot >= 0 else 0
    return whole + frac > 15


def _ascii_digits(s: str) -> bool:
    return s != "" and all("0" <= c <= "9" for c in s)


_DEC_TENTH = 0x19999999_99999999_99999999          # a decimal coefficient that one more digit could still follow


def net_decimal(token: str) -> Optional[Decimal]:
    """.NET Framework's decimal.Parse of a number literal's text (N4; measured on 314 texts past 29 digits, review
    2026-12-01): the significant digits (at most 50) are read while one more fits 96 bits, to 28 places at most; the
    next digit rounds up from 5, except a 5 after an even digit followed by nothing or by 20 zeros; a carry past 96
    bits keeps 29 digits one place higher. None where the value is past a decimal's range."""
    mant, _, exp = token.lower().partition("e")
    whole, _, frac = mant.partition(".")
    digits = (whole + frac).lstrip("0")
    if not digits:
        return Decimal(0)
    e = len(whole) - (len(whole + frac) - len(digits)) + (int(exp) if exp else 0)
    digits = digits[:50]
    if e > 29:
        return None
    v = p = 0
    while (e > 0 or (p < len(digits) and e > -28)) and (
            v < _DEC_TENTH or v == _DEC_TENTH and (p >= len(digits) or digits[p] <= "5")):
        v = v * 10 + (int(digits[p]) if p < len(digits) else 0)
        p = min(p + 1, len(digits))
        e -= 1
    if p < len(digits) and digits[p] >= "5":
        up = True
        if digits[p] == "5" and (int(digits[p - 1]) if p > 0 else 0) % 2 == 0:
            q, count = p + 1, 20
            while q < len(digits) and digits[q] == "0" and count:
                q, count = q + 1, count - 1
            up = not (q >= len(digits) or count == 0)
        if up:
            v += 1
            if v >= 2 ** 96:
                v, e = _DEC_TENTH + 1, e + 1
    if e > 0:
        return None
    if e <= -29:
        return Decimal("0E-28")                 # a zero at 28 places (measured: 1e-30)
    return Decimal(f"{v}E{e}")


def number_literal(token: str) -> Any:
    """A valid number literal's value (N2-N4)."""
    if len(token) > 2 and token[1] in "xX":                      # N2: a ulong accumulator, wrapping at 64 bits
        return number_from_whole(int(token[2:], 16) % 2 ** 64)
    if len(token) <= 9:                                          # N3: the small decimal reader
        if _ascii_digits(token):
            return int(token)
        dot = token.find(".")
        if dot >= 0 and len(token) > 1:
            whole, frac = token[:dot], token[dot + 1:]
            if whole == "" or _ascii_digits(whole):
                if frac == "":
                    return int(whole or "0")
                if len(frac) <= 5 and _ascii_digits(frac):
                    scale = 10 ** len(frac)
                    return float(int(whole or "0") * scale + int(frac)) / float(scale)
    x = float(token)                                             # N4: the double (probe N-P1)
    d = net_decimal(token)
    if d is not None and over_15_digits(d):
        return DoubleDecimal(x, d)
    if _ascii_digits(token) and abs(x) <= 2 ** 53:              # a whole literal's double, held as an int
        return int(token)
    return x


class LazyBinary:
    """A binary read when it is first opened (Web.Contents: the request runs where a reader opens it, so its error is
    the reader's, as Power Query's lazy binary). A read that succeeds is kept; one that fails runs again next time
    (Power Query re-requests, and caches only a success). Equality and order are its bytes'."""

    __slots__ = ("_load", "_data")

    def __init__(self, load: Callable[[], bytes]):
        self._load: Optional[Callable[[], bytes]] = load
        self._data: Optional[bytes] = None

    def read(self) -> bytes:
        if self._data is None:
            data = self._load()            # an error propagates, and the next read tries again
            self._data, self._load = data, None
        return self._data

    def __eq__(self, other: Any) -> bool:
        return isinstance(other, (bytes, LazyBinary)) and self.read() == binary_bytes(other)

    def __hash__(self) -> int:
        return hash(self.read())

    def __lt__(self, other: Any) -> bool:
        return self.read() < binary_bytes(other)

    def __gt__(self, other: Any) -> bool:
        return self.read() > binary_bytes(other)

    def __le__(self, other: Any) -> bool:
        return self.read() <= binary_bytes(other)

    def __ge__(self, other: Any) -> bool:
        return self.read() >= binary_bytes(other)

    def __len__(self) -> int:
        return len(self.read())


def binary_bytes(value: Any) -> bytes:
    """A binary value's bytes: a lazy one is read here."""
    return value.read() if isinstance(value, LazyBinary) else value


def kind_of(value: Any) -> str:
    """The primitive type name of a value. A failed item or cell raises its error (reading it is what fails)."""
    if isinstance(value, CellError):
        raise value.error
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "logical"
    if isinstance(value, (int, float)):
        return "number"
    if isinstance(value, str):
        return "text"
    if isinstance(value, (bytes, LazyBinary)):
        return "binary"
    if isinstance(value, _Ticks):
        return value.kind
    if isinstance(value, (dt.datetime, dt.time, dt.timedelta)):
        raise TypeError(f"Python's {type(value).__name__} is no M value: the tick types hold them (#407)")
    if isinstance(value, dt.date):
        return "date"
    if isinstance(value, list):
        return "list"
    if isinstance(value, Record):
        return "record"
    if isinstance(value, Table):
        return "table"
    if isinstance(value, MType):
        return "type"
    if isinstance(value, Function):
        return "function"
    if isinstance(value, MetaNull):
        return "null"
    if isinstance(value, MetaLogical):
        return "logical"
    raise TypeError(f"not an M value: {value!r}")


# --- metadata carriers for null and logical (#392, MD2, MD3) ---------------------------------------------------------
# Python's None and bool can't carry an attribute, so an annotated null or logical is one of these objects. Everything
# that reads it as data sees through it (``bare``), as Desktop's operators read IsNull and AsBoolean: equality, hashing,
# ordering and truth are the plain value's, so ``==``, ``in``, dict keys and ``if x:`` are already right. Only an
# identity or class test (``is None``, ``isinstance(x, bool)``, ``is True``) needs ``bare`` first.

class MetaNull:
    """``null`` with metadata (NullValue(meta, type), MD2): ``_m_type`` an ascribed type object, kept only while the
    null has metadata (NullValue.New is the plain Instance for empty metadata and a type equal to ``type null``,
    and every null type is, its metadata and facets keeping the identity; MD25, pivot-studio #402)."""
    __slots__ = ("_meta", "_m_type")

    def __init__(self, meta: "Record", m_type: Any = None):
        self._meta = meta
        self._m_type = m_type

    def __eq__(self, other: Any) -> bool:
        return other is None or isinstance(other, MetaNull)

    def __ne__(self, other: Any) -> bool:
        return not self.__eq__(other)

    def __hash__(self) -> int:
        return hash(None)

    def __bool__(self) -> bool:
        return False

    def __repr__(self) -> str:
        return "MetaNull"


class MetaLogical:
    """``true``/``false`` with metadata (TrueValue/FalseValue(meta, type), MD3)."""
    __slots__ = ("value", "_meta", "_m_type")

    def __init__(self, value: bool, meta: Optional["Record"], m_type: Optional[MType] = None):
        self.value, self._meta, self._m_type = value, meta, m_type

    def __eq__(self, other: Any) -> Any:
        return self.value == bare(other)

    def __ne__(self, other: Any) -> Any:
        return self.value != bare(other)

    def __lt__(self, other: Any) -> Any:
        return self.value < bare(other)

    def __le__(self, other: Any) -> Any:
        return self.value <= bare(other)

    def __gt__(self, other: Any) -> Any:
        return self.value > bare(other)

    def __ge__(self, other: Any) -> Any:
        return self.value >= bare(other)

    def __hash__(self) -> int:
        return hash(self.value)

    def __bool__(self) -> bool:
        return self.value

    def __repr__(self) -> str:
        return f"MetaLogical({self.value})"


def bare(value: Any) -> Any:
    """The plain null or logical of a carrier (IsNull, AsBoolean); any other value as itself."""
    if isinstance(value, MetaNull):
        return None
    if isinstance(value, MetaLogical):
        return value.value
    return value


def bare_all(values: list) -> list:
    """``bare`` of each of a library function's arguments."""
    return [bare(v) for v in values]


# --- metadata carriers for the date, time and binary kinds (MD6-MD8) -------------------------------------------------
# Subclasses holding ``_meta``. CPython's arithmetic and ``replace`` may build an instance of the subclass without
# calling ``new_meta``; such an instance has the class's ``_meta`` (None, ``[]``), so it reads as a plain value (MD26).

class MetaDate(dt.date):
    _meta: Optional["Record"] = None
    _m_type: Optional[MType] = None          # an ascribed type (MD25)


class MetaDateTime(MDateTime):
    _meta: Optional["Record"] = None
    _m_type: Optional[MType] = None


class MetaDateTimeZone(MDateTimeZone):
    _meta: Optional["Record"] = None
    _m_type: Optional[MType] = None


class MetaTime(MTime):
    _meta: Optional["Record"] = None
    _m_type: Optional[MType] = None


class MetaDuration(MDuration):
    _meta: Optional["Record"] = None
    _m_type: Optional[MType] = None


class MetaBytes(bytes):
    _meta: Optional["Record"] = None
    _m_type: Optional[MType] = None          # an ascribed type (MD25)


# --- a facet type ascribed to a number or a text (TY30-TY34) ----------------------------------------------------------
# The wrapper is the value with the type object it was given, which Value.Type returns (TY31, TY34). It is the number
# or text itself for everything else: equality, ordering and hashing are the inner value's (TY32), and Python's
# arithmetic and string operations build plain values, so the type goes with them (TY33). No ``__repr__`` of their own:
# the number's and text's own text is what formatting reads (Text.From, TY33).

class AscribedInt(int):
    _meta: Optional["Record"] = None          # its metadata (#392, MD4, MD5); None is []
    def __new__(cls, value: int, m_type: MType) -> "AscribedInt":
        obj = super().__new__(cls, value)
        obj._m_type = m_type
        return obj

    def __reduce__(self) -> Any:
        return AscribedInt, (int(self), self._m_type)


class AscribedFloat(float):
    _meta: Optional["Record"] = None          # its metadata (#392, MD4, MD5); None is []
    def __new__(cls, value: float, m_type: MType) -> "AscribedFloat":
        obj = super().__new__(cls, value)
        obj._m_type = m_type
        return obj

    def __reduce__(self) -> Any:
        return AscribedFloat, (float(self), self._m_type)


class AscribedDecimal(DoubleDecimal):
    _meta: Optional["Record"] = None          # its metadata (#392, MD4, MD5); None is []
    def __new__(cls, value: DoubleDecimal, m_type: MType) -> "AscribedDecimal":
        obj = super().__new__(cls, float(value), value.decimal)
        obj._m_type = m_type
        return obj

    def __reduce__(self) -> Any:
        return AscribedDecimal, (DoubleDecimal(float(self), self.decimal), self._m_type)


class AscribedText(str):
    _meta: Optional["Record"] = None          # its metadata (#392, MD4, MD5); None is []
    def __new__(cls, value: str, m_type: MType) -> "AscribedText":
        obj = super().__new__(cls, value)
        obj._m_type = m_type
        return obj

    def __reduce__(self) -> Any:
        return AscribedText, (str.__str__(self), self._m_type)


def unascribed(value: Any) -> Any:
    """The plain number or text inside an ascribed one (TY31's inner value); any other value as itself."""
    if isinstance(value, AscribedDecimal):
        return DoubleDecimal(float(value), value.decimal)
    if isinstance(value, AscribedInt):
        return int(value)
    if isinstance(value, AscribedFloat):
        return float(value)
    if isinstance(value, AscribedText):
        return str.__str__(value)
    return value


def plain_type(t: MType) -> bool:
    """Whether ``t`` is the plain type object of its kind (TypeValue.Number and the like): no facet, no
    metadata. Desktop's New(value, meta, type) keeps any other type object (#392, MD25)."""
    return t.facet is None and t.meta is None and "_identity" not in t.__dict__


def ascribe_number(value: Any, t: MType) -> Any:
    """NumberValue.New(inner, meta, T) (TY31): the inner number itself when T is the ``type number`` object, else a
    new wrapper of the inner number (so wrappers never nest, and ``type number`` gives the plain number back). An enum
    type (Day.Type) is its own object, so it wraps (its identity is Number's, HL4). No range or integrality check."""
    inner = unascribed(value)
    meta = getattr(value, "_meta", None)                 # NewType keeps the metadata (MD4, MD25)
    own = None if plain_type(t) else t
    if own is None and meta is None:
        return inner
    if isinstance(inner, DoubleDecimal):
        out: Any = AscribedDecimal(inner, own)
    elif isinstance(inner, int):
        out = AscribedInt(inner, own)
    else:
        out = AscribedFloat(inner, own)
    out._meta = meta
    return out


def ascribe_text(value: str, t: MType) -> Any:
    """TextValue.New(this, meta, T) (TY34): the value itself, a wrapper too, when T is the ``type text`` object, so a
    Character.Type text re-ascribed ``type text`` keeps Character.Type (unsettled (code): the NUC's probe 10); else a
    new wrapper of the string. No length or format check."""
    if plain_type(t):
        return value
    out = AscribedText(str.__str__(value), t)
    out._meta = getattr(value, "_meta", None)            # NewType keeps the metadata (MD5, MD25)
    return out


class LazyTable(Table):
    """A table computed when first read (a workbook sheet a navigation table lists). An error computing it is
    raised where it is read, as a field's would be."""

    def __init__(self, load: Callable[[], Table], columns: Optional[Callable[[], list[str]]] = None,
                 types: Optional[Callable[[], list[MType]]] = None):   # noqa: D107 - no dataclass fields of its own
        # ``columns`` and ``types`` (functions, so a type can fail when it is read) when the table's type is known
        # without reading its rows, as Power Query's is.
        self._load: Optional[Callable[[], Table]] = load
        self._table: Optional[Table] = None
        self._columns, self._types = columns, types

    def _get(self) -> Table:
        if self._table is None:
            assert self._load is not None
            self._table = self._load()
            self._load = None
        return self._table

    @property
    def columns(self) -> list[str]:  # type: ignore[override]
        if self._table is None and self._columns is not None:
            return self._columns()
        return self._get().columns

    @property
    def rows(self) -> list[list[Any]]:  # type: ignore[override]
        return self._get().rows

    @property
    def types(self) -> list[MType]:  # type: ignore[override]
        if self._types is not None:
            return self._types()
        return self._get().types

    def __repr__(self) -> str:
        return "LazyTable(loaded)" if self._table is not None else "LazyTable(pending)"
