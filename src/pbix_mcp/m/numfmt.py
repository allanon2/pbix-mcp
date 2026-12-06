""".NET Framework 4.8's numeric formatting, as Power Query's Number.ToText calls it (pivot-studio #388).

Int32, Int64, Double and Decimal ``ToString(format, NumberFormatInfo)``: the standard formats (C, D, E, F, G, N, P, R,
X, with a precision) and custom formats (``0``, ``#``, ``.``, ``,``, ``%``, ``‰``, ``E0``, sections, quotes, escapes).
Ported from the CLR's native formatter (``COMNumber``, ``classlibnative/bcltype/number.cpp`` in dotnet/coreclr
v2.0.0, MIT; the code .NET Framework 4.8 runs), function by function under the same names. A double's digits are
the C runtime's ``_ecvt`` at 15 or 17 digits (x64), here its exact decimal rounded half away from zero; "R" checks
the 15 digits with the CLR's own ``NumberToDouble``, ported bit for bit. Every rule was checked by a differential
against the real API on the NUC (``docs/reverse-engineering/experiments/2026-12-07-number-format``).

The cultures are the four the M engine holds (``dtparse.CULTURE_DATA``), with the NumberFormatInfo .NET Framework
gives them on Windows 10 without user overrides (``CultureService.CreateCultureInfo``; dumped by that experiment's
``dump-nfi.ps1`` into ``nfi.tsv``).
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import MAX_EMAX, MIN_EMIN, ROUND_HALF_UP, Context, Decimal, localcontext
import math
import struct
from typing import Optional

BAD_FORMAT = "Format specifier was invalid."            # mscorlib Argument_BadFormatSpecifier


class NetFormatError(Exception):
    """System.FormatException, with its message."""


@dataclass(frozen=True)
class NumberFormatInfo:
    negative: str = "-"
    positive: str = "+"
    number_decimal: str = "."
    number_group: str = ","
    number_sizes: tuple[int, ...] = (3,)
    number_decimals: int = 2
    number_negative_pattern: int = 1
    currency: str = "$"
    currency_decimal: str = "."
    currency_group: str = ","
    currency_sizes: tuple[int, ...] = (3,)
    currency_decimals: int = 2
    currency_positive_pattern: int = 0
    currency_negative_pattern: int = 0
    percent: str = "%"
    per_mille: str = "‰"
    percent_decimal: str = "."
    percent_group: str = ","
    percent_sizes: tuple[int, ...] = (3,)
    percent_decimals: int = 2
    percent_positive_pattern: int = 1
    percent_negative_pattern: int = 1
    nan: str = "NaN"
    positive_infinity: str = "∞"
    negative_infinity: str = "-∞"


# nfi.tsv (measured on the NUC, 2026-12-07): "en" is en-US's data; en-AU writes a negative currency "-$1.00"
NUMBER_FORMAT_INFO: dict[str, NumberFormatInfo] = {
    "": NumberFormatInfo(currency="¤", percent_positive_pattern=0, percent_negative_pattern=0,
                         positive_infinity="Infinity", negative_infinity="-Infinity"),
    "en-US": NumberFormatInfo(),
    "en-AU": NumberFormatInfo(currency_negative_pattern=1),
    "en": NumberFormatInfo(),
}

_POS_CURRENCY = ("$#", "#$", "$ #", "# $")
_NEG_CURRENCY = ("($#)", "-$#", "$-#", "$#-", "(#$)", "-#$", "#-$", "#$-",
                 "-# $", "-$ #", "# $-", "$ #-", "$ -#", "#- $", "($ #)", "(# $)")
_POS_PERCENT = ("# %", "#%", "%#", "% #")
_NEG_PERCENT = ("-# %", "-#%", "-%#", "%-#", "%#-", "#-%", "#%-", "-% #", "# %-", "% #-", "% -#", "#- %")
_NEG_NUMBER = ("(#)", "-#", "- #", "#-", "# -")

INT32_PRECISION = 10
INT64_PRECISION = 19
DOUBLE_PRECISION = 15
DECIMAL_PRECISION = 29
_M64 = (1 << 64) - 1


class Number:
    """The NUMBER buffer: significant digits (no terminator), the decimal point's position, the sign."""
    __slots__ = ("digits", "scale", "sign", "precision")

    def __init__(self, digits: str, scale: int, sign: bool, precision: int) -> None:
        self.digits, self.scale, self.sign, self.precision = digits, scale, sign, precision


