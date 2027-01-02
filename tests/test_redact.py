"""Redaction. Every test looks for the words again in bpypdf, pypdf and PDFium, and in every string and
stream of the file, because a mistake here gives away what someone wanted to hide."""

from __future__ import annotations

import io
import re

import pypdf
import pytest
from pypdf.generic import ArrayObject, ByteStringObject, DictionaryObject, StreamObject, TextStringObject

from bpypdf import PdfReader, PdfWriter
from bpypdf.__main__ import main
from bpypdf.errors import RedactionError
from samples import FONT, form, line, obj, pages


def flat(text: str) -> str:
    return re.sub(r"\s+", " ", text).lower()


def everything(data: bytes) -> list[str]:
    """Every string and every decoded stream of a file, as an independent reader sees them."""
    r = pypdf.PdfReader(io.BytesIO(data))
    out: list[str] = []

    def walk(o: object) -> None:
        if isinstance(o, TextStringObject):
            out.append(str(o))
        elif isinstance(o, ByteStringObject):
            out.append(bytes(o).decode("latin-1"))
        elif isinstance(o, DictionaryObject):
            out.extend(o)
            for k in o:
                walk(o.raw_get(k))
        elif isinstance(o, ArrayObject):
            for x in list.__iter__(o):
                walk(x)
        elif isinstance(o, str):
            out.append(o)

    for num in range(1, int(r.trailer["/Size"])):
        o = r.get_object(num)
        walk(o)
        if isinstance(o, StreamObject) and o.get("/Subtype") != "/Image":
            b = o.get_data()
            out += [b.decode("latin-1"), b.decode("utf-16-be", "replace")]
    return out


def gone(w: PdfWriter, *words: str) -> PdfReader:
    """Saves the document and checks that nothing in it has the words."""
    data = w.to_bytes(compact=False)
    r = PdfReader(data)
    seen = [flat(t) for t in everything(data)]
    seen += [flat(p.extract_text()) for p in r.pages]
    seen += [flat(p.extract_text()) for p in pypdf.PdfReader(io.BytesIO(data)).pages]
    try:
        import pypdfium2
    except ImportError:
        pass
    else:
        seen += [flat(p.get_textpage().get_text_bounded()) for p in pypdfium2.PdfDocument(data)]
    for word in words:
        assert not [t[:200] for t in seen if flat(word) in t], word
    return r


def places(r: PdfReader, page: int = 0) -> list[tuple[str, float, float]]:
    return [(x.text, round(x.x0, 1), round(x.y0, 1)) for x in r.pages[page].extract_words()]


def wide(text: str) -> str:
    return "<" + text.encode("utf-16-be").hex() + ">"


WIDE = {
    "page": "/Resources<</Font<</F1 3 0 R/F2 50 0 R/F3 53 0 R>>>>",
    "more": {
        50: "<</Type/Font/Subtype/Type0/BaseFont/Some/Encoding/Identity-H/DescendantFonts[51 0 R]/ToUnicode 52 0 R>>",
        51: "<</Type/Font/Subtype/CIDFontType2/BaseFont/Some/CIDSystemInfo<</Registry(Adobe)/Ordering(Identity)/Supplement 0>>/DW 600>>",
        52: obj(b"begincmap 1 begincodespacerange<0000><FFFF>endcodespacerange 1 beginbfrange<0020><007e><0020>endbfrange endcmap"),
        53: "<</Type/Font/Subtype/Type0/BaseFont/Some/Encoding/Identity-V/DescendantFonts[51 0 R]/ToUnicode 52 0 R>>",
    },
}


