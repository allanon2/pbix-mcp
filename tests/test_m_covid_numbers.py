"""Number values as Power Query keeps them (audit N, N1-N10; pivot-studio #356's decimal half). Expected values from
the rules: a literal of more than 15 significant digits keeps its decimal beside its double (N4), a hex literal past
2^52 is a decimal (N2), `=` and `<` compare the doubles (N6), arithmetic gives a double (N7), Text.From writes a
decimal kind's decimal (N9), Precision.Decimal adds the decimals (N10)."""
from decimal import Decimal

from pbix_mcp.m import evaluate
from pbix_mcp.m.dates import number_source
from pbix_mcp.m.values import DoubleDecimal


def both(expr: str) -> tuple:
    v = evaluate(expr)
    assert isinstance(v, DoubleDecimal), (expr, v)
    return float(v), v.decimal


class TestLiterals:
    def test_n3_a_short_literal_is_an_int32_or_a_small_fraction(self):
        v = evaluate("123456789")
        assert type(v) is int and v == 123456789
        v = evaluate("12.75")
        assert type(v) is float and v == 12.75

    def test_n4_more_than_15_digits_keeps_the_decimal(self):
        assert both("9007199254740993") == (9007199254740992.0, Decimal("9007199254740993"))
        # The count of digits decides, not whether the double is exact.
        assert both("9007199254740992") == (9007199254740992.0, Decimal("9007199254740992"))
        assert both("0.1234567890123456") == (0.1234567890123456, Decimal("0.1234567890123456"))
        assert both("0001234567890123456") == (1234567890123456.0, Decimal("1234567890123456"))

    def test_n4_15_digits_or_fewer_is_a_double(self):
        for expr, want in (("123456789012345", 123456789012345), ("1.50000000000000000", 1.5),
                           ("1234567890", 1234567890), ("1.123456", 1.123456)):
            v = evaluate(expr)
            assert not isinstance(v, DoubleDecimal) and v == want, expr

    def test_n4_past_a_decimal_only_the_double(self):
        v = evaluate("100000000000000000000000000000")       # 1e29: past decimal's range, a Double
        assert type(v) is float and v == 1e29

    def test_n2_hex_past_2_to_52_is_a_decimal(self):
        assert evaluate("0x7FFFFFFF") == 2147483647
        v = evaluate("0x10000000000000")                  # 2^52: still a double
        assert not isinstance(v, DoubleDecimal) and v == 2 ** 52
        assert both("0x10000000000001") == (4503599627370497.0, Decimal(4503599627370497))
        assert both("0xFFFFFFFFFFFFFFFF") == (2.0 ** 64, Decimal(2 ** 64 - 1))
        assert both("0x1FFFFFFFFFFFFFFFF") == (2.0 ** 64, Decimal(2 ** 64 - 1))   # 17 digits wrap at 64 bits
        assert evaluate("0x10000000000000000") == 0


class TestCompare:
    def test_n6_equality_and_order_read_the_doubles(self):
        assert evaluate("9007199254740993 = 9007199254740992") is True
        assert evaluate("9007199254740993 <> 9007199254740992") is False
        assert evaluate("9007199254740993 > 9007199254740992") is False
        assert evaluate("0x20000000000001 = 9007199254740992") is True
        assert evaluate("List.Contains({9007199254740992}, 9007199254740993)") is True


class TestArithmetic:
    def test_n7_a_decimal_operand_gives_a_double(self):
        assert evaluate("Text.From(9007199254740993 + 0)") == "9007199254740992"
        assert evaluate("Text.From(9007199254740993 * 1)") == "9007199254740992"
        assert evaluate("Text.From(9007199254740993 - 1)") == "9007199254740991"
        assert evaluate("Text.From(0 + 0x20000000000001)") == "9007199254740992"

    def test_n7_whole_numbers_multiply_as_doubles(self):
        want = str(int(float(100000001) * float(100000001)))     # the doubles' product, not 10000000200000001
        assert want != "10000000200000001"
        assert evaluate("Text.From(100000001 * 100000001)") == want
        assert evaluate("Text.From(100000001 * 100000001 - 10000000200000000)") == str(
            int(float(want) - 10000000200000000.0))
        big = str(int(float(4503599627370497) + float(4503599627370497)))
        assert evaluate("Text.From(4503599627370497 + 4503599627370497)") == big   # decimals, added as doubles
        assert evaluate("2147483647 + 1") == 2147483648                            # Int32s add exactly

    def test_n8_negation_and_plus_keep_the_decimal(self):
        assert both("-9007199254740993") == (-9007199254740992.0, Decimal("-9007199254740993"))
        assert evaluate("Text.From(-9007199254740993)") == "-9007199254740993"
        assert evaluate("Text.From(+9007199254740993)") == "9007199254740993"
        assert evaluate("Text.From(- -9007199254740993)") == "9007199254740993"


class TestText:
    def test_n9_text_from_writes_the_decimal(self):
        assert evaluate("Text.From(9007199254740993)") == "9007199254740993"
        assert evaluate("Text.From(0x20000000000001)") == "9007199254740993"
        assert evaluate("Text.From(0xFFFFFFFFFFFFFFFF)") == "18446744073709551615"
        assert evaluate("Text.From(0.1234567890123456)") == "0.1234567890123456"
        assert evaluate("Text.From(1.000000000000000000)") == "1"

    def test_n9_source_text(self):
        assert number_source(DoubleDecimal(9007199254740992.0, Decimal("9007199254740993"))) == "9007199254740993"
        # A whole double within a long converts to a decimal exactly (no 15-digit rounding).
        assert number_source(9007199254740992.0) == "9007199254740992"
        assert number_source(1e20) == "100000000000000000000"


class TestDecimalPrecision:
    def test_n10_precision_decimal_adds_the_decimals(self):
        assert evaluate("Text.From(List.Sum({9007199254740993, 1}, Precision.Decimal))") == "9007199254740994"
        assert evaluate("Text.From(List.Sum({9007199254740993, 1}))") == "9007199254740992"

    def test_n10_a_fractional_sum_keeps_the_decimal_and_its_scale(self):
        # DecimalPrecision.Add is New(x.AsDecimal + y.AsDecimal): a Decimal, written with "G" (every digit of its
        # scale). A double's ToDecimal is exact when whole within a long, else .NET Framework's (decimal)double:
        # 15 significant digits, trailing zeros dropped, never an exponent (measured on the NUC, CLR 4.0.30319,
        # 2026-12-01: (decimal)1.5 + (decimal)1.5 = "3.0", 1.25 + 1.75 = "3.00", (decimal)1e20 =
        # "100000000000000000000", (decimal)1.5e-20 = "0.000000000000000000015", (decimal)123.456789012345678 =
        # "123.456789012346")
        def text(items: str) -> str:
            return evaluate(f"Text.From(List.Sum({{{items}}}, Precision.Decimal))")
        assert text("1.5, 1.5") == "3.0"
        assert text("1.25, 1.75") == "3.00"
        assert text("0.1, 1e15") == "1000000000000000.1"
        assert text("1e20, 0.5") == "100000000000000000000.5"
        assert text("1.5e-20, 0") == "0.000000000000000000015"
        assert text("123.456789012345678 + 0, 1") == "124.456789012346"    # a double: 15 digits
        assert text("123.456789012345678, 1") == "124.456789012345678"     # a literal's decimal (N4) kept
        assert text("1, 2") == "3"
        assert isinstance(evaluate("List.Sum({1.5, 1.5}, Precision.Decimal)"), DoubleDecimal)
        assert evaluate("List.Sum({1.5, 1.5}, Precision.Decimal)") == 3.0
