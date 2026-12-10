"""Tier 2 of the library: the table functions a query's steps use after reading
a source -- renaming, removing and selecting columns, adding a computed column,
promoting headers -- and Text.BeforeDelimiter. Behaviour follows Microsoft's
function reference; where it is silent the function refuses (an error naming
what isn't known yet) rather than guess.
"""
from __future__ import annotations

from typing import Any, Optional

from .values import bare, force_keep, unascribed       # TY32: an ascribed number is a number
from .values import refused  # noqa: E402  (#399: refusals aren't M errors)
from .values import (ANY, CellError, ErrorRow, ExtraValuesRow, Function, LazyTable, MError, MType, Record, Table,
                     Thunk, force, keep_row, kind_of, project_row)

MISSING_ERROR, MISSING_IGNORE, MISSING_USE_NULL = 0, 1, 2      # MissingField.Type (Microsoft's reference)
FROM_START, FROM_END = 0, 1                                     # RelativePosition.Type
EXTRA_LIST, EXTRA_ERROR, EXTRA_IGNORE = 0, 1, 2                 # ExtraValues.Type
_COLUMNS_ERROR = ("The columns parameter must be null, specify the number of columns, specify a list of column names, "
                  "or specify a table type.")


def _keys(out: Table, src: Table, mapping: Any = None) -> Table:
    from .table_ops import carry_keys             # J26: a step's keys (table_ops imports this module)
    return carry_keys(out, src, mapping)


def _derived(out: Table, src: Table, rebuild: Any, colmap: list) -> Table:
    from .table_ops import derived                # Unordered() passes through these row-wise steps (audit J14)
    return derived(out, src, rebuild, colmap)


def _lazy(columns: list[str], rows: Any, types: Any) -> Table:
    """A row-wise step's result as Power Query's query is: its columns known at once, its rows (``rows()``) and
    types (``types()``) read when asked, so a row that fails fails where it is read, not when the step is made
    (ProjectColumnsQuery, AddColumnsQuery, ``TV`` 785-819; review 2026-12-01, A-O2, B-S3). Reading the rows never
    reads the types (B-N6): the loaded table's are placeholders, ``types`` answers."""
    return LazyTable(lambda: Table(list(columns), rows(), [ANY] * len(columns)), lambda: list(columns), types)


def _error(message: str, reason: str = "Expression.Error") -> MError:
    return MError(reason, message)


def _need_table(t: Any, what: str) -> Table:
    if not isinstance(t, Table):
        raise _error(f"{what} needs a table, not {kind_of(t)}.")
    return t


def _names(columns: Any, what: str) -> list[str]:
    columns = force(columns)
    if isinstance(columns, str):
        return [columns]
    if isinstance(columns, list):
        out = [force(c) for c in columns]
        if all(isinstance(c, str) for c in out):
            return out
    raise _error(f"{what} needs a column name or a list of them.")


def _missing(value: Any, what: str, allowed: tuple[int, ...]) -> int:
    if value is None:
        return MISSING_ERROR
    if type(unascribed(value)) is int and value in allowed:
        return value
    raise _error(f"{what}: MissingField value {value!r} isn't supported.")


def _not_found(name: str) -> MError:
    return MError("Expression.Error", f"The column '{name}' of the table wasn't found.", name)  # detail: #105d


def row_record(table: Table, row: list[Any]) -> Record:
    """A row as the record a column generator sees: a failed cell is an error only when read; a row that is an
    error (#370) raises it."""
    if isinstance(row, ErrorRow):
        raise row.error
    fields = {}
    for name, cell in zip(table.columns, row):
        fields[name] = Thunk(_raiser(cell.error)) if isinstance(cell, CellError) else Thunk.of(cell)
    return Record(fields)


def _raiser(error: MError):
    def raise_it() -> Any:
        raise error
    return raise_it