@pytest.mark.parametrize(("content", "options"), [
    (line("Dear Ada Lovelace, hello there"), {}),
    ("BT /F1 12 Tf 72 700 Td [(Dear Ada) -250 (Love) 20 (lace, hel) -15 (lo there)] TJ ET", {}),
    ("BT /F1 12 Tf 72 700 Td (Dear A) Tj (da Love) Tj (lace,) Tj ( hello there) Tj ET", {}),
    ("BT /F1 12 Tf 14 TL 72 700 Td (Dear) ' (Ada Lovelace, hello) ' 3 1 (there Ada Lovelace now) \" ( end) Tj ET", {}),
    ("BT /F1 12 Tf 2 Tc 5 Tw 80 Tz 72 700 Td (Dear Ada Lovelace, hello there) Tj ET", {}),
    ("BT /F1 12 Tf 0 1 -1 0 300 300 Tm (Dear Ada Lovelace, hello there) Tj ET", {}),
    ("BT /F1 12 Tf .8 .6 -.6 .8 300 300 Tm (Dear Ada Lovelace, hello there) Tj ET", {}),
    ("BT /F1 12 Tf 3 Tr 72 700 Td (Dear Ada Lovelace, hello there) Tj ET", {}),
    ("BT /F1 12 Tf 72 700 Td (Dear Ada) Tj 0 -14 Td (Lovelace, hello there) Tj ET", {}),
    ("BT /F1 12 Tf 72 700 Td (Dear Ada Love-) Tj 0 -14 Td (lace, hello there) Tj ET", {}),
    ("BT /F1 12 Tf 72 700 Td (Dear ) Tj 60 0 Td (Lovelace, hello there) Tj -32 0 Td (Ada) Tj ET", {}),
    (line("Dear Ada Lovelace, hello there") + line("Dear Ada Lovelace, hello there", 72.3), {}),
    ("BT /F2 12 Tf 72 700 Td " + wide("Dear Ada Lovelace, hello there") + " Tj ET", WIDE),
    ("BT /F3 12 Tf 72 700 Td " + wide("Dear Ada Lovelace, hello there") + " Tj ET", WIDE),
    ("/Span <</ActualText(Ada Lovelace)>> BDC BT /F1 12 Tf 72 700 Td (A. L.) Tj ET EMC " + line("hello there", 200), {}),
    ("/Span /P0 BDC BT /F1 12 Tf 72 700 Td (Ada Lovelace) Tj ET EMC " + line("hello there", 200),
     {"page": "/Resources<</Font<</F1 3 0 R>>/Properties<</P0<</MCID 0/ActualText(Ada Lovelace)>>>>>>"}),
    ("/Figure <</Alt(Photo of Ada Lovelace)/MCID 3>> BDC 0 0 9 9 re f EMC " + line("hello there", 200), {}),
])  # fmt: skip
def test_words_leave_the_page(content, options):
    source = pages(content, **options)
    w = PdfWriter(clone_from=source)
    assert w.redact("ada  LOVELACE") >= 1
    r = gone(w, "Ada", "Lovelace")
    # What is left is where it was.
    left = places(r)
    assert left and {t[0] for t in left} <= {"Dear", ",", "hello", "there", "now", "end"}
    before = {(x, y) for _, x, y in places(PdfReader(source))}
    assert all(any(abs(x - a) < 0.11 and abs(y - b) < 0.11 for a, b in before) for t, x, y in left if t != ",")
    assert all(p.content.count(b"re") for p in r.pages)


def test_boxes():
    for fill, color in (((0, 0, 0), b"0 0 0 rg"), ((1, 0.5, 0), b"1 0.5 0 rg"), (None, None)):
        w = PdfWriter(clone_from=pages(line("Dear Ada")))
        assert w.redact("Ada", fill=fill) == 1
        content = gone(w, "Ada").pages[0].content
        assert color in content if color else b"re" not in content


def test_case_and_several_words():
    w = PdfWriter(clone_from=pages(line("Ada ada ADA Bob")))
    assert w.redact("ada", case_sensitive=True) == 1
    assert w.pages[0].extract_text() == "Ada ADA Bob"
    assert w.redact(["bob", "ada"]) == 3
    gone(w, "ada", "bob")
    assert w.redact("nothing") == 0


def test_forms_change_only_where_they_must():
    res = "/Resources<</Font<</F1 3 0 R>>/XObject<</Fm0 50 0 R/Fm1 52 0 R>>>>"
    more = {
        50: obj(
            line("Ada in a form", 0, 0).encode() + b"/Fm1 Do", Type="/XObject", Subtype="/Form", BBox="[0 0 300 300]", Resources=res[10:]
        ),
        52: obj(line("Deep Ada", 0, 50).encode(), Type="/XObject", Subtype="/Form", BBox="[0 0 300 300]"),
    }
    source = pages("q 1 0 0 1 72 600 cm /Fm0 Do Q", "q 2 0 0 2 72 100 cm /Fm0 Do Q", page=res, more=more)
    w = PdfWriter(clone_from=source)
    assert w.redact("Ada") == 4
    r = gone(w, "Ada")
    assert [flat(p.extract_text()) for p in r.pages] == ["in a form deep"] * 2
    # An area of one page leaves the other page alone.
    w = PdfWriter(clone_from=source)
    (hit, _) = w.pages[0].search("Ada")
    assert w.pages[0].redact(hit.rects) == 3
    assert [flat(p.extract_text()) for p in PdfReader(w.to_bytes()).pages] == ["in a form deep ada", "ada in a form deep ada"]


