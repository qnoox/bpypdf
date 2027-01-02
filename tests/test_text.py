from __future__ import annotations

import struct

import pytest

from bpypdf import PdfReader
from samples import line, obj, pages


def read(content: str, **more) -> str:
    return PdfReader(pages(content, **more)).pages[0].extract_text()


def font(entries: str, **objects) -> dict:
    return {"more": {3: f"<</Type/Font{entries}>>", **{int(k[1:]): v for k, v in objects.items()}}}


def test_lines_words_and_kerning():
    assert read("BT /F1 12 Tf 72 700 Td (One) Tj 0 -14 Td (Two) Tj T* ET") == "One\nTwo"
    assert read("BT /F1 12 Tf 14 TL 72 700 Td (One) Tj T* (Two) Tj (Three) ' ET") == "One\nTwo\nThree"
    assert read("BT /F1 12 Tf 72 700 Td [(W)80(orl)-10(d)-600(peace)] TJ ET") == "World peace"
    assert read("BT /F1 12 Tf 72 700 Td (left) Tj 200 0 Td (right) Tj ET").split() == ["left", "right"]


def test_encodings():
    assert read(line("caf\\351 \\200 \\223q\\224")) == "café € “q”"
    differences = font("/Subtype/Type1/BaseFont/Helvetica/Encoding<</Differences[65/alpha/uni4E2D/u1F600 70/f_i]>>")
    assert read(line("ABCF"), **differences) == "α中😀fi"


def test_tounicode_maps():
    cmap = b"""begincmap 1 begincodespacerange <00> <FF> endcodespacerange
    2 beginbfchar <01> <0048> <02> <00660069> endbfchar
    2 beginbfrange <10> <12> <0061> <20> <21> [<0058> <D83DDE00>] endbfrange endcmap"""
    more = font("/Subtype/Type1/BaseFont/X/ToUnicode 50 0 R", _50=obj(cmap))
    assert read("BT /F1 12 Tf 72 700 Td <0102101112 2021> Tj ET", **more) == "HfiabcX😀"


def test_two_byte_fonts():
    more = font(
        "/Subtype/Type0/BaseFont/X/Encoding/Identity-H/DescendantFonts[50 0 R]/ToUnicode 51 0 R",
        _50="<</Type/Font/Subtype/CIDFontType2/BaseFont/X/DW 1000/W[1[500 600]]>>",
        _51=obj(b"1 begincodespacerange <0000> <FFFF> endcodespacerange 1 beginbfrange <0001> <0003> <65E5> endbfrange"),
    )
    r = PdfReader(pages("BT /F1 10 Tf 72 700 Td <000100020003> Tj ET", **more))
    assert r.pages[0].extract_text() == "日旦旧"
    (w,) = r.pages[0].extract_words()
    assert w.x1 - w.x0 == pytest.approx(21, abs=0.01)


def test_forms_xobjects_and_actual_text():
    more = {
        "page": "/Resources<</Font<</F1 3 0 R>>/XObject<</X 50 0 R>>>>",
        "more": {50: obj(line("inside", 0, 0).encode(), Subtype="/Form", BBox="[0 0 99 99]", Matrix="[1 0 0 1 72 500]")},
    }
    assert read(line("outside") + "q /X Do Q", **more) == "outside\ninside"
    assert read("/Span<</ActualText(real)>>BDC " + line("fake") + "EMC") == "real"


def test_rotated_text_reads_in_order():
    turned = "BT /F1 12 Tf 0 1 -1 0 300 100 Tm (up the page) Tj ET"
    p = PdfReader(pages(turned)).pages[0]
    assert p.extract_text() == "up the page"
    first, *_, last = p.extract_words()
    assert last.y0 > first.y0 and abs(first.x0 - last.x0) < 1