def _rename_columns(table: Any, renames: Any, missing: Any = None) -> Table:
    t = _need_table(table, "Table.RenameColumns")
    mode = _missing(missing, "Table.RenameColumns", (MISSING_ERROR, MISSING_IGNORE))
    renames = force(renames)
    pairs = [renames] if isinstance(renames, list) and len(renames) == 2 and isinstance(force(renames[0]), str) \
        else renames
    if not isinstance(pairs, list):
        raise _error("Table.RenameColumns needs {old, new} pairs.")
    columns = list(t.columns)
    checked = []
    for pair in pairs:
        pair = [force(x) for x in pair] if isinstance(pair, list) else pair
        if not (isinstance(pair, list) and len(pair) == 2 and all(isinstance(x, str) for x in pair)):
            raise _error("Table.RenameColumns needs {old, new} pairs.")
        checked.append(pair)
    named = [n for pair in checked for n in pair]
    repeated = next((n for n in named if named.count(n) > 1 and not (checked.count([n, n]) == 1
                                                                     and named.count(n) == 2)), None)
    created = {new for _, new in checked}           # a rename in order can create a later pair's old name
    if repeated is not None and (mode != MISSING_IGNORE and mode != MISSING_USE_NULL) and any(
            old not in columns and old not in created for old, _ in checked):
        raise _not_found(next(old for old, _ in checked if old not in columns and old not in created))  # (#399)
    if repeated is not None:
        raise refused(_error(f"Table.RenameColumns: '{repeated}' is in more than one rename; whether they apply in order or "
                     "at once isn't known yet."))
    for old, new in checked:
        if old not in columns:
            if mode == MISSING_IGNORE:
                continue
            raise _not_found(old)
        columns[columns.index(old)] = new
    if len(set(columns)) != len(columns):
        dup = next(c for c in columns if columns.count(c) > 1)
        raise _error(f"The field '{dup}' already exists in the record.")
    every = list(range(len(columns)))             # a rename keeps each row as it is, an ExtraValuesRow too (A-N5)
    return _derived(_keys(_lazy(columns, lambda: [project_row(r, every) for r in t.rows], lambda: list(t.types)), t), t,
                    lambda u: _rename_columns(u, renames, missing), list(range(len(columns))))


def _remove_columns(table: Any, columns: Any, missing: Any = None) -> Table:
    t = _need_table(table, "Table.RemoveColumns")
    mode = _missing(missing, "Table.RemoveColumns", (MISSING_ERROR, MISSING_IGNORE, MISSING_USE_NULL))
    bound: list[str] = []
    for c in _names(columns, "Table.RemoveColumns"):
        if c not in t.columns:
            if mode == MISSING_ERROR:
                raise _not_found(c)
            continue
        bound.append(c)
    for i, c in enumerate(bound):                 # DuplicateField, once every name is bound (#105d)
        if c in bound[:i]:
            raise MError("Expression.Error", f"The field '{c}' already exists in the record.",
                         Record.of({"Name": c, "Value": None}))
    drop = set(bound)
    keep = [i for i, c in enumerate(t.columns) if c not in drop]
    kept = [t.columns[i] for i in keep]
    below = _select_below_added(t, kept, kept, None)   # RemoveColumns is SelectColumns of the kept columns (#105d)
    if below is not None:
        return below
    colmap = [keep.index(i) if i in keep else None for i in range(len(t.columns))]
    return _derived(_keys(_lazy([t.columns[i] for i in keep], lambda: [project_row(r, keep) for r in t.rows],
                                lambda: [t.types[i] for i in keep]), t, colmap), t,
                    lambda u: _remove_columns(u, columns, missing), colmap)


def _select_columns(table: Any, columns: Any, missing: Any = None) -> Table:
    t = _need_table(table, "Table.SelectColumns")
    mode = _missing(missing, "Table.SelectColumns", (MISSING_ERROR, MISSING_IGNORE, MISSING_USE_NULL))
    names: list[str] = []
    idx: list[int | None] = []
    for c in _names(columns, "Table.SelectColumns"):
        if c in t.columns:
            names.append(c)
            idx.append(t.columns.index(c))
        elif mode == MISSING_USE_NULL:
            names.append(c)
            idx.append(None)
        elif mode == MISSING_ERROR:
            raise _not_found(c)                    # GetColumnBindings: TableColumnNotFound (#105d)
    if len(set(names)) != len(names):
        raise _error("Table.SelectColumns: a column is selected twice.")
    below = _select_below_added(t, names, columns, missing)
    if below is not None:
        return below
    colmap = [idx.index(i) if i in idx else None for i in range(len(t.columns))]
    return _derived(_keys(_lazy(names, lambda: [project_row(r, idx) for r in t.rows],
                                lambda: [ANY if i is None else t.types[i] for i in idx]), t, colmap), t,
                    lambda u: _select_columns(u, columns, missing), colmap)