def test_what_pages_list_but_do_not_draw():
    """Programs often give all pages the same list of parts, so a part can stay after its page is clean."""
    fm = obj(line("Ada", 0, 0).encode(), Type="/XObject", Subtype="/Form", BBox="[0 0 99 99]", Resources="<</Font<</F1 3 0 R>>>>")
    source = pages("/Fm0 Do", line("Second"), page="/Resources 51 0 R", more={50: fm, 51: "<</Font<</F1 3 0 R>>/XObject<</Fm0 50 0 R>>>>"})
    w = PdfWriter(clone_from=source)
    w.pages[0].redact([(0, 0, 50, 50)])
    gone(w, "Ada")


EVERYWHERE = {
    "catalog": "/Outlines 50 0 R/PageLabels<</Nums[0<</P(Ada-)/S/D>>]>>/Names<</Dests<</Names[(Ada Lovelace)[10 0 R/Fit]]>>>>"
    "/Metadata 52 0 R/StructTreeRoot 53 0 R/PieceInfo<</X<</Private(Ada)>>>>",
    "page": "/Annots[55 0 R 56 0 R 57 0 R]/StructParents 0",
    "more": {
        50: "<</Type/Outlines/First 51 0 R/Last 51 0 R/Count 1>>",
        51: "<</Title(About Ada Lovelace's work)/Parent 50 0 R/Dest[10 0 R/Fit]>>",
        52: obj(b"<x><dc:title>Ada</dc:title><dc:title>Lovelace</dc:title></x>", Type="/Metadata", Subtype="/XML"),
        53: "<</Type/StructTreeRoot/K 54 0 R>>",
        54: "<</S/P/P 53 0 R/Pg 10 0 R/K 0/Alt(A picture of Ada Lovelace)>>",
        55: "<</Type/Annot/Subtype/Text/Rect[9 9 29 29]/Contents(Ask Ada Lovelace)/RC(<p>Ada <b>Lovelace</b></p>)>>",
        56: "<</Type/Annot/Subtype/Link/Rect[300 300 400 400]/A<</S/URI/URI(https://example.com/?q=Ada%20Lovelace)>>>>",
        57: "<</Type/Annot/Subtype/FreeText/Rect[300 500 500 600]/DA(/F1 12 Tf)/Contents(x)/AP<</N 58 0 R>>>>",
        58: obj(line("By Ada Lovelace", 5, 5).encode(), Type="/XObject", Subtype="/Form", BBox="[0 0 200 100]", Resources="<</Font<</F1 3 0 R>>>>"),
        59: "<</Title(Ada Lovelace)/Author(Someone)/Ada#20Lovelace(x)>>",
    },
    "trailer": "/Info 59 0 R",
}  # fmt: skip


def test_words_leave_everything_else():
    w = PdfWriter(clone_from=pages(line("Nothing here"), **EVERYWHERE))
    assert w.redact("Ada Lovelace") == 10
    r = gone(w, "Lovelace")
    assert r.metadata.title == "" and r.metadata.author == "Someone"
    assert r.outline[0].title == "About 's work"
    assert r.pages[0].extract_text() == "Nothing here"


def test_form_fields():
    w = PdfWriter(clone_from=form())
    w.update_page_form_field_values(None, {"name": "Ada Lovelace", "address.city": "London"})
    assert w.redact("Ada") >= 1
    assert gone(w, "Ada").get_form_text_fields()["name"] == " Lovelace"