def test_word_boxes():
    p = PdfReader(pages(line("Hello big world", 100, 500, 20))).pages[0]
    words = p.extract_words()
    assert [w.text for w in words] == ["Hello", "big", "world"]
    assert words[0].x0 == 100 and words[0].size == 20 and words[0].font == "Helvetica"
    # Helvetica: H 722, e 556, l 222, l 222, o 556.
    assert words[0].x1 == pytest.approx(100 + 20 * 2.278, abs=0.01)
    assert words[0].y0 < 500 < words[0].y1 and words[0].x1 < words[1].x0
    assert len({w.line for w in words}) == 1


def test_layout_keeps_columns():
    rows = [("Item", "Qty", "Price"), ("Apple", "3", "1.20"), ("Pear", "12", "0.80")]
    text = "".join(line(c, 72 + 150 * i, 700 - 14 * n) for n, row in enumerate(rows) for i, c in enumerate(row))
    lines = PdfReader(pages(text)).pages[0].extract_text(extraction_mode="layout").splitlines()
    lines = [x for x in lines if x.strip()]
    assert [x.split() for x in lines] == [list(r) for r in rows]
    assert lines[0].index("Qty") == lines[1].index("3") == lines[2].index("12")


def test_search():
    r = PdfReader(pages(line("The Quick brown") + line("fox jumps", 72, 686), line("quick again")))
    hits = r.search("quick")
    assert [(h.page_number, h.text) for h in hits] == [(0, "Quick"), (1, "quick")]
    assert [h.text for h in r.search("Quick", case_sensitive=True)] == ["Quick"]
    (over,) = r.search("brown fox")
    assert len(over.rects) == 2 and over.rects[0][1] > over.rects[1][1]
    assert r.pages[1].search("fox") == [] and r.search("absent") == []
    assert len(r.search("quick", limit=1)) == 1
    word = next(w for w in r.pages[0].extract_words() if w.text == "Quick")
    assert hits[0].rects[0] == pytest.approx(word.rect, abs=0.01)


def test_an_empty_search_finds_nothing(reader):
    assert reader.search("") == [] == reader.search("   ")


def test_options(reader):
    p = reader.pages[0]
    assert p.extract_text(0, 90, orientations=(0,)) == "First page"
    with pytest.raises(ValueError):
        p.extract_text(extraction_mode="nice")


@pytest.mark.parametrize("content", [
    "BT /Nope 12 Tf (x) Tj ET", "BT (no font) Tj ET", "/F1 Tf Tj TJ ' \" Td Tm", "Q Q Q Q ET EMC EMC", "BT /F1 0 Tf (zero) Tj ET",
    "BT /F1 1e30 Tf 1e30 0 0 1e30 0 0 Tm (huge) Tj ET", "[ [ << (", "BI /W 5 ID xxxx", "\x00\xff\xfe binary \x80",
    "BT /F1 12 Tf 0 0 0 0 0 0 Tm (flat) Tj ET",
])  # fmt: skip
def test_odd_content_never_raises(content):
    p = PdfReader(pages(content)).pages[0]
    assert isinstance(p.extract_text(), str)
    p.extract_text(extraction_mode="layout")
    p.extract_words()
    p.search("x")


def truetype(cmaps: dict[tuple[int, int], bytes], glyphs: list[int | str], version: int = 0x20000) -> bytes:
    """A font with only the tables that lead from codes to names. A glyph is a number of the standard names, or a name."""
    own = [g for g in glyphs if isinstance(g, str)]
    indexes = [258 + own.index(g) if isinstance(g, str) else g for g in glyphs]
    post = struct.pack(">I28xH", version, len(glyphs)) + struct.pack(f">{len(glyphs)}H", *indexes)
    post += b"".join(bytes([len(g)]) + g.encode() for g in own)
    heads, body = b"", b""
    for (platform, encoding), table in cmaps.items():
        heads += struct.pack(">HHI", platform, encoding, 4 + 8 * len(cmaps) + len(body))
        body += table
    cmap = struct.pack(">HH", 0, len(cmaps)) + heads + body
    start = 12 + 32
    return (
        struct.pack(">IHHHH", 0x10000, 2, 0, 0, 0)
        + struct.pack(">4sIII", b"cmap", 0, start, len(cmap))
        + struct.pack(">4sIII", b"post", 0, start + len(cmap), len(post))
        + cmap
        + post
    )