def _generator_columns(fn: Function, row: Optional[dict] = None) -> Optional[set]:
    """The input columns a column generator reads, from its normalized expression (MN3): its field accesses on the
    row; None when it reads the row whole or has no expression (then the query has no column expressions)."""
    from . import ast
    from .normalize import _children, normalize, typed_expression
    expr = typed_expression(fn, row)
    if expr is None or len(expr.parameters) != 1:
        return None
    try:
        norm = normalize(expr, fn.closure[0], row=row)
    except MError:
        return None
    row, read = norm.parameters[0].name, set()

    def walk(node: Any) -> bool:
        if isinstance(node, ast.FieldAccess) and isinstance(node.target, ast.Identifier) \
                and node.target.name == row and not node.optional:
            read.add(node.name)
            return True
        if isinstance(node, ast.Identifier) and node.name == row:
            return False
        if isinstance(node, ast.Function) and any(p.name == row for p in node.parameters):
            return False
        return all(walk(c) for c in _children(node))
    return read if walk(norm.body) else None


def _select_below_added(t: Table, names: list, columns: Any, missing: Any) -> Optional[Table]:
    """AddColumnsQuery.SelectColumns (#105d, row_load_selected): when the added column's expression is known, the
    selection reaches the input as the columns kept plus those the kept added column reads, and the column is
    added again over that narrower input; a Table.FromList below never meets its extra values then."""
    replaced = getattr(t, "transformed", None)       # Table.TransformColumns: ReplaceColumns is AddColumns whose
    if replaced is not None:                         # columns read their own input column only (#105e)
        inner, again = replaced
        needed = [c for c in inner.columns if c in names]
        if len(needed) == len(inner.columns):
            return None
        return _select_columns(again(_select_columns(inner, needed)), columns, missing)
    added = getattr(t, "added_column", None)
    if added is None:
        return None
    inner, name, generator, column_type = added
    read: set = set()
    if name in names:
        from .table_ops import cheap_row
        typed, plain = _generator_columns(generator, cheap_row(inner)), _generator_columns(generator)
        if typed is None or plain is None:           # the generator runs as written: its own reads are kept too
            return None
        cols = typed | plain
        read = cols
    needed = [c for c in inner.columns if c in names or c in read]
    if len(needed) == len(inner.columns):
        return None
    base = _select_columns(inner, needed)
    if name in names:
        base = _add_column(base, name, generator, column_type)
    return _select_columns(base, columns, missing)


def _add_column(table: Any, name: Any, generator: Any, column_type: Any = None) -> Table:
    t = _need_table(table, "Table.AddColumn")
    if not isinstance(name, str):
        raise _error("Table.AddColumn needs a column name.")
    if name in t.columns:
        raise _error(f"The field '{name}' already exists in the record.")
    if not isinstance(generator, Function):
        raise _error("Table.AddColumn needs a function to compute the column.")
    if column_type is not None and not isinstance(column_type, MType):
        raise _error("Table.AddColumn's column type must be a type.")
    below = getattr(t, "add_column_below", None)   # a nested join may add it below itself (J31)
    moved = below(name, generator, column_type) if below is not None else None
    if moved is not None:
        return moved
    def rows() -> list:
        out = []
        for r in t.rows:
            cell: Any
            try:
                cell = generator.invoke([row_record(t, r)])
            except MError as e:
                cell = CellError(e)
            out.append(keep_row(r, [*r, cell]))     # over an error row the generator never runs: the row stays one
        return out
    out = _derived(_keys(_lazy([*t.columns, name], rows, lambda: [*t.types, column_type or ANY]), t), t,
                   lambda u: _add_column(u, name, generator, column_type), list(range(len(t.columns))))
    out.added_column = (t, name, generator, column_type)   # for a selection pushed below it (#105d)
    return out