# --- making a NUMBER ------------------------------------------------------------------------------------------------

def _int_to_number(value: int, precision: int) -> Number:
    """Int32ToNumber / Int64ToNumber: every digit of |value|; zero has none."""
    digits = str(abs(value)) if value else ""
    return Number(digits, len(digits), value < 0, precision)


def decimal_to_number(d: Decimal) -> Number:
    """COMDecimal::DecimalToNumber: the 96-bit coefficient's digits (its trailing zeros kept), scale = their count
    less the decimal's scale; the sign bit as held (-0.00 has it)."""
    sign, coefficient, exponent = d.as_tuple()
    n = int("".join(map(str, coefficient))) if coefficient else 0
    scale = -exponent if isinstance(exponent, int) else 0
    if scale < 0:                                    # a positive exponent: .NET holds the whole value at scale 0
        n, scale = n * 10 ** (-scale), 0
    if n >= 1 << 96 or scale > 28:
        raise ValueError(f"not a System.Decimal: {d!r}")
    digits = str(n) if n else ""
    return Number(digits, len(digits) - scale, bool(sign), DECIMAL_PRECISION)


def _ecvt(value: float, precision: int) -> tuple[str, int]:
    """The C runtime's _ecvt(value, precision): exactly ``precision`` digits of |value| rounded half away from zero,
    and the decimal point's position. DoubleToNumber drops the digits of zero."""
    if value == 0:
        return "", 0
    # a context of its own: a copy of the caller's would carry its traps (FloatOperation) and exponent limits
    with localcontext(Context(prec=precision, rounding=ROUND_HALF_UP, Emax=MAX_EMAX, Emin=MIN_EMIN, traps=[])):
        r = +Decimal(abs(value))
    _, coefficient, exponent = r.as_tuple()
    digits = "".join(map(str, coefficient))
    return digits.ljust(precision, "0"), len(coefficient) + exponent


def _double_to_number(value: float, precision: int) -> Number:
    """DoubleToNumber; NaN and the infinities are the callers'."""
    digits, scale = _ecvt(value, precision)
    return Number(digits, scale, math.copysign(1.0, value) < 0, precision)


# --- NumberToDouble (the "R" round-trip check), bit for bit ---------------------------------------------------------

_P10 = (0xa000000000000000, 0xc800000000000000, 0xfa00000000000000, 0x9c40000000000000, 0xc350000000000000,
        0xf424000000000000, 0x9896800000000000, 0xbebc200000000000, 0xee6b280000000000, 0x9502f90000000000,
        0xba43b74000000000, 0xe8d4a51000000000, 0x9184e72a00000000, 0xb5e620f480000000, 0xe35fa931a0000000,
        0xcccccccccccccccd, 0xa3d70a3d70a3d70b, 0x83126e978d4fdf3c, 0xd1b71758e219652e, 0xa7c5ac471b478425,
        0x8637bd05af6c69b7, 0xd6bf94d5e57a42be, 0xabcc77118461ceff, 0x89705f4136b4a599, 0xdbe6fecebdedd5c2,
        0xafebff0bcb24ab02, 0x8cbccc096f5088cf, 0xe12e13424bb40e18, 0xb424dc35095cd813, 0x901d7cf73ab0acdc)
