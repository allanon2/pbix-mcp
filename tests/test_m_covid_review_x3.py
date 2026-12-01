"""Outside review of pivot-studio #105's covid batch (2026-12-01), area x3: number literals and decimal sums, Date.From's
time-zone overflow, the default culture's spelling, the refresh's rune attribute and the culture comparer. Expected
values are .NET Framework 4.8's on Windows 10.0.26300 (measured 2026-12-01) or Desktop's code, cited per test."""
import datetime as dt
import json
import os
import tempfile
import uuid

import pytest

from pbix_mcp.m import MError, evaluate
from pbix_mcp.m import culture_match as cm

UTC10 = dt.timezone(dt.timedelta(hours=10))


# --- A-S2 / A-N2: a literal past 28 places (N4; .NET's decimal.Parse rounds it to 28 places, measured) -----------
@pytest.mark.parametrize("token", ["1." + "0" * 29, "1." + "0" * 28 + "1", "0." + "9" * 29])
def test_a_literal_past_28_places_is_a_number(token):
    assert evaluate(token) == 1


def test_a_literal_past_28_places_in_the_shorthand_does_not_raise():
    from pbix_mcp.m.check import query_steps
    step = query_steps("let\n    x = 1." + "0" * 29 + "\nin\n    x", "en-US").steps[0]
    assert step.formula == "1"      # decimal.Parse gives 1.0000000000000000000000000000: not over 15 digits (N4)


# --- D-S1 / D-N4: Precision.Decimal's add is .NET's decimal add (N10), measured --------------------------------------
@pytest.mark.parametrize("a, b, dotnet", [
    ("1000000000000000000000000000", "0.1", "1000000000000000000000000000.1"),
    ("10000000000000000000000000000", "1", "10000000000000000000000000001"),
    ("0", "79228162514264337593543950335", "79228162514264337593543950335"),
    ("79228162514264337593543950335", "0.4", "79228162514264337593543950335"),
    ("79228162514264337593543950334", "0.5", "79228162514264337593543950334"),
    ("10000000000000000000000000000", "0.5", "10000000000000000000000000000"),
    ("10000000000000000000000000001", "0.5", "10000000000000000000000000002"),
    ("10000000000000000000000000000", "2.5", "10000000000000000000000000002"),
    ("10000000000000000000000000000", "0.51", "10000000000000000000000000001"),
    ("1000000000000000000000000000", "0.05", "1000000000000000000000000000.0"),
    ("1000000000000000000000000000", "0.15", "1000000000000000000000000000.2"),
    ("1000000000000000000000000000", "0.25", "1000000000000000000000000000.2"),
    ("12345678901234567890123456789", "0.5", "12345678901234567890123456790"),
])
def test_a_decimal_sum_is_dotnets(a, b, dotnet):
    assert evaluate(f"Text.From(List.Sum({{{a}, {b}}}, Precision.Decimal))") == dotnet


def test_a_decimal_sum_past_the_range_overflows():
    # .NET: OverflowException (measured); the add's overflow then takes the doubles' sum's sign (N10)
    assert evaluate("List.Sum({79228162514264337593543950335, 0.5}, Precision.Decimal)") == float("inf")


# --- D-S2 / D-N2: W6's ConvertTimeFromUtc clamps; #datetimezone's UTC must be in range (DTZV 153-165), measured --------
def test_date_from_past_the_calendar_clamps():
    assert evaluate("Date.From(#datetimezone(9999,12,31,23,0,0,0,0))", time_zone=UTC10) == dt.date(9999, 12, 31)
    assert evaluate("Date.From(#datetimezone(1,1,1,1,0,0,0,0))",
                    time_zone=dt.timezone(dt.timedelta(hours=-10))) == dt.date(1, 1, 1)


@pytest.mark.parametrize("expr", ["#datetimezone(1,1,1,0,0,0,14,0)", "#datetimezone(9999,12,31,23,0,0,-5,0)"])
def test_a_datetimezone_whose_utc_is_out_of_range_fails(expr):
    with pytest.raises(MError) as e:
        evaluate(expr)
    assert e.value.reason == "Expression.Error"
    assert e.value.message == ("The DateTimeZone operation failed because the resulting value falls outside the "
                               "range of allowed values.")
    assert evaluate(f'try Date.From({expr}) otherwise "caught"', time_zone=dt.timezone.utc) == "caught"


# --- D-N1: the default culture is a .NET name, case-insensitive (W2, C5) --------------------------------------------
def test_the_default_culture_in_any_case():
    q = 'Table.TransformColumnTypes(#table({"a"},{{"3/15/2024"}}),{{"a", type date}}){0}[a]'
    assert evaluate(q, culture="en-us") == dt.date(2024, 3, 15)


# --- D-O1: Section1's rune attribute is read when M is evaluated -----------------------------------------------------
@pytest.fixture
def bad_header_model(monkeypatch):
    from pbix_mcp import server
    from pbix_mcp.builder import PBIXBuilder
    b = PBIXBuilder("RunesHeader")
    b.add_table("Sales", [{"name": "a", "data_type": "Int64"}], rows=[{"a": 7}])
    path = os.path.join(tempfile.mkdtemp(), "runes.pbix")
    with open(path, "wb") as f:
        f.write(b.build())
    alias = f"runes-{uuid.uuid4().hex[:12]}"
    assert json.loads(server.pbix_open(path, alias))["success"]
    monkeypatch.setattr(server, "_read_datamashup_m_code",
                        lambda work_dir: '[CountSupplementaryCodePoints = "yes"] section Section1;\nshared Q = 1;')
    yield alias
    server.pbix_close(alias, force=True)