def test_link_under_the_words_goes():
    link = "<</Type/Annot/Subtype/Link/Rect[70 695 110 715]/A<</S/URI/URI(https://example.com/a-person)>>>>"
    other = "<</Type/Annot/Subtype/Link/Rect[70 95 110 115]/A<</S/URI/URI(https://example.com/other)>>>>"
    w = PdfWriter(clone_from=pages(line("Ada"), page="/Annots[50 0 R 51 0 R]", more={50: link, 51: other}))
    w.redact("Ada")
    assert len(gone(w, "a-person").pages[0].annotations) == 1


def test_attachments_need_a_decision():
    def build() -> PdfWriter:
        w = PdfWriter(clone_from=pages(line("Dear Ada")))
        w.add_attachment("note.txt", b"from Ada")
        return w

    w = build()
    before = w.to_bytes()
    for call in (lambda: w.redact("Ada"), lambda: w.pages[0].redact([(0, 0, 9, 9)])):
        with pytest.raises(RedactionError, match="attachments"):
            call()
    assert w.to_bytes() == before
    assert w.redact("Ada", attachments="remove") == 1
    assert not gone(w, "Ada").attachments
    w = build()
    w.redact("Ada", attachments="keep")
    assert dict(w.attachments) == {"note.txt": [b"from Ada"]}


@pytest.mark.parametrize(("content", "options", "match"), [
    ("BT /F2 12 Tf 72 700 Td (Ada) Tj ET", {}, "page 1 has text in a font that the file does not have"),
    ("BT /F2 12 Tf 72 700 Td <00410064> Tj ET",
     {"page": WIDE["page"], "more": {**WIDE["more"], 50: "<</Type/Font/Subtype/Type0/BaseFont/Some/Encoding/Identity-H/DescendantFonts[51 0 R]>>"}},
     "without readable characters"),
    ("", {"catalog": "/Perms 50 0 R", "more": {50: obj(b"Dear Ada")}}, "object 50 holds the text"),
    ("", {"catalog": "/AcroForm<</Fields[50 0 R]>>", "more": {50: "<</FT/Btn/T(x)/V/Ada>>"}}, "form choice"),
])  # fmt: skip
def test_it_stops_when_it_is_not_sure(content, options, match):
    w = PdfWriter(clone_from=pages(line("Dear Ada") + content, **options))
    before = w.to_bytes()
    with pytest.raises(RedactionError, match=match):
        w.redact("Ada")
    assert w.to_bytes() == before
    if "font" in match:
        assert w.redact("Ada", unreadable="keep") == 1


def test_xfa_forms():
    more = {50: obj(b"<data><name>Ada</name></data>"), 51: "<</FT/Tx/T(name)/V(Ada)>>"}
    w = PdfWriter(clone_from=pages(line("x"), catalog="/AcroForm<</Fields[51 0 R]/XFA[(datasets) 50 0 R]>>", more=more))
    assert w.redact("Ada") == 2
    gone(w, "Ada")


# ---- Areas


def test_an_area_takes_all_kinds_of_things():
    annots = {
        50: "<</Type/Annot/Subtype/Text/Rect[80 690 100 710]/Contents(a secret note)/Popup 51 0 R>>",
        51: "<</Type/Annot/Subtype/Popup/Rect[400 690 500 710]/Parent 50 0 R>>",
        52: "<</Type/Annot/Subtype/Text/Rect[80 90 100 110]/Contents(another)>>",
    }
    shapes = "100 690 m 110 690 105 699 101 705 c h f 0 0 1 rg 60 680 400 40 re S 105 701 5 5 re f 90 0 m 90 800 l S "
    w = PdfWriter(
        clone_from=pages(shapes + line("Secret number 42") + line("Public", 72, 600), page="/Annots[50 0 R 51 0 R 52 0 R]", more=annots)
    )
    assert w.pages[0].redact([(70, 685, 200, 715)]) == 16
    r = gone(w, "secret")
    content = r.pages[0].content
    # The frame and the long line stay, the drawn letter and the small box go.
    assert content.count(b" S") + content.count(b"\nS") == 2 and b" c" not in content and b"105 701" not in content
    assert r.pages[0].extract_text() == "Public"
    assert [a.get_object()["/Contents"] for a in r.pages[0].annotations] == ["another"]