_P10_EXP = (4, 7, 10, 14, 17, 20, 24, 27, 30, 34, 37, 40, 44, 47, 50)
_P10_16 = (0x8e1bc9bf04000000, 0x9dc5ada82b70b59e, 0xaf298d050e4395d6, 0xc2781f49ffcfa6d4, 0xd7e77a8f87daf7fa,
           0xefb3ab16c59b14a0, 0x850fadc09923329c, 0x93ba47c980e98cde, 0xa402b9c5a8d3a6e6, 0xb616a12b7fe617a8,
           0xca28a291859bbf90, 0xe070f78d39275566, 0xf92e0c3537826140, 0x8a5296ffe33cc92c, 0x9991a6f3d6bf1762,
           0xaa7eebfb9df9de8a, 0xbd49d14aa79dbc7e, 0xd226fc195c6a2f88, 0xe950df20247c83f8, 0x81842f29f2cce373,
           0x8fcac257558ee4e2,
           0xe69594bec44de160, 0xcfb11ead453994c3, 0xbb127c53b17ec165, 0xa87fea27a539e9b3, 0x97c560ba6b0919b5,
           0x88b402f7fd7553ab, 0xf64335bcf065d3a0, 0xddd0467c64bce4c4, 0xc7caba6e7c5382ed, 0xb3f4e093db73a0b7,
           0xa21727db38cb0053, 0x91ff83775423cc29, 0x8380dea93da4bc82, 0xece53cec4a314f00, 0xd5605fcdcf32e217,
           0xc0314325637a1978, 0xad1c8eab5ee43ba2, 0x9becce62836ac5b0, 0x8c71dcd9ba0b495c, 0xfd00b89747823938,
           0xe3e27a444d8d991a)
_P10_16_EXP = (54, 107, 160, 213, 266, 319, 373, 426, 479, 532, 585, 638, 691, 745, 798, 851, 904, 957, 1010, 1064,
               1117)


def _mul32(a: int, b: int) -> int:
    return (a & 0xFFFFFFFF) * (b & 0xFFFFFFFF)


def _mul64_lossy(a: int, b: int, exp: int) -> tuple[int, int]:
    val = (_mul32(a >> 32, b >> 32) + (_mul32(a >> 32, b) >> 32) + (_mul32(a, b >> 32) >> 32)) & _M64
    if not val & 0x8000000000000000:
        val, exp = (val << 1) & _M64, exp - 1
    return val, exp


def number_to_double(number: Number) -> float:
    """NumberToDouble: the first 18 digits, scaled by the CLR's power-of-ten tables (two lossy multiplies)."""
    src = number.digits.lstrip("0")
    total = len(number.digits)
    remaining = len(src)
    if remaining == 0:
        bits = 0
    else:
        count = min(remaining, 9)
        remaining -= count
        val = int(src[:count])
        if remaining > 0:
            count = min(remaining, 9)
            remaining -= count
            mult = (_P10[count - 1] >> (64 - _P10_EXP[count - 1])) & 0xFFFFFFFF
            val = (_mul32(val, mult) + int(src[9:9 + count])) & _M64
        scale = number.scale - (total - remaining)
        absscale = abs(scale)
        if absscale >= 22 * 16:
            bits = 0x7FF0000000000000 if scale > 0 else 0
        else:
            exp = 64
            for mask, shift in ((0xFFFFFFFF00000000, 32), (0xFFFF000000000000, 16), (0xFF00000000000000, 8),
                                (0xF000000000000000, 4), (0xC000000000000000, 2), (0x8000000000000000, 1)):
                if not val & mask:
                    val, exp = (val << shift) & _M64, exp - shift
            index = absscale & 15
            if index:
                multexp = _P10_EXP[index - 1]
                exp += (-multexp + 1) if scale < 0 else multexp
                val, exp = _mul64_lossy(val, _P10[index + (15 if scale < 0 else 0) - 1], exp)
            index = absscale >> 4
            if index:
                multexp = _P10_16_EXP[index - 1]
                exp += (-multexp + 1) if scale < 0 else multexp
                val, exp = _mul64_lossy(val, _P10_16[index + (21 if scale < 0 else 0) - 1], exp)
            if val & (1 << 10):
                tmp = (val + ((1 << 10) - 1) + (((val & 0xFFFFFFFF) >> 11) & 1)) & _M64
                if tmp < val:
                    tmp, exp = (tmp >> 1) | 0x8000000000000000, exp + 1
                val = tmp
            exp += 0x3FE
            if exp <= 0:
                if exp == -52 and val >= 0x8000000000000058:
                    bits = 1
                elif exp <= -52:
                    bits = 0
                else:
                    bits = val >> (-exp + 11 + 1)
            elif exp >= 0x7FF:
                bits = 0x7FF0000000000000
            else:
                bits = ((exp << 52) + ((val >> 11) & 0x000FFFFFFFFFFFFF)) & _M64
    if number.sign:
        bits |= 0x8000000000000000
    return struct.unpack("<d", struct.pack("<Q", bits))[0]