def format_4(codes: dict[int, int], array: bool = False) -> bytes:
    """Every code is a segment of its own, by a distance or through the array of glyphs."""
    segments = [*sorted(codes.items()), (0xFFFF, 0)]
    n = len(segments)
    column = lambda values: struct.pack(f">{n}H", *values)  # noqa: E731
    deltas = [0 if array and c != 0xFFFF else (g - c) & 0xFFFF for c, g in segments]
    offsets = [2 * n if array and c != 0xFFFF else 0 for c, _ in segments]
    data = column(c for c, _ in segments) + b"\0\0" + column(c for c, _ in segments) + column(deltas) + column(offsets)
    data += column(g for _, g in segments) if array else b""
    return struct.pack(">HHHHHHH", 4, 14 + len(data), 0, 2 * n, 0, 0, 0) + data


def with_font(file: bytes, text: bytes, extra: str = "") -> str:
    more = font(
        f"/Subtype/TrueType/BaseFont/ABCDEF+Some/FirstChar 0/Widths[{'500 ' * 256}]/FontDescriptor 50 0 R{extra}",
        _50="<</Type/FontDescriptor/FontName/ABCDEF+Some/Flags 4/FontFile2 51 0 R>>",
        _51=obj(file),
    )
    return read(f"BT /F1 12 Tf 72 700 Td <{text.hex()}> Tj ET", **more)


NAMES = [0, 36, "eacute", "uni20AC", "f_i", "g17", 3]  # .notdef, A, é, €, fi, a name that says nothing, a space
TABLE_0 = struct.pack(">HHH", 0, 262, 0) + bytes([0, 1, 2, 3, 4, 5, 6]).ljust(256, b"\0")
TABLE_6 = struct.pack(">HHHHH5H", 6, 20, 0, 1, 5, 1, 2, 3, 4, 5)
CODES = {1: 1, 2: 2, 3: 3, 4: 4, 5: 5}


@pytest.mark.parametrize("cmaps", [
    {(1, 0): TABLE_0},
    {(1, 0): TABLE_6},
    {(3, 0): format_4(CODES)},
    {(3, 0): format_4({0xF000 + c: g for c, g in CODES.items()})},
    {(1, 0): TABLE_0[:6] + bytes(256), (3, 0): format_4({0xF000 + c: g for c, g in CODES.items()}, array=True)},
])  # fmt: skip
def test_letters_from_the_names_in_a_font(cmaps):
    """The PDF does not say what its codes mean, so the names of the glyphs do."""
    assert with_font(truetype(cmaps, NAMES), b"\x01\x02\x03\x04") == "Aé€fi"


def test_names_in_a_font_are_the_last_resort():
    some = truetype({(1, 0): struct.pack(">HHHHH3H", 6, 16, 0, 65, 3, 2, 5, 9)}, NAMES)
    # Code 65 is an é. The glyph of 66 has a name that says nothing, and 67 has no glyph: both stay as they were.
    assert with_font(some, b"ABC") == "éBC"
    assert with_font(some, b"ABC", "/Encoding/WinAnsiEncoding") == "ABC"
    assert with_font(truetype({(1, 0): TABLE_0}, NAMES, 0x30000), b"ABC") == "ABC"


def test_broken_tables_in_a_font():
    some = truetype({(3, 0): format_4(CODES, array=True), (1, 0): TABLE_6}, NAMES)
    for end in range(0, len(some), 3):
        with_font(some[:end], b"\x01\x02ABC")
        with_font(some[:end] + b"\xff" * (len(some) - end), b"\x01\x02ABC")
