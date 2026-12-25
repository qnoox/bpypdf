from __future__ import annotations

import math

import pytest

from bpypdf import PageObject, PageRange, PaperSize, PdfReader, PdfWriter, Transformation, parse_pages
from samples import line, obj, pages


def spot(page, word: str) -> tuple[float, float]:
    """Where a word starts, as the page shows it before /Rotate."""
    w = next(w for w in page.extract_words() if w.text == word)
    return round(w.x0, 1), round(w.y0, 1)


def saved(w: PdfWriter) -> PdfReader:
    return PdfReader(w.to_bytes(), strict=True)


def test_rotate(writer):
    page = writer.pages[0]
    assert page.rotate(90).rotate(270).rotate(-90).rotation == 270
    with pytest.raises(ValueError):
        page.rotate(45)
    assert saved(writer).pages[0].rotation == 270


def test_transformation_matches_the_maths():
    t = Transformation().scale(2, 3).rotate(90).translate(5, 7)
    assert t.apply_on((1, 1)) == pytest.approx((2, 9))
    assert Transformation().rotate(30).apply_on((1, 0)) == pytest.approx((math.cos(math.pi / 6), 0.5))
    assert Transformation((1, 2, 3, 4, 5, 6)).matrix == ((1, 2, 0), (3, 4, 0), (5, 6, 1))
    assert Transformation().scale(sy=4).ctm == (4, 0, 0, 4, 0, 0)
    with pytest.raises(ValueError):
        Transformation().scale()


def test_transforming_moves_text(writer):
    page = writer.pages[0]
    x, y = spot(page, "First")
    page.add_transformation(Transformation().scale(0.5).translate(10, 20))
    assert spot(saved(writer).pages[0], "First") == pytest.approx((x / 2 + 10, y / 2 + 20), abs=0.11)


def test_scaling(writer):
    page = writer.pages[0]
    writer.add_uri(page, "https://example.com", (100, 100, 200, 200))
    x, y = spot(page, "First")
    page.scale_by(0.5)
    p = saved(writer).pages[0]
    assert (p.mediabox.width, p.mediabox.height) == (306, 396)
    assert spot(p, "First") == pytest.approx((x / 2, y / 2), abs=0.11)
    assert list(p.annotations[0]["/Rect"]) == [50, 50, 100, 100]
    page.scale_to(612, 792)
    assert spot(page, "First") == pytest.approx((x, y), abs=0.11)


@pytest.mark.parametrize("angle", [90, 180, 270])
def test_rotation_into_content(writer, angle):
    page = writer.pages[0]
    before = page.extract_text()
    page.rotate(angle).transfer_rotation_to_content()
    p = saved(writer).pages[0]
    size = (p.mediabox.width, p.mediabox.height)
    assert p.rotation == 0 and p.extract_text() == before
    assert size == ((612, 792) if angle == 180 else (792, 612))
    x, y = spot(p, "First")
    assert 0 <= x <= size[0] and 0 <= y <= size[1]


def test_merge_page_over_and_under(writer, check):
    stamp = PdfReader(pages(line("STAMP", 200, 400))).pages[0]
    writer.pages[0].merge_page(stamp)
    writer.pages[1].merge_page(stamp, over=False)
    a, b, _ = (p.extract_text() for p in check(writer).pages)
    assert a.split("\n") == ["First page", "STAMP"] and b.split("\n") == ["STAMP", "Second page"]


def test_merge_with_unbalanced_state(check):
    """The page leaves a transform and an open q behind; the stamp must not be affected."""
    w = PdfWriter(clone_from=pages("q 0.1 0 0 0.1 0 0 cm " + line("Body")))
    w.pages[0].merge_page(PdfReader(pages(line("STAMP", 200, 400))).pages[0])
    assert spot(saved(w).pages[0], "STAMP")[0] == 200
    check(w)