def test_an_invalid_rune_attribute_is_a_preview_error(bad_header_model):
    from pbix_mcp import server
    from pbix_mcp.refresh import _Metadata, preview_step
    _Metadata(server._ensure_open(bad_header_model))          # reading the metadata alone doesn't fail
    p = preview_step(bad_header_model, "1 + 1")
    assert p.kind == "error" and p.reason == "Expression.Error" and "CountSupplementaryCodePoints" in p.message


# --- C-S3 / C-N2: punctuation past 65,535 primary weights (measured keys and signs) ---------------------------------
def test_punctuation_past_65535_weights_compares():
    assert cm.compare("a" * 65536 + "-", "b", "en-US", False) == -1
    assert evaluate('Comparer.FromCulture("en-US")("' + "a" * 65536 + '-", "b")') == -1
    assert cm.compare("a" * 65534 + "-a", "a" * 65535 + "-", "", False) == 1    # the keys' words are equal (0002)
    assert cm.compare("a" * 65535 + "-a", "a" * 65536 + "-", "", False) == 1    # 0002 against FFFF in the keys
    assert cm.compare("a" * 65536 + "-a", "a" * 65537 + "-", "", False) == 1


@pytest.mark.parametrize("n, word", [(1, "fffe"), (255, "ff00"), (511, "fe00"), (65279, "0100"), (65533, "0002"),
                                     (65534, "0002"), (65535, "0002"), (65536, "ffff"), (131071, "0002")])
def test_the_keys_punctuation_word(n, word):
    assert cm.sort_key("a" * n + "-", "", False)[4].hex() == word + "8212"


# --- C-N1 / C-N3: the reviewers' strings and the case walk's alignment (measured signs) ------------------------------
def _dec(h):
    return "" if h == "-" else "".join(chr(int(x, 16)) for x in h.split())


def _rows():
    path = os.path.join(os.path.dirname(__file__), "fixtures", "culture_order_review.tsv")
    with open(path, encoding="utf-8") as f:
        return [pytest.param("" if c == "-" else c, o == "IgnoreCase", _dec(a), _dec(b), int(s), id=f"{g}{i}")
                for i, (g, c, o, a, b, s) in enumerate(ln.rstrip("\n").split("\t") for ln in f if not ln.startswith("#"))]


ROWS = _rows()


def test_row_count():
    assert len(ROWS) == 112


@pytest.mark.parametrize("culture, ignore_case, a, b, dotnet", ROWS)
def test_compare_as_dotnet(culture, ignore_case, a, b, dotnet):
    assert cm.compare(a, b, culture, ignore_case) == dotnet


# --- follow-ups: N4's decimal reader past 29 digits, N8's negation, N9's whole doubles, #datetimezone's offset -----------
def _parse_rows():
    path = os.path.join(os.path.dirname(__file__), "fixtures", "decimal_parse_net.tsv")
    with open(path, encoding="utf-8") as f:
        return [tuple(ln.rstrip("\n").split("\t")) for ln in f if not ln.startswith("#") and ln.strip()]


PARSE_ROWS = _parse_rows()


def test_decimal_parse_as_dotnet():
    from pbix_mcp.m.values import net_decimal
    assert len(PARSE_ROWS) == 326
    bad = [(t, net, d) for t, net in PARSE_ROWS
           for d in [net_decimal(t)] if ("FAIL" if d is None else format(d, "f")) != net]
    assert bad == []


def test_a_literal_past_96_bits_at_28_places_is_rounded_as_dotnet():
    # measured: decimal.Parse("7922816251426433759354395033.55") carries to 29 digits one place higher
    assert evaluate("Text.From(7922816251426433759354395033.55)") == "7922816251426433759354395034"


def test_negating_a_decimal_kind_keeps_every_digit():
    assert evaluate("Text.From(-79228162514264337593543950335)") == "-79228162514264337593543950335"
    assert evaluate("Text.From(-(1.0000000000000000000000000001))") == "-1.0000000000000000000000000001"


@pytest.mark.parametrize("expr, text", [
    ("1.2345678901234567e28 + 0", "12345678901234600000000000000"), ("-1.2345678901234567e28 + 0",
                                                                     "-12345678901234600000000000000"),
    ("1.2345678901234565e20 + 0", "123456789012346000000"), ("1e19 + 0", "10000000000000000000"),
    ("9.2233720368547758e18 + 0", "9223372036854780000"), ("1e29 + 0", "1E+29"), ("7.92281625142643e28 + 0",
                                                                                 "79228162514264300000000000000"),
    ("7.922816251426434e28 + 0", "7.9228162514264338E+28"),
])
def test_a_whole_double_past_15_digits_writes_its_decimal(expr, text):
    # measured (decimal)double; 9.2233720368547758E+18 is 2^63, not within a long: (decimal)double too
    assert evaluate(f"Text.From({expr})") == text


@pytest.mark.parametrize("oh, om, minutes", [(1, -30, 30), (-1, 30, -30), (1.5, 0, 90), (14, 0, 840), (-14, 0, -840),
                                              (0.01, 0, 0)])
def test_datetimezone_offsets_as_desktop(oh, om, minutes):
    v = evaluate(f"#datetimezone(2020,1,1,0,0,0,{oh},{om})")
    assert v.utcoffset() == dt.timedelta(minutes=minutes)


@pytest.mark.parametrize("oh, om", [(14, 1), (-14, -1), (15, 0), ("#nan", 0)])
def test_datetimezone_offsets_past_14_hours_fail(oh, om):
    with pytest.raises(MError) as e:
        evaluate(f"#datetimezone(2020,1,1,0,0,0,{oh},{om})")
    assert e.value.message.startswith("The DateTimeZone operation failed")
