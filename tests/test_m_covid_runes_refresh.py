"""The section document's [CountSupplementaryCodePoints = …] (audit K2, K17): read as Power Query reads a section
attribute (a literal; null says nothing; anything else fails the document), and threaded into the refresh, which
reads it from the pbix's Section1.m."""
import os
import tempfile
import uuid

import pytest

from pbix_mcp import server
from pbix_mcp.builder import PBIXBuilder
from pbix_mcp.m import MError, evaluate
from pbix_mcp.m.evaluate import section_counts_runes
from pbix_mcp.refresh import refresh_tables

EMOJI = "\U0001F600"
START = f'Text.Start("{EMOJI}ab", 2)'      # UTF-16 units: the emoji alone; runes: the emoji and "a"


def sec(attr: str, **kw):
    return evaluate(f"{attr} section Section1; shared Q = {START};", **kw)["Q"]


def test_attribute_values():
    assert sec("[CountSupplementaryCodePoints = true]") == EMOJI + "a"
    assert sec("[CountSupplementaryCodePoints = false]") == EMOJI
    assert sec("") == EMOJI
    assert sec("[CountSupplementaryCodePoints = null]") == EMOJI
    # null or absent leave the host's default; false overrides it
    assert sec("[CountSupplementaryCodePoints = null]", count_runes=True) == EMOJI + "a"
    assert sec("[Other = 1]", count_runes=True) == EMOJI + "a"
    assert sec("[CountSupplementaryCodePoints = false]", count_runes=True) == EMOJI


@pytest.mark.parametrize("value", ["1", '"true"', "{true}", "[a = true]"])
def test_attribute_not_a_logical_fails_the_document(value):
    with pytest.raises(MError) as e:
        sec(f"[CountSupplementaryCodePoints = {value}]")
    assert e.value.message == ("Module 'Section1' contains an invalid value for attribute "
                               "'CountSupplementaryCodePoints'.")


def test_section_text_header_alone():
    assert section_counts_runes("[CountSupplementaryCodePoints = true] section Section1;\nshared Q = 1 +;") is True
    assert section_counts_runes('// section\n[A = "section", CountSupplementaryCodePoints = false]\nsection S;') is False
    assert section_counts_runes("section Section1;\r\nshared Q = 1;") is None
    assert section_counts_runes("let a = 1 in a") is None
    assert section_counts_runes("") is None and section_counts_runes(None) is None


@pytest.fixture
def model():
    b = PBIXBuilder("Runes")
    b.add_table("T", [{"name": "s", "data_type": "String"}], rows=[{"s": "x"}])
    d = tempfile.mkdtemp()
    path = os.path.join(d, "runes.pbix")
    with open(path, "wb") as f:
        f.write(b.build())
    alias = f"runes-{uuid.uuid4().hex[:12]}"
    assert '"success":true' in server.pbix_open(path, alias)
    out = server.pbix_set_partition_m(alias, "T", f'#table({{"s"}}, {{{{{START}}}}})')
    assert '"success":true' in out, out
    yield alias
    server.pbix_close(alias, force=True)


@pytest.mark.parametrize("section, expected", [
    ("[CountSupplementaryCodePoints = true] section Section1;\r\nshared T = 1;", EMOJI + "a"),
    ("[CountSupplementaryCodePoints = false] section Section1;", EMOJI),
    ("section Section1;\r\nshared T = 1;", EMOJI),
    (None, EMOJI),
])
def test_refresh_reads_the_section_document(model, monkeypatch, section, expected):
    monkeypatch.setattr(server, "_read_datamashup_m_code", lambda work_dir: section)
    assert refresh_tables(model, ["T"]).tables == {"T": 1}
    assert server._get_dax_context(model)["tables"]["T"]["rows"] == [[expected]]
