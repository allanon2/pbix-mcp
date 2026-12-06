"""Desktop's enum types (pivot-studio #401): every IntEnumTypeValue whose members the library holds is exported as
``<G>.Type``, number with Number's identity, documented with its members by value (MD14, MD38)."""
import pytest

from pbix_mcp.m import MError, Refusal, evaluate

# Desktop's members by value (dotnet-mashup-src NewEnumValue; QuoteStyle's from its CreateEnumValue(0)/(1)); equal
# values keep declaration order (TextEncoding.cs: Utf16 before Unicode)
DESKTOP_ENUMS = {
    "BinaryEncoding": [('Base64', 0), ('Hex', 1)],
    "BufferMode": [('Eager', 1), ('Delayed', 2)],
    "Compression": [('None', -1), ('GZip', 0), ('Deflate', 1), ('Snappy', 2), ('Brotli', 3), ('LZ4', 4), ('Zstandard', 5)],
    "CsvStyle": [('QuoteAfterDelimiter', 0), ('QuoteAlways', 1)],
    "ExtraValues": [('List', 0), ('Error', 1), ('Ignore', 2)],
    "GroupKind": [('Local', 0), ('Global', 1)],
    "JoinAlgorithm": [('Dynamic', 0), ('PairwiseHash', 1), ('SortMerge', 2), ('LeftHash', 3), ('RightHash', 4),
                      ('LeftIndex', 5), ('RightIndex', 6)],
    "JoinKind": [('Inner', 0), ('LeftOuter', 1), ('RightOuter', 2), ('FullOuter', 3), ('LeftAnti', 4), ('RightAnti', 5),
                 ('LeftSemi', 6), ('RightSemi', 7)],
    "MissingField": [('Error', 0), ('Ignore', 1), ('UseNull', 2)],
    "Order": [('Ascending', 0), ('Descending', 1)],
    "Precision": [('Double', 0), ('Decimal', 1)],
    "QuoteStyle": [('None', 0), ('Csv', 1)],
    "TextEncoding": [('Utf16', 1200), ('Unicode', 1200), ('BigEndianUnicode', 1201), ('Windows', 1252), ('Ascii', 20127),
                     ('Utf8', 65001)],
}
FIELDS = "Documentation.Name,Documentation.Description,Documentation.LongDescription,Documentation.AllowedValues," \
         "Documentation.Category"


def ev(m):
    v = evaluate(m)
    return list(v) if isinstance(v, list) else v


@pytest.mark.parametrize("group", sorted(DESKTOP_ENUMS))
def test_the_enum_type_is_desktops(group):
    members = DESKTOP_ENUMS[group]
    assert ev(f'Text.Combine(Record.FieldNames(Value.Metadata({group}.Type)), ",")') == FIELDS
    assert ev(f"Value.Metadata({group}.Type)[Documentation.Name]") == f"{group}.Type"
    assert ev(f"List.Transform(Value.Metadata({group}.Type)[Documentation.AllowedValues], each _ + 0)") == \
        [v for _, v in members]
    assert ev(f"List.Transform(Value.Metadata({group}.Type)[Documentation.AllowedValues], "
              f"each Value.Metadata(_)[Documentation.Name])") == [f"{group}.{n}" for n, _ in members]
    assert ev(f"{group}.Type = type number") is True                            # HL4: Number's identity
    assert ev(f"Type.IsNullable({group}.Type)") is False
    assert ev(f"List.Count(Record.FieldNames(Value.Metadata(type nullable {group}.Type)))") == 5      # MD35
    for name, value in members:
        assert ev(f"{group}.{name}") == value


def test_compression_kinds_not_ported_are_refused():
    data = 'Binary.FromText("H4sIAAAAAAAAA8tIzcnJBwCGphA2BQAAAA==")'          # gzip of "hello"
    assert ev(f'Binary.Decompress({data}, Compression.GZip) = Text.ToBinary("hello")') is True
    for kind in ("None", "Snappy", "Brotli", "LZ4", "Zstandard"):           # Desktop decompresses these (Library.cs)
        with pytest.raises(Refusal, match=f"Compression.{kind} isn't supported yet"):
            ev(f"try Binary.Decompress({data}, Compression.{kind}) otherwise null")
    with pytest.raises(MError, match="compression type 99"):                 # not a kind at all: an error
        ev(f"Binary.Decompress({data}, 99)")