# --- formatting a NUMBER --------------------------------------------------------------------------------------------

def round_number(number: Number, pos: int) -> None:
    """RoundNumber: half up at ``pos`` digits, trailing zeros dropped; a zero result loses its scale and sign."""
    d = number.digits
    i = min(max(pos, 0), len(d))
    if i == pos and i < len(d) and d[i] >= "5":
        while i > 0 and d[i - 1] == "9":
            i -= 1
        if i > 0:
            d = d[:i - 1] + chr(ord(d[i - 1]) + 1)
        else:
            number.scale += 1
            d, i = "1", 1
    else:
        while i > 0 and d[i - 1] == "0":
            i -= 1
        d = d[:i]
    if i == 0:
        number.scale = 0
        number.sign = False
    number.digits = d


def parse_format_specifier(fmt: str) -> tuple[str, int]:
    """ParseFormatSpecifier: (the standard format's letter, its precision or -1); ``""`` for a custom format. A
    letter takes at most two digits ("G100" is custom); an empty format is "G"."""
    if fmt:
        ch = fmt[0]
        if "A" <= ch <= "Z" or "a" <= ch <= "z":
            p, n = 1, -1
            if p < len(fmt) and "0" <= fmt[p] <= "9":
                n = ord(fmt[p]) - 48
                p += 1
                while p < len(fmt) and "0" <= fmt[p] <= "9":
                    n = n * 10 + ord(fmt[p]) - 48
                    p += 1
                    if n >= 10:
                        break
            if p == len(fmt):
                return ch, n
        return "", 0
    return "G", -1


def _upper(ch: str) -> str:
    return chr(ord(ch) & 0xFFDF)


def _exponent(value: int, exp_char: str, pos: Optional[str], neg: str, min_digits: int) -> str:
    """FormatExponent."""
    if value < 0:
        sign = neg
    else:
        sign = pos or ""
    return exp_char + sign + str(abs(value)).rjust(min_digits, "0")


def _next(dig: str, k: int) -> tuple[str, int]:
    """``*dig != 0 ? *dig++ : '0'``."""
    return (dig[k], k + 1) if k < len(dig) else ("0", k)


def _general(number: Number, max_digits: int, exp_char: str, dec: str, pos: str, neg: str,
             suppress_scientific: bool = False) -> str:
    """FormatGeneral."""
    out: list[str] = []
    dig_pos = number.scale
    scientific = False
    if not suppress_scientific and (dig_pos > max_digits or dig_pos < -3):
        dig_pos, scientific = 1, True
    dig, k = number.digits, 0
    if dig_pos > 0:
        while True:
            ch, k = _next(dig, k)
            out.append(ch)
            dig_pos -= 1
            if dig_pos <= 0:
                break
    else:
        out.append("0")
    if k < len(dig) or dig_pos < 0:
        out.append(dec)
        while dig_pos < 0:
            out.append("0")
            dig_pos += 1
        out.append(dig[k:])
    if scientific:
        out.append(_exponent(number.scale - 1, exp_char, pos, neg, 2))
    return "".join(out)


def _scientific(number: Number, max_digits: int, exp_char: str, dec: str, pos: str, neg: str) -> str:
    """FormatScientific."""
    dig = number.digits
    ch, k = _next(dig, 0)
    out = [ch]
    if max_digits != 1:
        out.append(dec)
    while max_digits > 1:
        ch, k = _next(dig, k)
        out.append(ch)
        max_digits -= 1
    e = 0 if not dig else number.scale - 1
    out.append(_exponent(e, exp_char, pos, neg, 3))
    return "".join(out)


