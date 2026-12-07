"""DAX FORMAT's dates, times and cultures, as Power BI Desktop 2.157 formats them: oleaut32's VarFormat
(VarTokenizeFormatString + VarFormatFromTokens) at the LCID LocaleNameToLCID gives the culture's name (pivot-studio
#360). Measured, not read: oleaut32 is closed code, so every rule here is its answers, on Windows 10.0.26300
(docs/reverse-engineering/experiments/2026-12-07-dax-format-cultures/): Desktop's FORMAT equals VarFormat on 192 of
192 cells (12 cultures x 16 formats), and VarFormat's answers over every culture Windows lists and over pictures
generated at random are the differential this port is checked by.

- The culture: FORMAT's third argument, else the model's, else en-US. Its LCID is LocaleNameToLCID's: "" is the
  invariant culture (0x7F); a name Windows gives no LCID of its own (xx-YY, but also de-XX, which .NET resolves to
  German) is 0x1000, which VarFormat formats as Afar. A name whose LCID is 0 (zh-CHS, zh-CHT) formats in the host's
  own locale, and Thai in its Buddhist era: both refused.
- Named formats: Long Date, Short Date and Long Time render the locale's own patterns (GetDateFormat's syntax), with
  its names; General Date is the short date and the long time, less a zero part; Short Time is HH, the time separator,
  mm; Medium Time hh, the separator, mm and the designator (first where the locale's long time puts it first); Medium
  Date dd-mmm-yy but in nine languages, which have their own (_varformat_data.MEDIUM).
- A picture: VarFormat's tokens, case-insensitive, each run cut greedily into tokens (dddddddd is dddddd then dd, yyy
  is yy then y, the day of the year). "/" and ":" print the locale's separators; [..] is skipped; a picture with no
  token left is General Date. An hour is on the 24-hour clock unless a designator is attached to it: a designator
  attaches to the hour token before it and to every one after it; two attached put it back on the 24-hour clock,
  three print a day name (refused). AMPM prints the locale's designators (empty past 11 characters), AM/PM and A/P
  themselves in the case of their first letter. Day and month names are the locale's, but English in Chinese,
  Japanese and Korean; mmm drops an abbreviation's trailing ".".
- Numbers: the locale's decimal and thousands separators, grouped by three; Currency its symbol, digits and the
  positive and negative patterns Windows gives (ICURRENCY, INEGCURR)."""
from __future__ import annotations

from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal, localcontext
from typing import Any, NamedTuple, Optional

_EN_US = 0x409
AFAR = 0x1000           # LOCALE_CUSTOM_UNSPECIFIED: every name without an LCID formats as Afar (measured)
INVARIANT = 0x7F
# a picture's day and month names are English in these primary languages (zh, ja, ko); the named formats keep the
# locale's own (measured: ja-JP's "dddd" is Tuesday, its Long Date 2026年1月6日)
ENGLISH_PICTURE_NAMES = frozenset((0x04, 0x11, 0x12))
# the Thai Buddhist era (VarFormat prints 2569): not ported
# Thai: VarFormat prints its dates in the Buddhist era (6/1/2569, measured), not ported; its numbers are ordinary
DATES_REFUSED_LCIDS = frozenset((0x41E,))
MEDIUM_DEFAULT = "{dd}-{mmm}-{yy}"


class Locale(NamedTuple):
    lcid: int
    short: str
    long: str
    time: str
    am: str
    pm: str
    date_sep: str
    time_sep: str
    decimal: str
    thousand: str
    currency: str
    curr_digits: int
    curr_pos: int
    curr_neg: int
    days: tuple            # Monday..Sunday
    adays: tuple
    months: tuple
    amonths: tuple
    pdays: tuple           # the names a picture prints
    padays: tuple
    pmonths: tuple
    pamonths: tuple
    medium: str


def _data(data):
    if data is not None:
        return data
    from pbix_mcp.dax import _varformat_data as D
    return {"LOCALES": D.LOCALES, "LCID_BY_NAME": D.LCID_BY_NAME, "MEDIUM": D.MEDIUM}


_CACHE: dict = {}