def _promote_headers(table: Any, options: Any = None, default_culture: str = "en-US") -> Table:
    """The first row's values become the column names: text and numbers by default (Microsoft's reference), any
    scalar with PromoteAllScalars, written as Text.From writes it; a null, or a value not promoted, keeps its
    ColumnN name. As a Desktop refresh shows (#104's probes): an empty name stays empty, and a name already taken
    gets "_<n>" with one counter across the table, counting on until the name is free ("a", "a", "a_1" become
    a, a_1, a_1_2; "a", "a_1", "a" become a, a_1, a_2; "a", "a", "b", "a" become a, a_1, b, a_2).

    The culture is the Culture option's, else the query's default with PromoteAllScalars, else the invariant
    culture (GetOptions starts from it: TableModule.cs), whose NaN and infinities are "NaN" and "Infinity" (#388's
    review; without PromoteAllScalars only numbers are written)."""
    from .dates import cast_error
    from .library import CULTURES, resolve_culture, to_text
    t = _need_table(table, "Table.PromoteHeaders")
    all_scalars, culture = False, ""
    if options is not None:
        if not isinstance(options, Record) or any(k not in ("PromoteAllScalars", "Culture") for k in options.fields):
            raise _error("Table.PromoteHeaders: only the PromoteAllScalars and Culture options are known.")
        all_scalars = bool(options["PromoteAllScalars"]) if "PromoteAllScalars" in options else False
        if "Culture" in options:                # GetCulture: null the default, an unknown name C5's error (#399)
            given = options["Culture"]
            if given is not None and not isinstance(given, str):
                raise cast_error(given, "Text")
            culture = resolve_culture(given, default_culture)
        elif all_scalars:
            culture = default_culture
        if culture not in CULTURES:
            raise refused(_error(f"Table.PromoteHeaders: the culture {culture!r} isn't supported yet."))
    if not t.rows:
        return _keys(Table(list(t.columns), [], list(t.types)), t)
    first = []
    for i, cell in enumerate(t.rows[0]):
        v = force(cell)
        if isinstance(v, str):
            first.append(v)
        elif v is not None and (all_scalars and kind_of(v) in _SCALARS or
                                isinstance(v, (int, float)) and not isinstance(v, bool)):
            first.append(to_text(v, culture))
        else:
            first.append(t.columns[i])
    names: list[str] = []
    counter = 0
    for name in first:
        candidate = name
        while candidate in names:
            counter += 1
            candidate = f"{name}_{counter}"
        names.append(candidate)
    every = list(range(len(names)))              # Skip(1) of the source's rows: a row error stays one (A-S4)
    return _keys(Table(names, [project_row(r, every) for r in t.rows[1:]], [ANY] * len(names)), t)


_SCALARS = ("number", "text", "logical", "date", "datetime", "datetimezone", "time", "duration")


def _before_delimiter(text: Any, delimiter: Any, index: Any = None) -> Any:
    """The text before the delimiter's index-th occurrence (0: the first), counted from the start or, with
    {index, RelativePosition.FromEnd}, from the end (Microsoft's reference). When there aren't that many
    occurrences: the whole text counting from the start, "" counting from the end, as a Desktop refresh shows
    (#104)."""
    if text is None:
        return None
    if not isinstance(text, str) or not isinstance(delimiter, str) or delimiter == "":
        raise _error("Text.BeforeDelimiter needs text and a non-empty delimiter.")
    n, where = 0, FROM_START
    index = force(index)
    if isinstance(index, list) and len(index) == 2:
        n, where = force(index[0]), force(index[1])
    elif index is not None:
        n = index
    if not (type(unascribed(n)) is int and n >= 0
            and type(unascribed(where)) is int and where in (FROM_START, FROM_END)):
        raise _error("Text.BeforeDelimiter: the index must be a count, or {count, RelativePosition}.")
    positions = []
    start = 0
    while True:
        i = text.find(delimiter, start)
        if i < 0:
            break
        positions.append(i)
        start = i + len(delimiter)
    if len(positions) <= n:
        return str(text) if where == FROM_START else ""   # the combiner's new text: no metadata (MD37, measured)
    pos = positions[n] if where == FROM_START else positions[len(positions) - 1 - n]
    return text[:pos]


def _cast(value: Any, type_name: str) -> MError:
    from .dates import cast_error
    return cast_error(value, type_name)


def _split_by_nothing() -> Function:
    """Splitter.SplitByNothing(): a splitter that keeps each value whole, as a one-item list (null too)."""
    f = Function("Splitter.SplitByNothing", lambda value: [value], 1, 1, keeps=True)   # the value as given (MD37)
    # its own type, not the factory's signature: NothingSplitFunctionValue is NativeFunctionValue1("line"), so
    # function (line as any) as any (LinesModule.cs; review of #105y)
    from .records_types import function_type
    from .values import ANY
    object.__setattr__(f, "_own_type", function_type((("line", ANY),), 1, ANY))
    return f