def _fixed(number: Number, max_digits: int, sizes: Optional[tuple[int, ...]], dec: str, group: str) -> str:
    """FormatFixed: the integer digits (grouped when ``sizes`` is given), then ``max_digits`` decimals."""
    out: list[str] = []
    dig_pos = number.scale
    dig, k = number.digits, 0
    if dig_pos > 0:
        if sizes is not None:
            group_size = 0
            if sizes:
                index, count = 0, sizes[0]
                while dig_pos > count:
                    if sizes[index] == 0:
                        break
                    if index < len(sizes) - 1:
                        index += 1
                    count += sizes[index]
                group_size = 0 if count == 0 else sizes[0]
            index, digit_count = 0, 0
            dig_start = min(dig_pos, len(dig))
            rev: list[str] = []
            for i in range(dig_pos - 1, -1, -1):
                rev.append(dig[i] if i < dig_start else "0")
                if group_size > 0:
                    digit_count += 1
                    if digit_count == group_size and i != 0:
                        rev.append(group[::-1])
                        if index < len(sizes) - 1:
                            index += 1
                            group_size = sizes[index]
                        digit_count = 0
            out.append("".join(rev)[::-1])
            k = dig_start
        else:
            while True:
                ch, k = _next(dig, k)
                out.append(ch)
                dig_pos -= 1
                if dig_pos <= 0:
                    break
    else:
        out.append("0")
    if max_digits > 0:
        out.append(dec)
        while dig_pos < 0 and max_digits > 0:
            out.append("0")
            dig_pos += 1
            max_digits -= 1
        while max_digits > 0:
            ch, k = _next(dig, k)
            out.append(ch)
            max_digits -= 1
    return "".join(out)


def _pattern(fmt: str, number: Number, max_digits: int, sizes: tuple[int, ...], dec: str, group: str, neg: str,
             symbol: str = "", symbol_char: str = "") -> str:
    """FormatNumber, FormatCurrency, FormatPercent: a pattern's '#' is the fixed digits, '-' the negative sign, its
    symbol character the symbol."""
    out: list[str] = []
    for ch in fmt:
        if ch == "#":
            out.append(_fixed(number, max_digits, sizes, dec, group))
        elif ch == "-":
            out.append(neg)
        elif symbol_char and ch == symbol_char:
            out.append(symbol)
        else:
            out.append(ch)
    return "".join(out)


def number_to_string(number: Number, fmt: str, max_digits: int, nfi: NumberFormatInfo,
                     is_decimal: bool = False) -> str:
    """NumberToString: a standard format."""
    ftype = _upper(fmt)
    if ftype == "C":
        if max_digits < 0:
            max_digits = nfi.currency_decimals
        round_number(number, number.scale + max_digits)
        pattern = (_NEG_CURRENCY[nfi.currency_negative_pattern] if number.sign
                   else _POS_CURRENCY[nfi.currency_positive_pattern])
        return _pattern(pattern, number, max_digits, nfi.currency_sizes, nfi.currency_decimal, nfi.currency_group,
                        nfi.negative, nfi.currency, "$")
    if ftype == "F":
        if max_digits < 0:
            max_digits = nfi.number_decimals
        round_number(number, number.scale + max_digits)
        sign = nfi.negative if number.sign else ""
        return sign + _fixed(number, max_digits, None, nfi.number_decimal, "")
    if ftype == "N":
        if max_digits < 0:
            max_digits = nfi.number_decimals
        round_number(number, number.scale + max_digits)
        pattern = _NEG_NUMBER[nfi.number_negative_pattern] if number.sign else "#"
        return _pattern(pattern, number, max_digits, nfi.number_sizes, nfi.number_decimal, nfi.number_group,
                        nfi.negative)
    if ftype == "E":
        if max_digits < 0:
            max_digits = 6
        max_digits += 1
        round_number(number, max_digits)
        sign = nfi.negative if number.sign else ""
        return sign + _scientific(number, max_digits, fmt, nfi.number_decimal, nfi.positive, nfi.negative)
    if ftype == "G":
        enable_rounding = True
        if max_digits < 1:
            if is_decimal and max_digits == -1:
                max_digits = DECIMAL_PRECISION
                enable_rounding = False
            else:
                max_digits = number.precision
        if enable_rounding:
            round_number(number, max_digits)
        elif is_decimal and not number.digits:
            number.sign = False
        sign = nfi.negative if number.sign else ""
        return sign + _general(number, max_digits, chr(ord(fmt) - 2), nfi.number_decimal, nfi.positive,
                               nfi.negative, not enable_rounding)
    if ftype == "P":
        if max_digits < 0:
            max_digits = nfi.percent_decimals
        number.scale += 2
        round_number(number, number.scale + max_digits)
        pattern = (_NEG_PERCENT[nfi.percent_negative_pattern] if number.sign
                   else _POS_PERCENT[nfi.percent_positive_pattern])
        return _pattern(pattern, number, max_digits, nfi.percent_sizes, nfi.percent_decimal, nfi.percent_group,
                        nfi.negative, nfi.percent, "%")
    raise NetFormatError(BAD_FORMAT)