def test_characters_at_the_edge():
    w = PdfWriter(clone_from=pages(line("AAAAA") + line("BBBBB", 72, 688)))
    a = w.pages[0].extract_words()[0]
    step = (a.x1 - a.x0) / 5
    # Half of the second A, and nothing of the line below.
    assert w.pages[0].redact([(a.x0 + step * 1.5, 699, a.x0 + step * 2, 707)]) == 1
    assert w.pages[0].extract_text() == "A AAA\nBBBBB"
    # A thin stroke through the middle takes the characters too.
    assert w.pages[0].redact([(0, 702, 600, 702.1)]) == 4


def test_characters_without_a_width():
    """They all sit on one spot, which can be the very edge of an area."""
    thin = f"<</Type/Font/Subtype/Type1/BaseFont/Thin/FirstChar 65/LastChar 90/Widths[{'0 ' * 26}]>>"
    content = "BT /F2 12 Tf 55.948 700.1 Td [(AB) 1 (CD) 2 (EFG) -2 (HI) 1 (J) -7.3 (KLM) 3.1 (N)] TJ ET"
    source = pages(content, page="/Resources<</Font<</F2 50 0 R>>>>", more={50: thin})
    for x in (55.912, 55.924, 55.936, 55.948, 55.9481, 55.96):
        w = PdfWriter(clone_from=source)
        w.pages[0].redact([(x, 690, 56.5, 720)])
        assert len(w.pages[0].extract_text()) < 14


def test_fields_in_an_area():
    w = PdfWriter(clone_from=form())
    w.update_page_form_field_values(None, {"name": "Ada", "address.city": "London", "address.zip": "W1"})
    w.pages[0].redact([(72, 600, 272, 620)])
    r = gone(w, "Ada")
    assert set(r.get_form_text_fields(full_qualified_name=True)) == {"address.city", "address.zip"}
    w.pages[0].redact([(72, 520, 272, 540)])
    assert set(gone(w, "London").get_form_text_fields(full_qualified_name=True)) == {"address.zip"}


def test_texts_for_screen_readers():
    more = {
        50: "<</Type/StructTreeRoot/K 51 0 R>>",
        51: "<</S/Document/P 50 0 R/Pg 10 0 R/K[52 0 R 53 0 R]/Alt(secret and public)>>",
        52: "<</S/Span/P 51 0 R/K 0/ActualText(secret)>>",
        53: "<</S/Span/P 51 0 R/K<</Type/MCR/MCID 1/Pg 10 0 R>>/ActualText(public)>>",
    }
    content = f"/Span<</MCID 0>>BDC {line('S.')} EMC /Span<</MCID 1>>BDC {line('P.', 72, 500)} EMC"
    w = PdfWriter(clone_from=pages(content, catalog="/StructTreeRoot 50 0 R", more=more))
    w.pages[0].redact([(70, 690, 100, 715)])
    gone(w, "secret")
    assert "public" in everything(w.to_bytes(compact=False))


@pytest.mark.parametrize("areas", [[(1, 2, 3)], [("a", 0, 1, 1)], [], [(float("nan"), 0, 1, 1)], [(0, 0, 1e300, 1)]])
def test_wrong_areas(areas):
    w = PdfWriter(clone_from=pages(line("x")))
    with pytest.raises((ValueError, TypeError)):
        w.pages[0].redact(areas)


def test_wrong_options():
    w = PdfWriter(clone_from=pages(line("x")))
    for call in (
        lambda: w.redact(""),
        lambda: w.redact(["x", " "]),
        lambda: w.redact([]),
        lambda: w.redact("x", fill=(0, 0, 2)),
        lambda: w.redact("x", fill=(0, 0)),  # type: ignore[arg-type]
        lambda: w.redact("x", attachments="drop"),  # type: ignore[arg-type]
        lambda: w.redact("x", unreadable=True),  # type: ignore[arg-type]
    ):
        with pytest.raises(ValueError, match=r"word|text|fill|is one of"):
            call()
    assert w.pages[0].extract_text() == "x"


# ---- Pictures

Image = pytest.importorskip("PIL.Image")


def photo(mode: str, w: int = 99, h: int = 75):
    im = Image.new("RGB", (w, h))
    im.putdata([(60 + x * 2 % 190, 90 + y * 2, 100 + (x * y) % 150) for y in range(h) for x in range(w)])
    return im.convert(mode)