class LocaleNameError(ValueError):
    """A name LocaleNameToLCID answers 0 for (ERROR_INVALID_PARAMETER): Desktop's FORMAT error, its text as Desktop's."""

    def __init__(self) -> None:
        super().__init__("The locale name specified in FORMAT is not supported because 'The parameter is incorrect.'.")


# LocaleNameToLCID on names it doesn't hold (Windows 10.0.26300, 2026-12-07, names.ps1 and cultures.tsv in the
# experiment folder; Desktop 2.157 gave en_US as en-US, " en-US" and zh-CHS its error, format-360.json):
# "_" is "-" (en_US, sr_Latn_RS, xx_YY); a well-formed name it doesn't know is 0x1000 (xx-YY, x-bogus, i-klingon,
# en-US-u-ca-gregory, en-123); 0 for a space, "." or "@", an empty subtag (-, en-, en--US, en-US_), and a first subtag
# of one letter, nine letters or digits (a, abcdefghi, 1234; "x" alone too, measured by Desktop: x-bogus is Afar). Other shapes weren't asked: refused. A sort suffix
# (de-DE_phoneb is 0x10407) isn't held: refused.
_BAD_CHARS = frozenset(" .@")
_SORTS = frozenset(("phoneb", "technl", "modern", "radstr", "stroke", "pronun", "tradnl", "unicod", "bopomo"))


def _lcid(culture: str, d) -> int:
    """LocaleNameToLCID's answer as measured: an LCID, 0 (Desktop's error), or -1 (a shape not measured: refused)."""
    name = culture.lower()
    got = d["LCID_BY_NAME"].get(name.replace("_", "-"))
    if got is not None:
        return got
    if any(ch in _BAD_CHARS for ch in name):
        return 0
    subtags = name.replace("_", "-").split("-")
    if any(t == "" for t in subtags):
        return 0
    first = subtags[0]
    if (first.isdigit() or (len(first) == 1 and (first not in "xi" or len(subtags) == 1))
            or (len(first) >= 9 and first.isalpha())):
        return 0
    well_formed = ((first.isascii() and first.isalpha() and 2 <= len(first) <= 3) or first in ("x", "i")) and all(
        t.isascii() and t.isalnum() and len(t) <= 8 for t in subtags[1:])
    # the pseudo-locales (qps-ploc is 0x501) aren't held: refused
    if not well_formed or first == "qps" or any(t in _SORTS for t in subtags[1:]):
        return -1
    return AFAR


def resolve(culture: Optional[str], data: Any = None) -> Optional[Locale]:
    """The locale FORMAT formats ``culture`` in, or None where it is refused. None (no culture at all) is en-US.
    Raises LocaleNameError where Desktop's FORMAT errs."""
    if data is None and culture in _CACHE:
        got = _CACHE[culture]
        if isinstance(got, LocaleNameError):
            raise LocaleNameError()
        return got
    if data is None and len(_CACHE) > 4096:      # a culture per row from a column: bounded
        _CACHE.clear()
    d = _data(data)
    if culture is None:
        lcid = _EN_US
    elif culture == "":
        lcid = INVARIANT
    else:
        lcid = _lcid(str(culture), d)
    if lcid == 0:
        if data is None:
            _CACHE[culture] = LocaleNameError()
        raise LocaleNameError()
    if lcid < 0 or lcid not in d["LOCALES"]:
        loc = None
    else:
        fields, days, adays, months, amonths = d["LOCALES"][lcid]
        english = (lcid & 0x3FF) in ENGLISH_PICTURE_NAMES
        en = d["LOCALES"][_EN_US]
        f = list(fields)
        loc = Locale(lcid, *f[:10], int(f[10]), int(f[11]), int(f[12]), days, adays, months, amonths,
                     en[1] if english else days, en[2] if english else adays,
                     en[3] if english else months, en[4] if english else amonths,
                     d["MEDIUM"].get(lcid, MEDIUM_DEFAULT))
    if data is None:
        _CACHE[culture] = loc
    return loc


# ---------------------------------------------------------------------------------------------------------- dates

def _dt(val) -> datetime:
    return val if isinstance(val, datetime) else datetime(val.year, val.month, val.day)


def _designator(loc: Locale, hour: int) -> str:
    d = loc.am if hour < 12 else loc.pm
    return "" if len(d) > 11 else d          # VarFormat's AMPM prints none past 11 characters (gu-IN, ug-CN)