def _find_section(fmt: str, section: int) -> int:
    """FindSection: where the section starts, or 0 (the first) when it is missing or empty."""
    if section == 0:
        return 0
    i, n = 0, len(fmt)
    while True:
        ch = fmt[i] if i < n else ""
        i += 1
        if ch in ("'", '"'):
            while i < n:
                i += 1
                if fmt[i - 1] == ch:
                    break
        elif ch == "\\":
            if i < n:
                i += 1
        elif ch == ";":
            section -= 1
            if section != 0:
                continue
            if i < n and fmt[i] != ";":
                return i
            return 0
        elif ch == "":
            return 0


def number_to_string_format(number: Number, fmt: str, nfi: NumberFormatInfo) -> str:
    """NumberToStringFormat: a custom format."""
    n = len(fmt)

    def at(j: int) -> str:
        return fmt[j] if j < n else ""

    section = _find_section(fmt, 2 if not number.digits else 1 if number.sign else 0)
    while True:                                              # ParseSection
        digit_count, decimal_pos, first_digit, last_digit = 0, -1, 0x7FFFFFFF, 0
        scientific, percent, permille = False, 0, 0
        thousand_pos, thousand_count, thousand_seps, scale_adjust = -1, 0, False, 0
        src = section
        while True:
            ch = at(src)
            src += 1
            if ch == "" or ch == ";":
                break
            if ch == "#":
                digit_count += 1
            elif ch == "0":
                if first_digit == 0x7FFFFFFF:
                    first_digit = digit_count
                digit_count += 1
                last_digit = digit_count
            elif ch == ".":
                if decimal_pos < 0:
                    decimal_pos = digit_count
            elif ch == ",":
                if digit_count > 0 and decimal_pos < 0:
                    if thousand_pos >= 0:
                        if thousand_pos == digit_count:
                            thousand_count += 1
                            continue
                        thousand_seps = True
                    thousand_pos = digit_count
                    thousand_count = 1
            elif ch == "%":
                percent += 1
                scale_adjust += 2
            elif ch == "‰":
                permille += 1
                scale_adjust += 3
            elif ch in ("'", '"'):
                while src < n:
                    src += 1
                    if fmt[src - 1] == ch:
                        break
            elif ch == "\\":
                if src < n:
                    src += 1
            elif ch in ("E", "e"):
                if at(src) == "0" or (at(src) in ("+", "-") and at(src + 1) == "0"):
                    src += 1
                    while at(src) == "0":
                        src += 1
                    scientific = True
        if decimal_pos < 0:
            decimal_pos = digit_count
        if thousand_pos >= 0:
            if thousand_pos == decimal_pos:
                scale_adjust -= thousand_count * 3
            else:
                thousand_seps = True
        if number.digits:
            number.scale += scale_adjust
            pos = digit_count if scientific else number.scale + digit_count - decimal_pos
            round_number(number, pos)
            if not number.digits:
                src = _find_section(fmt, 2)
                if src != section:
                    section = src
                    continue
        else:
            number.sign = False
            number.scale = 0
        break

    first_digit = decimal_pos - first_digit if first_digit < decimal_pos else 0
    last_digit = decimal_pos - last_digit if last_digit > decimal_pos else 0
    if scientific:
        dig_pos, adjust = decimal_pos, 0
    else:
        dig_pos = max(number.scale, decimal_pos)
        adjust = number.scale - decimal_pos
    src = section
    dig, k = number.digits, 0

    seps: list[int] = []                                     # thousandsSepPos, used from the end
    sizes = nfi.number_sizes
    if thousand_seps:
        if not sizes:
            thousand_seps = False
        else:
            index, total = 0, sizes[0]
            group_size = total
            total_digits = dig_pos + (adjust if adjust < 0 else 0)
            num_digits = max(first_digit, total_digits)
            while num_digits > total:
                if group_size == 0:
                    break
                seps.append(total)
                if index < len(sizes) - 1:
                    index += 1
                    group_size = sizes[index]
                total += group_size

    out: list[str] = []
    if number.sign and section == 0:
        out.append(nfi.negative)
    decimal_written = False

    def put_digit(c: str) -> None:
        out.append(c)
        if thousand_seps and dig_pos > 1 and seps and dig_pos == seps[-1] + 1:
            out.append(nfi.number_group)
            seps.pop()

    while True:
        ch = at(src)
        src += 1
        if ch == "" or ch == ";":
            break
        if adjust > 0 and ch in ("#", "0", "."):
            while adjust > 0:
                c, k = _next(dig, k)
                put_digit(c)
                dig_pos -= 1
                adjust -= 1
        if ch in ("#", "0"):
            if adjust < 0:
                adjust += 1
                c = "0" if dig_pos <= first_digit else ""
            else:
                if k < len(dig):
                    c, k = dig[k], k + 1
                else:
                    c = "0" if dig_pos > last_digit else ""
            if c:
                put_digit(c)
            dig_pos -= 1
        elif ch == ".":
            if dig_pos != 0 or decimal_written:
                continue
            if last_digit < 0 or (decimal_pos < digit_count and k < len(dig)):
                out.append(nfi.number_decimal)
                decimal_written = True
        elif ch == "‰":
            out.append(nfi.per_mille)
        elif ch == "%":
            out.append(nfi.percent)
        elif ch == ",":
            pass
        elif ch in ("'", '"'):
            while src < n and fmt[src] != ch:
                out.append(fmt[src])
                src += 1
            if src < n:
                src += 1
        elif ch == "\\":
            if src < n:
                out.append(fmt[src])
                src += 1
        elif ch in ("E", "e"):
            if scientific:
                sign: Optional[str] = None
                i = 0
                nxt = at(src)
                if nxt == "0":
                    i += 1
                elif nxt == "+" and at(src + 1) == "0":
                    sign = nfi.positive
                elif nxt == "-" and at(src + 1) == "0":
                    pass
                else:
                    out.append(ch)
                    continue
                src += 1
                while at(src) == "0":
                    src += 1
                    i += 1
                i = min(i, 10)
                e = 0 if not number.digits else number.scale - decimal_pos
                out.append(_exponent(e, ch, sign, nfi.negative, i))
                scientific = False
            else:
                out.append(ch)
                if at(src) in ("+", "-"):
                    out.append(fmt[src])
                    src += 1
                while at(src) == "0":
                    out.append("0")
                    src += 1
        else:
            out.append(ch)
    return "".join(out)