def test_merge_transformed_variants(writer):
    stamp = PdfReader(pages(line("STAMP", 100, 100))).pages[0]
    p = writer.pages
    p[0].merge_translated_page(stamp, 50, 60)
    p[1].merge_scaled_page(stamp, 2)
    p[2].merge_rotated_page(stamp, 90)
    base = spot(stamp, "STAMP")
    out = saved(writer).pages
    assert spot(out[0], "STAMP") == pytest.approx((base[0] + 50, base[1] + 60), abs=0.11)
    assert spot(out[1], "STAMP") == pytest.approx((base[0] * 2, base[1] * 2), abs=0.11)
    assert spot(out[2], "STAMP")[1] == pytest.approx(100, abs=0.11)


def test_stamping_every_page_stores_the_stamp_once(check):
    noise = bytes(33 + i * 7919 % 90 for i in range(30000)).replace(b"%", b"x").replace(b"(", b"x").replace(b")", b"x")
    stamp = PdfReader(pages(b"%" + noise + b"\n" + line("LOGO").encode())).pages[0]
    w = PdfWriter(clone_from=pages(*[line(f"Page {i}", 72, 300) for i in range(30)]))
    empty = len(w.to_bytes())
    for page in w.pages:
        page.merge_page(stamp)
    assert len(w.to_bytes()) - empty < 60_000
    assert all("LOGO" in p.extract_text() for p in check(w).pages)


def test_merge_same_resource_names(check):
    """Both pages call their font F1, but the fonts differ."""
    other = pages("BT /F1 12 Tf 72 300 Td <01> Tj ET", more={
        3: "<</Type/Font/Subtype/Type1/BaseFont/Helvetica/Encoding<</Differences[1/Euro]>>>>",
    })  # fmt: skip
    w = PdfWriter(clone_from=pages(line("Price")))
    w.pages[0].merge_page(PdfReader(other).pages[0])
    assert check(w).pages[0].extract_text().split("\n") == ["Price", "€"]


def test_expand(writer):
    big = PageObject.create_blank_page(width=1000, height=1000)
    writer.pages[0].merge_page(big, expand=True)
    assert (writer.pages[0].mediabox.width, writer.pages[0].mediabox.height) == (1000, 1000)


def test_content(writer, check):
    page = writer.pages[0]
    assert b"(First page) Tj" in page.content == page.get_contents().get_data()
    page.content = line("Replaced").encode()
    page.compress_content_streams()
    assert check(writer).pages[0].extract_text() == "Replaced"
    assert PageObject.create_blank_page(width=9, height=9).get_contents() is None


def test_shared_content_is_not_changed_on_other_pages(check):
    w = PdfWriter(clone_from=pages("", "", more={12: "<</Type/Page/Parent 2 0 R/Contents 11 0 R>>", 11: obj(line("Same").encode())}))
    w.pages[0].content = line("Mine").encode()
    assert [p.extract_text() for p in check(w).pages] == ["Mine", "Same"]


def test_user_unit_and_default_box():
    p = PdfReader(pages("", page="/UserUnit 2.5/MediaBox[0 0 0 0]")).pages[0]
    assert p.user_unit == 2.5 and p.mediabox.width > 0


def test_page_ranges():
    assert parse_pages("0, 2:4 ,-1", 6) == [0, 2, 3, 5]
    assert parse_pages("::2", 5) == [0, 2, 4]
    assert str(PageRange("1:5:2")) == "1:5:2" and PageRange("3").indices(9) == (3, 4, 1)
    assert PageRange(slice(None, 3)) == PageRange(":3") and hash(PageRange(":3")) == hash(PageRange(":3"))
    for bad in ("", "a", "1-3", "1:2:3:4", ":::", None):
        assert not PageRange.valid(bad)
    with pytest.raises(ValueError):
        parse_pages("9", 3)


def test_paper_sizes():
    assert PaperSize.A4.width == 595 and PaperSize.A4.height == 842
