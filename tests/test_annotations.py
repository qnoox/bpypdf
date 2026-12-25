from __future__ import annotations

import pytest

from bpypdf import PdfReader
from bpypdf.annotations import Ellipse, FreeText, Highlight, Line, Link, Polygon, PolyLine, Popup, Rectangle, Text
from bpypdf.generic import Fit

BOX = (50, 60, 150, 90)


def test_every_kind(writer, check):
    page = writer.pages[0]
    note = page.add_annotation(Text(rect=BOX, text="Hello ü", open=True, title_bar="Ada"))
    for a in (
        FreeText(text="On the page", rect=BOX, bold=True, font_size="20pt", font_color="00ff00", border_color=None),
        Line(p1=(1, 2), p2=(30, 4), text="line"), PolyLine(vertices=[(1, 1), (5, 9), (9, 2)]), Polygon(vertices=[(1, 1), (5, 9), (9, 2)]),
        Rectangle(BOX, interior_color="ff0000"), Ellipse(BOX), Highlight(rect=BOX), Popup(rect=BOX, parent=note),
        Link(rect=BOX, url="https://example.com"), Link(rect=BOX, target_page_index=2, fit=Fit.xyz(top=9)),
    ):  # fmt: skip
        writer.add_annotation(0, a)
    out = check(writer)
    got = [a.get_object() for a in out.pages[0]["/Annots"]]
    assert [a["/Subtype"] for a in got] == [
        "/Text", "/FreeText", "/Line", "/PolyLine", "/Polygon", "/Square", "/Circle", "/Highlight", "/Popup", "/Link", "/Link",
    ]  # fmt: skip
    assert got[0]["/Contents"] == "Hello ü" and got[0]["/T"] == "Ada" and got[0]["/Open"]
    assert "bold 20pt" in got[1]["/DS"] and "/BS" in got[1]
    assert list(got[2]["/L"]) == [1, 2, 30, 4] and list(got[3]["/Rect"]) == [1, 1, 9, 9]
    assert list(got[5]["/IC"]) == [1, 0, 0] and len(got[7]["/QuadPoints"]) == 8
    assert got[8].raw_get("/Parent") == out.pages[0]["/Annots"][0]
    assert got[10]["/Dest"][0] == out.pages[2].indirect_reference and got[10]["/Dest"][3] == 9


def test_highlighting_a_search_result(writer, check):
    (hit,) = writer.search("second page")
    for rect in hit.rects:
        writer.add_annotation(hit.page_number, Highlight(rect=rect))
    (a,) = check(writer).pages[1]["/Annots"]
    assert [float(v) for v in a.get_object()["/Rect"]] == pytest.approx(hit.rects[0], abs=0.001)


def test_removing(writer):
    page = writer.pages[0]
    page.add_annotation(Text(rect=BOX, text="gone"))
    page.add_annotation(Link(rect=BOX, url="https://example.com"))
    writer.remove_annotations("/Text")
    assert b"gone" not in writer.to_bytes() and len(PdfReader(writer.to_bytes()).pages[0].annotations) == 1
    writer.remove_annotations()
    assert not writer.pages[0].annotations


@pytest.mark.parametrize("make", [
    lambda: Link(rect=BOX), lambda: Link(rect=BOX, url="x", target_page_index=1), lambda: PolyLine(vertices=[(1, 1)]),
    lambda: Rectangle(BOX, interior_color="red"), lambda: Popup(rect=BOX, parent=Text(rect=BOX, text="")),
])  # fmt: skip
def test_mistakes(make):
    with pytest.raises(ValueError):
        make()