def _read_quoted_text(text: str, end: int, line_end: int) -> int:
    """DelimitedFieldReader.ReadQuotedText: past a quoted run from the quote at ``end``; "" stays inside it."""
    end += 1
    while end < line_end:
        if text[end] == '"':
            end += 1
            if end >= line_end or text[end] != '"':
                break
        end += 1
    return end


def _decode_quoted(text: str, start: int, end: int) -> str:
    """DelimitedFieldReader's Current for a field with quotes: TryDecode (one quoted run with no quote inside: its
    inside), else GetQuotedField (each quoted run Decode'd, "" as a quote, the text around it kept)."""
    if start + 1 < end and text[start] == '"' and text[end - 1] == '"' and '"' not in text[start + 1:end - 1]:
        return text[start + 1:end - 1]
    out, i = [], start
    while i < end:
        if text[i] != '"':
            out.append(text[i])
            i += 1
            continue
        i += 1                                    # Decode
        while i < end:
            c = text[i]
            i += 1
            if c == '"':
                if i == end or text[i] != '"':
                    break
                i += 1
            out.append(c)
    return "".join(out)


def _split_by_comma(line: Any) -> list:
    """Splitter.SplitByComma, Table.FromList's default splitter: DelimitedSplitFunctionValue over
    SingleCharacterDelimitedFieldReader(quoting: true, ','), its text one line (StringLineReader: a line break is
    text). null is an empty list; any other value fails as text (line.AsString). The delimiter and quote are single
    ASCII units, so indexing the string reads as .NET's char[] does."""
    if line is None:
        return []
    if not isinstance(line, str):
        raise _cast(line, "Text")
    text, line_end, has_quotes = line, len(line), '"' in line
    fields, start = [], 0
    while start != -1:                            # MoveNextField
        i, quoted = start, False
        if has_quotes:                            # ReadQuotedField
            while i < line_end and text[i] != ",":
                if text[i] == '"':
                    quoted = True
                    i = _read_quoted_text(text, i, line_end)
                else:
                    i += 1
        else:                                     # ReadField
            while i < line_end and text[i] != ",":
                i += 1
        nxt = i + 1 if i < line_end else -1
        fields.append(_decode_quoted(text, start, i) if quoted else text[start:i])
        start = nxt
    return fields


_SPLIT_BY_COMMA = Function("Splitter.SplitByComma", _split_by_comma, 1, 1)


def _from_list_columns(columns: Any, splitter: Function, items: list[Any],
                       extra_list: bool = False) -> tuple[list[str], list[MType]]:
    """Table.FromList's columns: a table type as it is (its names and types), a count n (Column1..Columnn), a list of
    names, or null (as many as the splitter gives the first item). A splitter that
    isn't a text splitter gives columns of type any."""
    columns = force(columns)
    if isinstance(columns, MType):
        if columns.kind != "table":
            raise _error(_COLUMNS_ERROR)
        fields = columns.fields or ()
        return [n for n, _ in fields], [t for _, t in fields]
    if columns is None:
        width = 0
        if items:
            first = splitter.invoke([force_keep(items[0])])
            if not isinstance(first, list):
                raise _cast(first, "List")
            width = len(first)
        names = [f"Column{i + 1}" for i in range(width + (1 if extra_list else 0))]   # GetColumns: one more
    elif isinstance(columns, (int, float)) and not isinstance(columns, bool):
        from .dates import _int32
        n = _int32(columns)                       # 2.5: "out of range of a 32 bit integer value"
        if n < 0:
            raise _error(_COLUMNS_ERROR)
        names = [f"Column{i + 1}" for i in range(n)]
    elif isinstance(columns, list):
        names = [force(c) for c in columns]
        if not all(isinstance(n, str) for n in names):
            raise _error(_COLUMNS_ERROR)
    else:
        raise _error(_COLUMNS_ERROR)
    return names, [ANY] * len(names)