def _windows_pattern(pat: str, v: datetime, loc: Locale) -> str:
    """A locale's own date or time pattern (GetDateFormat's syntax: d M y h H m s t, '' quoting), its names."""
    out, i, n = [], 0, len(pat)
    while i < n:
        c = pat[i]
        if c == "'":
            j = pat.find("'", i + 1)
            j = n if j < 0 else j
            out.append(pat[i + 1:j] if j > i + 1 else ("'" if j < n else ""))
            i = j + 1
            continue
        run = 1
        while i + run < n and pat[i + run] == c:
            run += 1
        if c == "d":
            out.append([str(v.day), f"{v.day:02d}", loc.adays[v.weekday()], loc.days[v.weekday()]][min(run, 4) - 1])
        elif c == "M":
            out.append([str(v.month), f"{v.month:02d}", loc.amonths[v.month - 1], loc.months[v.month - 1]][min(run, 4) - 1])
        elif c == "y":
            out.append(str(v.year % 100) if run == 1 else f"{v.year % 100:02d}" if run == 2 else str(v.year))
        elif c in "hH":
            h = v.hour if c == "H" else (v.hour % 12 or 12)
            out.append(str(h) if run == 1 else f"{h:02d}")
        elif c == "m":
            out.append(str(v.minute) if run == 1 else f"{v.minute:02d}")
        elif c == "s":
            out.append(str(v.second) if run == 1 else f"{v.second:02d}")
        elif c == "t":
            d = loc.am if v.hour < 12 else loc.pm
            out.append(d[:1] if run == 1 else d)
        else:
            out.append(pat[i:i + run])      # g (the era) prints as written (measured: la-VA, lo-LA)
        i += run
    return "".join(out)


def _general(v: datetime, loc: Locale) -> str:
    zero_day = (v.year, v.month, v.day) == (1899, 12, 30)
    midnight = (v.hour, v.minute, v.second) == (0, 0, 0)
    if zero_day:
        return _windows_pattern(loc.time, v, loc)
    if midnight:
        return _windows_pattern(loc.short, v, loc)
    return _windows_pattern(loc.short, v, loc) + " " + _windows_pattern(loc.time, v, loc)


def _medium_date(v: datetime, loc: Locale) -> str:
    return loc.medium.format(dd=f"{v.day:02d}", d=v.day, mm=f"{v.month:02d}", m=v.month,
                             mmm=loc.amonths[v.month - 1].rstrip("."), yy=f"{v.year % 100:02d}", yyyy=v.year)


def _medium_time(v: datetime, loc: Locale) -> str:
    hm = f"{(v.hour % 12 or 12):02d}{loc.time_sep}{v.minute:02d}"
    d = _designator(loc, v.hour)
    return d + " " + hm if loc.time.lstrip().startswith("t") else hm + " " + d


NAMED = frozenset(("general date", "long date", "medium date", "short date", "long time", "medium time", "short time"))


def named_date(v: datetime, name: str, loc: Locale) -> str:
    if name == "general date":
        return _general(v, loc)
    if name == "long date":
        return _windows_pattern(loc.long, v, loc)
    if name == "short date":
        return _windows_pattern(loc.short, v, loc)
    if name == "long time":
        return _windows_pattern(loc.time, v, loc)
    if name == "medium date":
        return _medium_date(v, loc)
    if name == "medium time":
        return _medium_time(v, loc)
    return f"{v.hour:02d}{loc.time_sep}{v.minute:02d}"          # short time


# token kinds
_LIT, _SEP_D, _SEP_T, _HOUR, _DESIG = "lit", "/", ":", "h", "desig"
_RUNS = {"d": (6, 5, 4, 3, 2, 1), "m": (4, 3, 2, 1), "y": (4, 2, 1), "h": (2, 1), "n": (2, 1), "s": (2, 1),
         "w": (2, 1), "q": (1,), "c": (1,)}