def with_image(im, content: str = "", **save) -> bytes:
    """A page with a picture of 1 point for each pixel, at 100, 100."""
    out = io.BytesIO()
    im.save(out, save.pop("format", "JPEG"), **save)
    kind = {"JPEG": "DCTDecode", "JPEG2000": "JPXDecode"}[Image.open(io.BytesIO(out.getvalue())).format]
    space = {"L": "Gray", "RGB": "RGB", "CMYK": "CMYK"}[im.mode]
    more = {
        50: obj(
            out.getvalue(),
            Type="/XObject",
            Subtype="/Image",
            Width=str(im.width),
            Height=str(im.height),
            ColorSpace=f"/Device{space}",
            BitsPerComponent="8",
            Filter="/" + kind,
        )
    }
    return pages(
        f"q {im.width} 0 0 {im.height} 100 100 cm /Im0 Do Q " + content,
        page="/Resources<</Font<</F1 3 0 R>>/XObject<</Im0 50 0 R>>>>",
        more=more,
    )


AREA = (120, 110, 160, 130)


def compare(source: bytes, block: int, dark: int = 12) -> bytes:
    """Redacts an area and compares the pixels: black inside, and nothing else changes beyond the block."""
    w = PdfWriter(clone_from=source)
    old = w.pages[0].images[0].image.convert("RGB")
    w.pages[0].redact([AREA])
    data = w.to_bytes()
    new = PdfReader(data).pages[0].images[0].image.convert("RGB")
    assert new.size == old.size
    left, right, top, low = AREA[0] - 100, AREA[2] - 100, old.height - (AREA[3] - 100), old.height - (AREA[1] - 100)
    near = 0
    for y in range(old.height):
        for x in range(old.width):
            p, q = old.getpixel((x, y)), new.getpixel((x, y))
            if left <= x < right and top <= y < low:
                assert max(q) <= dark, (x, y, q)
            elif not (
                left // block * block - 2 <= x < -(-right // block) * block + 2
                and top // block * block - 2 <= y < -(-low // block) * block + 2
            ):
                assert p == q, (x, y)
            else:
                near = max(near, *(abs(a - b) for a, b in zip(p, q, strict=True)) if block == 1 else (0,))
    assert near == 0
    return data


@pytest.mark.parametrize(("mode", "save", "block"), [
    ("RGB", {"quality": 92, "subsampling": 0}, 8),
    ("RGB", {"quality": 80, "subsampling": 1}, 16),
    ("RGB", {"quality": 75, "subsampling": 2}, 16),
    ("RGB", {"quality": 85, "subsampling": 2, "progressive": True}, 16),
    ("RGB", {"quality": 20, "subsampling": 0, "progressive": True, "optimize": True}, 8),
    ("RGB", {"quality": 85, "subsampling": 0, "restart_marker_blocks": 3}, 8),
    ("RGB", {"quality": 85, "keep_rgb": True}, 8),
    ("L", {"quality": 90}, 8),
    ("L", {"quality": 60, "progressive": True}, 8),
])  # fmt: skip
def test_jpeg_keeps_everything_outside(mode, save, block):
    compare(with_image(photo(mode), **save), block, dark=90)


def test_cmyk_jpeg():
    w = PdfWriter(clone_from=with_image(photo("CMYK"), quality=90))
    old = w.pages[0].images[0].image
    w.pages[0].redact([AREA])
    new = PdfReader(w.to_bytes()).pages[0].images[0].image
    assert new.mode == "CMYK" and new.getpixel((90, 5)) == old.getpixel((90, 5)) and new.getpixel((40, 55)) != old.getpixel((40, 55))


@pytest.mark.parametrize("size", [(8, 8), (16, 16), (17, 17), (1, 1), (64, 3)])
def test_jpeg_edges(size):
    """Padding repeats the last row and column, so it must not keep them."""
    w = PdfWriter(clone_from=with_image(photo("RGB", *size), quality=90))
    w.pages[0].redact([(100 + size[0] / 2, 90, 900, 900)])
    (image,) = PdfReader(w.to_bytes()).pages[0].images or (None,)
    if image:
        assert max(image.image.getpixel((size[0] - 1, size[1] - 1))) < 30