# --- the types' ToString(format, provider) --------------------------------------------------------------------------

def _c_string(fmt: str) -> str:
    """The native code reads the format as a NUL-terminated string."""
    return fmt.split("\0", 1)[0]


def format_int(value: int, fmt: str, nfi: NumberFormatInfo, precision: int) -> str:
    """COMNumber::FormatInt32 (precision 10) and FormatInt64 (19)."""
    fmt = _c_string(fmt)
    ch, digits = parse_format_specifier(fmt)
    up = _upper(ch) if ch else ""
    if up == "G" and digits > 0:
        return number_to_string(_int_to_number(value, precision), ch, digits, nfi)
    if up in ("G", "D"):
        text = str(abs(value)).rjust(max(digits, 1), "0")
        return nfi.negative + text if value < 0 else text
    if up == "X":
        bits = value & ((1 << (32 if precision == INT32_PRECISION else 64)) - 1)
        # Int32ToHexStr / Int64ToHexStr: at least ``digits`` hex digits (a set high half writes the low half in 8)
        return format(bits, "X" if ch == "X" else "x").rjust(max(digits, 1), "0")
    number = _int_to_number(value, precision)
    if ch:
        return number_to_string(number, ch, digits, nfi)
    return number_to_string_format(number, fmt, nfi)