def _tokens(pic: str) -> list:
    """VarFormat's tokens of a date picture's first section: (kind, text)."""
    out: list = []
    i, n = 0, len(pic)
    while i < n:
        c = pic[i]
        low = pic[i:].lower()
        if c == ";":
            break
        if c == '"':
            j = pic.find('"', i + 1)
            j = n if j < 0 else j
            out.append((_LIT, pic[i + 1:j]))
            i = j + 1
            continue
        if c == "\\":
            out.append((_LIT, pic[i + 1:i + 2]))
            i += 2
            continue
        if c == "[":
            j = pic.find("]", i + 1)
            i = n if j < 0 else j + 1
            continue
        if low.startswith("ampm"):
            out.append((_DESIG, "ampm"))
            i += 4
            continue
        if low.startswith("am/pm"):
            out.append((_DESIG, "AM/PM" if c.isupper() else "am/pm"))
            i += 5
            continue
        if low.startswith("a/p"):
            out.append((_DESIG, "A/P" if c.isupper() else "a/p"))
            i += 3
            continue
        if low.startswith("ttttt"):
            out.append(("ttttt", ""))
            i += 5
            continue
        if c == "/":
            out.append((_SEP_D, c))
            i += 1
            continue
        if c == ":":
            out.append((_SEP_T, c))
            i += 1
            continue
        k = c.lower()
        if k in _RUNS:
            run = 1
            while i + run < n and pic[i + run].lower() == k:
                run += 1
            while run:
                size = next(s for s in _RUNS[k] if s <= run)
                out.append((k * size, ""))
                run -= size
                i += size
            continue
        out.append((_LIT, c))
        i += 1
    return out


def _leading_separator(fmt: str) -> bool:
    """An unquoted, unescaped "." or "," before the picture's first date token (quoted, escaped and bracketed text
    skipped as the tokenizer skips it)."""
    i = 0
    while i < len(fmt):
        c = fmt[i]
        if c == '"':
            j = fmt.find('"', i + 1)
            i = len(fmt) if j < 0 else j + 1
        elif c == "\\":
            i += 2
        elif c == "[":
            j = fmt.find("]", i + 1)
            i = len(fmt) if j < 0 else j + 1
        elif c in ".,":
            return True
        elif c.lower() in "dmyhnswqcta" or c in "/:":
            return False
        else:
            i += 1
    return False