def raw(w: int, h: int, n: int, bits: int, rest: str) -> bytes:
    import random

    rnd = random.Random(w * n * bits)
    data = bytes(rnd.randrange(256) for _ in range((w * n * bits + 7) // 8 * h))
    more = {
        50: obj(data, Type="/XObject", Subtype="/Image", Width=str(w), Height=str(h), BitsPerComponent=f"{bits}{rest}"),
        51: obj(
            bytes(rnd.randrange(256) for _ in range(30 * 20)),
            Type="/XObject",
            Subtype="/Image",
            Width="30",
            Height="20",
            BitsPerComponent="8",
            ColorSpace="/DeviceGray",
        ),
    }
    return pages(f"q {w} 0 0 {h} 100 100 cm /Im0 Do Q", page="/Resources<</XObject<</Im0 50 0 R>>>>", more=more)


@pytest.mark.parametrize(("n", "bits", "rest"), [
    (1, 1, "/ColorSpace/DeviceGray"), (1, 2, "/ColorSpace/DeviceGray"), (1, 4, "/ColorSpace/DeviceGray"), (1, 8, "/ColorSpace/DeviceGray"),
    (1, 16, "/ColorSpace/DeviceGray"), (3, 8, "/ColorSpace/DeviceRGB"), (3, 4, "/ColorSpace/DeviceRGB"), (4, 8, "/ColorSpace/DeviceCMYK"),
    (1, 8, "/ColorSpace/DeviceGray/Decode[1 0]"), (1, 1, "/ColorSpace[/Indexed/DeviceRGB 1<FFFFFF000000>]"),
])  # fmt: skip
def test_plain_pixels(n, bits, rest):
    compare(raw(99, 75, n, bits, rest), 1, dark=0)


def test_masks_lose_the_shape():
    w = PdfWriter(clone_from=raw(60, 40, 3, 8, "/ColorSpace/DeviceRGB/SMask 51 0 R"))
    w.pages[0].redact([(110, 110, 130, 130)])
    page = pypdf.PdfReader(io.BytesIO(w.to_bytes())).pages[0]
    (name,) = page["/Resources"]["/XObject"]
    mask = page["/Resources"]["/XObject"][name]["/SMask"].get_data()
    # The mask has half the size, and is solid under the area.
    assert all(mask[y * 30 + x] == 255 for y in range(5, 15) for x in range(5, 15)) and mask[0] != 255


def test_inline_image():
    w = PdfWriter(clone_from=pages("q 4 0 0 2 100 100 cm BI /W 4 /H 2 /BPC 8 /CS /G ID abcdefgh EI Q"))
    w.pages[0].redact([(101, 100, 102, 102)])
    (image,) = PdfReader(w.to_bytes()).pages[0].images
    assert [image.image.getpixel((x, 0)) for x in range(4)] == [97, 0, 99, 100]


def test_covered_image_goes():
    w = PdfWriter(clone_from=with_image(photo("RGB")))
    w.pages[0].redact([(90, 90, 300, 300)])
    data = w.to_bytes()
    assert not PdfReader(data).pages[0].images and len(data) < 2000


def test_scan_with_a_text_layer():
    """The words are in the picture too, so a hit in the hidden text blackens the picture."""
    source = with_image(photo("RGB", 300, 300), "BT 3 Tr /F1 12 Tf 150 200 Td (Ada) Tj ET", quality=90)
    w = PdfWriter(clone_from=source)
    assert w.redact("Ada") == 1
    (image,) = gone(w, "Ada").pages[0].images
    assert max(image.image.getpixel((60, 197))) < 24 and min(image.image.getpixel((200, 100))) > 50


def test_fax_and_jpeg2000():
    from PIL import features

    bw = photo("L", 300, 200).point(lambda v: 255 if v > 150 else 0).convert("1")
    out = io.BytesIO()
    bw.save(out, "TIFF", compression="group4")
    tiff = Image.open(io.BytesIO(out.getvalue()))
    at, size = tiff.tag_v2[273][0], tiff.tag_v2[279][0]
    for black in ("true", "false"):
        fax = obj(out.getvalue()[at : at + size], Type="/XObject", Subtype="/Image", Width="300", Height="200", ColorSpace="/DeviceGray", BitsPerComponent="1",
                  Filter="/CCITTFaxDecode", DecodeParms=f"<</K -1/Columns 300/Rows 200/BlackIs1 {black}>>")  # fmt: skip
        compare(pages("q 300 0 0 200 100 100 cm /Im0 Do Q", page="/Resources<</XObject<</Im0 50 0 R>>>>", more={50: fax}), 1, dark=0)
    if features.check("jpg_2000"):
        compare(with_image(photo("RGB"), format="JPEG2000"), 1, dark=0)


def test_a_changed_picture_comes_back_after_an_error():
    """The fax image is changed first, and then the other one turns out to be unreadable."""
    out = io.BytesIO()
    photo("1").save(out, "TIFF", compression="group4")
    tiff = Image.open(io.BytesIO(out.getvalue()))
    at, size = tiff.tag_v2[273][0], tiff.tag_v2[279][0]
    fax = obj(out.getvalue()[at : at + size], Type="/XObject", Subtype="/Image", Width="99", Height="75", ColorSpace="/DeviceGray",
              BitsPerComponent="1", Filter="/CCITTFaxDecode", DecodeParms="<</K -1/Columns 99/Rows 75>>")  # fmt: skip
    other = obj(
        b"jbig2 data",
        Type="/XObject",
        Subtype="/Image",
        Width="9",
        Height="9",
        ColorSpace="/DeviceGray",
        BitsPerComponent="1",
        Filter="/JBIG2Decode",
    )
    draw = "q 99 0 0 75 100 100 cm /Im0 Do Q q 99 0 0 75 100 100 cm /Im1 Do Q"
    w = PdfWriter(clone_from=pages(draw, page="/Resources<</XObject<</Im0 50 0 R/Im1 51 0 R>>>>", more={50: fax, 51: other}))
    before = w.to_bytes()
    with pytest.raises(RedactionError, match="JBIG2"):
        w.pages[0].redact([AREA])
    assert w.to_bytes() == before


def test_jpeg_with_a_caption():
    im = photo("RGB")
    w = PdfWriter(clone_from=with_image(im, quality=90, comment=b"Photo by Ada Lovelace"))
    old = w.pages[0].images[0].image.tobytes()
    assert w.redact("ada lovelace") == 1
    (image,) = gone(w, "Lovelace").pages[0].images
    assert b"Lovelace" not in image.data and image.image.tobytes() == old


def test_unknown_picture_format():
    more = {
        50: obj(
            b"jbig2 data",
            Type="/XObject",
            Subtype="/Image",
            Width="9",
            Height="9",
            ColorSpace="/DeviceGray",
            BitsPerComponent="1",
            Filter="/JBIG2Decode",
        )
    }
    w = PdfWriter(clone_from=pages("9 0 0 9 100 100 cm /Im0 Do", page="/Resources<</XObject<</Im0 50 0 R>>>>", more=more))
    with pytest.raises(RedactionError, match="JBIG2"):
        w.pages[0].redact([(101, 101, 103, 103)])
    # Away from the picture, and over all of it, there is nothing to decode.
    w.pages[0].redact([(0, 0, 50, 50)])
    w.pages[0].redact([(0, 0, 200, 200)])
    assert not PdfReader(w.to_bytes()).pages[0].images


# ---- Around it


def test_encrypted_and_merged(tmp_path):
    w = PdfWriter(clone_from=pages(line("Dear Ada")))
    w.encrypt("pw")
    r = PdfReader(w.to_bytes(), password="pw")
    w = PdfWriter(clone_from=r)
    w.redact("Ada")
    w.append(r)
    # A document that was read before is not changed by what happens to its copy.
    assert [p.extract_text() for p in w.pages] == ["Dear", "Dear Ada"]


def test_command(tmp_path, capsys):
    (tmp_path / "a.pdf").write_bytes(pages(line("Dear Ada Lovelace")))
    a, b = str(tmp_path / "a.pdf"), str(tmp_path / "b.pdf")
    assert main(["redact", a, "ada lovelace", "-o", b]) == 0
    assert "redacted 1 place" in capsys.readouterr().err
    assert PdfReader(b).pages[0].extract_text() == "Dear"
    assert main(["redact", a, "Bob", "-o", b]) == 1


def test_fonts_keep_their_characters():
    """A name that is also in the font's own data does not stop anything."""
    w = PdfWriter(clone_from=pages(line("Info")))
    assert w.redact("Info") == 1
    assert FONT