def format_double(value: float, fmt: str, nfi: NumberFormatInfo) -> str:
    """COMNumber::FormatDouble."""
    fmt = _c_string(fmt)
    ch, digits = parse_format_specifier(fmt)
    up = _upper(ch) if ch else ""
    if math.isnan(value):
        return nfi.nan
    if math.isinf(value):
        return nfi.positive_infinity if value > 0 else nfi.negative_infinity
    if up == "R":
        number = _double_to_number(value, DOUBLE_PRECISION)
        if number_to_double(number) == value:
            return number_to_string(number, "G", DOUBLE_PRECISION, nfi)
        return number_to_string(_double_to_number(value, 17), "G", 17, nfi)
    precision = DOUBLE_PRECISION
    if (up == "E" and digits > 14) or (up == "G" and digits > 15):
        precision = 17
    number = _double_to_number(value, precision)
    if ch:
        return number_to_string(number, ch, digits, nfi)
    return number_to_string_format(number, fmt, nfi)


def format_decimal(value: Decimal, fmt: str, nfi: NumberFormatInfo) -> str:
    """COMNumber::FormatDecimal."""
    fmt = _c_string(fmt)
    number = decimal_to_number(value)
    ch, digits = parse_format_specifier(fmt)
    if ch:
        return number_to_string(number, ch, digits, nfi, True)
    return number_to_string_format(number, fmt, nfi)


# --- (decimal)double -----------------------------------------------------------------------------------------------

def decimal_from_double(value: float) -> Optional[Decimal]:
    """VarDecFromR8, what .NET Framework's ``(decimal)double`` calls (dotnet/coreclr v2.0.0 ``palrt/decconv.cpp``,
    MIT): the double scaled by a power of ten in double arithmetic to a 15-digit integer, rounded half to even on
    the double's remainder, then scaled back exactly. None where .NET raises OverflowException (past 2^96)."""
    bits = struct.unpack("<Q", struct.pack("<d", value))[0]
    sign, iexp = bits >> 63, ((bits >> 52) & 0x7FF) - 1022
    if iexp < -94:
        return Decimal(0)
    if iexp > 96:
        return None
    dbl = abs(value)
    power = 14 - ((iexp * 19728) >> 16)
    if power >= 0:
        power = min(power, 28)
        dbl = dbl * 10.0 ** power
    elif power != -1 or dbl >= 1e15:
        dbl = dbl / 10.0 ** -power
    else:
        power = 0
    if dbl < 1e14 and power < 28:
        dbl *= 10
        power += 1
    mant = int(dbl)
    rest = dbl - float(mant)
    if rest > 0.5 or (rest == 0.5 and mant & 1):
        mant += 1
    if mant == 0:
        return Decimal(0)
    if power < 0:
        mant *= 10 ** -power
        if mant >> 96:
            return None
        power = 0
    else:
        lmax = min(power, 14)
        for cur in (8, 4, 2, 1):
            if cur <= lmax and mant % 10 ** cur == 0:
                mant //= 10 ** cur
                power -= cur
                lmax -= cur
    return Decimal((sign, tuple(int(c) for c in str(mant)), -power))