def format_date(val, fmt: str, loc: Locale) -> Optional[str]:
    """FORMAT(date, fmt) in ``loc``: a named format or a picture; None where refused."""
    if loc.lcid in DATES_REFUSED_LCIDS:
        return None
    v = _dt(val)
    name = fmt.strip().lower()
    if name in NAMED:
        return named_date(v, name, loc)
    if _leading_separator(fmt):
        # a "." or "," before any date token makes VarFormat format the serial as a number (".ddddd" is
        # 46029.ddddd; "dd.mm" is a date; "\\.dd" and '"."dd' are .06, measured): not ported
        return None
    toks = _tokens(fmt)
    if not any(k != _LIT for k, _t in toks):
        return _general(v, loc) if not toks else "".join(t for _k, t in toks)
    # designators: each attaches to the hour token before it and to every one after it
    marks = [0] * len(toks)
    last_hour, pending = None, False
    for i, (k, _t) in enumerate(toks):
        if k in ("h", "hh"):
            if pending:
                marks[i] += 1       # every hour after a designator (measured: am/pmhhh is 01 then 1)
            last_hour = i
        elif k == _DESIG:
            if last_hour is not None:
                marks[last_hour] += 1
            pending = True
    if any(m >= 3 for m in marks):
        return None             # three designators on one hour print a day name (measured): not ported
    out = []
    prev = ""
    wd = (v.weekday() + 1) % 7          # Sunday 0
    doy = v.timetuple().tm_yday
    for i, (k, t) in enumerate(toks):
        if k == _LIT:
            out.append(t)
            continue
        if k == _SEP_D:
            out.append(loc.date_sep)
        elif k == _SEP_T:
            out.append(loc.time_sep)
        elif k == "c":
            out.append(_general(v, loc))
        elif k == "ddddd" or k == "dddddd":
            out.append(_windows_pattern(loc.short if k == "ddddd" else loc.long, v, loc))
        elif k == "ttttt":
            out.append(_windows_pattern(loc.time, v, loc))
        elif k == "d":
            out.append(str(v.day))
        elif k == "dd":
            out.append(f"{v.day:02d}")
        elif k == "ddd":
            out.append(loc.padays[v.weekday()])
        elif k == "dddd":
            out.append(loc.pdays[v.weekday()])
        elif k == "w":
            out.append(str(wd + 1))
        elif k == "ww":
            jan1 = (date(v.year, 1, 1).weekday() + 1) % 7
            out.append(str((doy - 1 + jan1) // 7 + 1))
        elif k == "q":
            out.append(str((v.month - 1) // 3 + 1))
        elif k == "y":
            out.append(str(doy))
        elif k == "yy":
            out.append(f"{v.year % 100:02d}")
        elif k == "yyyy":
            out.append(str(v.year))
        elif k in ("m", "mm") and prev in ("h", "hh"):
            out.append(str(v.minute) if k == "m" else f"{v.minute:02d}")
        elif k == "m":
            out.append(str(v.month))
        elif k == "mm":
            out.append(f"{v.month:02d}")
        elif k == "mmm":
            out.append(loc.pamonths[v.month - 1].rstrip("."))
        elif k == "mmmm":
            out.append(loc.pmonths[v.month - 1])
        elif k in ("h", "hh"):
            h = (v.hour % 12 or 12) if marks[i] == 1 else v.hour      # two: the 24-hour clock again
            out.append(str(h) if k == "h" else f"{h:02d}")
        elif k == "n":
            out.append(str(v.minute))
        elif k == "nn":
            out.append(f"{v.minute:02d}")
        elif k == "s":
            out.append(str(v.second))
        elif k == "ss":
            out.append(f"{v.second:02d}")
        elif k == _DESIG:
            pm = v.hour >= 12
            if t == "ampm":
                out.append(_designator(loc, v.hour))
            elif t in ("AM/PM", "am/pm"):
                s = "PM" if pm else "AM"
                out.append(s if t[0] == "A" else s.lower())
            else:
                s = "P" if pm else "A"
                out.append(s if t[0] == "A" else s.lower())
        if k not in (_SEP_D, _SEP_T):
            prev = k
    return "".join(out)


# -------------------------------------------------------------------------------------------------------- numbers

_NEG = ("({s}{n})", "-{s}{n}", "{s}-{n}", "{s}{n}-", "({n}{s})", "-{n}{s}", "{n}-{s}", "{n}{s}-", "-{n} {s}",
        "-{s} {n}", "{n} {s}-", "{s} {n}-", "{s} -{n}", "{n}- {s}", "({s} {n})", "({n} {s})")
_POS = ("{s}{n}", "{n}{s}", "{s} {n}", "{n} {s}")


def currency(val, loc: Locale) -> str:
    """The Currency named format: the locale's symbol, digits (half away from zero) and patterns; grouped by
    three with its number separators (measured: 914 of 914 cultures)."""
    q = Decimal(str(val)) if not isinstance(val, Decimal) else val
    with localcontext() as wide:        # a value past 28 digits formats whole (VarFormat: 1E27, measured)
        wide.prec = 1000
        q = q.quantize(Decimal(1).scaleb(-loc.curr_digits), ROUND_HALF_UP)
        ip, _, fp = f"{abs(q):f}".partition(".")     # abs() rounds to its context too
    groups = []
    while len(ip) > 3:
        groups.insert(0, ip[-3:])
        ip = ip[:-3]
    groups.insert(0, ip)
    n = loc.thousand.join(groups) + (loc.decimal + fp if loc.curr_digits else "")
    if q < 0:
        return _NEG[loc.curr_neg].format(s=loc.currency, n=n)
    return _POS[loc.curr_pos].format(s=loc.currency, n=n)


def format_number(val, fmt: str, loc: Locale) -> Optional[str]:
    """FORMAT(number, fmt) in ``loc``: Currency here, every other format by the engine's number formatter in the
    locale's separators."""
    if fmt.strip().lower() == "currency":
        return currency(val, loc)
    from pbix_mcp.dax.engine import _format_number
    v = val if isinstance(val, (int, Decimal)) else float(val)
    if isinstance(v, Decimal) and v == v.to_integral_value() and abs(v) < 2 ** 53:
        v = float(v)
    elif isinstance(v, Decimal):
        v = float(v)
    return _format_number(v, fmt, loc.thousand, loc.decimal)