def _from_list(items: Any, splitter: Any = None, columns: Any = None, default: Any = None, extra: Any = None) -> Table:
    """Table.FromList: each list item through the splitter, one row per item, padded with ``default`` when short;
    more values than columns fail that row (ExtraValues.Error, the default) or are dropped (ExtraValues.Ignore). The
    columns' type is ascribed, the values are what the splitter gave."""
    if not isinstance(items, list):
        raise _cast(items, "List")
    if splitter is not None and not isinstance(splitter, Function):
        raise _cast(splitter, "Function")
    if extra is not None and (isinstance(extra, bool) or not isinstance(extra, (int, float))):
        raise _cast(extra, "Number")
    if extra is not None and extra not in (EXTRA_LIST, EXTRA_ERROR, EXTRA_IGNORE):
        raise MError("Expression.Error", "The value for a 'ExtraValues.Type' enumeration was not one of the allowed "
                     "values: 'ExtraValues.List, ExtraValues.Error, ExtraValues.Ignore'.", extra)
    if splitter is None:                          # D23: the comma splitter, and "" in place of the default given
        splitter, default = _SPLIT_BY_COMMA, ""
    extra = EXTRA_ERROR if extra is None else extra
    names, types = _from_list_columns(columns, splitter, items, extra == EXTRA_LIST)
    if extra == EXTRA_LIST:                       # D26: the last column collects the rest as a list (an optional field)
        if not names:
            raise _error("ExtraValues.List requires at least one column.")
        from .list_types import LIST              # ListTypeValue.Any: not a text-to-text splitter
        types = types[:-1] + [LIST]
    given = columns if isinstance(columns, MType) and columns.kind == "table" and extra != EXTRA_LIST else None
    if len(set(names)) != len(names):
        raise _error(f"The field '{next(n for n in names if names.count(n) > 1)}' already exists in the record.")
    width = len(names)
    rows = []
    ends = getattr(items, "failure_ends", False)    # M20, HX16: a lazy list's enumeration failure fails the table
    for item in items:
        if ends and isinstance(item, CellError):
            raise item.error
        try:
            values = splitter.invoke([force_keep(item)])
            if not isinstance(values, list):
                raise _cast(values, "List")
            if extra == EXTRA_LIST:                 # ExtraFieldsFieldReader: values[width-1:], {} when none is left
                head = list(values[:width - 1])
                row = head + [default] * (width - 1 - len(head)) + [list(values[width - 1:])]
            else:
                row = list(values[:width]) + [default] * (width - len(values))
            if len(values) > width and extra == EXTRA_ERROR:
                # #370, #105d: the extra-values check sits past the last column, so only a whole-row read meets it
                row = ExtraValuesRow(MError("DataFormat.Error", "There were more columns in the result than expected.",
                                            Record({"Count": Thunk.of(width)})), row)
        except MError as e:
            # Desktop makes the row itself the error (#370): t{0}, a row-wise function and the load fail on it,
            # and so does reading any one of its cells.
            row = ErrorRow(e, width)
        rows.append(row)
    out = Table(names, rows, types)
    if given is not None:
        object.__setattr__(out, "_own_type", given)   # FromListTableValue(tableTypeValue, …)
    return out


def _fn(name: str, call: Any, lo: int, hi: int) -> Function:
    return Function(name, call, lo, hi)


TABLES: dict[str, Any] = {
    "Table.RenameColumns": _fn("Table.RenameColumns", _rename_columns, 2, 3),
    "Table.RemoveColumns": _fn("Table.RemoveColumns", _remove_columns, 2, 3),
    "Table.SelectColumns": _fn("Table.SelectColumns", _select_columns, 2, 3),
    "Table.AddColumn": _fn("Table.AddColumn", _add_column, 3, 4),
    "Table.PromoteHeaders": lambda evaluator: _fn(
        "Table.PromoteHeaders", lambda t, o=None: _promote_headers(t, o, evaluator.culture), 1, 2),
    "Text.BeforeDelimiter": _fn("Text.BeforeDelimiter", _before_delimiter, 2, 3),
    # the default fills cells as the object given (MD37): the other arguments read plain
    "Table.FromList": Function("Table.FromList", lambda items, splitter=None, columns=None, default=None, extra=None:
                               _from_list(bare(items), bare(splitter), bare(columns), default, bare(extra)),
                               1, 5, keeps=True),
    "Splitter.SplitByNothing": _fn("Splitter.SplitByNothing", _split_by_nothing, 0, 0),
    "ExtraValues.List": EXTRA_LIST,
    "ExtraValues.Error": EXTRA_ERROR,
    "ExtraValues.Ignore": EXTRA_IGNORE,
    "MissingField.Error": MISSING_ERROR,
    "MissingField.Ignore": MISSING_IGNORE,
    "MissingField.UseNull": MISSING_USE_NULL,
    "RelativePosition.FromStart": FROM_START,
    "RelativePosition.FromEnd": FROM_END,
}

