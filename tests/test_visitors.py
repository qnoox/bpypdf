"""The options and visitor functions of `extract_text()`, compared with pypdf."""

from __future__ import annotations

import io
import json

import pytest

import bpypdf
from bpypdf.generic import ContentStream
from samples import FONT, deflate, line, obj, pages

pypdf = pytest.importorskip("pypdf")

TURNED = line("upright", 50, 750) + "".join(
    f"q {m} 300 400 cm {line(t, 20, 0)} Q\n" for m, t in (("0 1 -1 0", "ninety"), ("-1 0 0 -1", "half"), ("0 -1 1 0", "other"))
) + line("bottom", 50, 50)  # fmt: skip


def both(content: str, **more):
    data = pages(content, **more)
    return pypdf.PdfReader(io.BytesIO(data)).pages[0], bpypdf.PdfReader(data).pages[0]


@pytest.mark.parametrize("sides", [0, 90, 180, 270, (0, 90), (0, 180, 270), (0, 90, 180, 270), ()])
def test_orientations(sides):
    theirs, ours = both(TURNED)
    want = theirs.extract_text(orientations=sides).split()
    assert ours.extract_text(orientations=sides).split() == want
    assert ours.extract_text(sides).split() == want and ours.extract_text("", "", sides).split() == want


def test_space_width():
    theirs, ours = both("BT /F1 10 Tf 72 700 Td (one) Tj 20 0 Td (two) Tj 21 0 Td (three) Tj ET")
    for width in (None, 50, 250, 500, 600, 1000):
        assert ours.extract_text(space_width=width) == theirs.extract_text(space_width=width), width
    assert ours.extract_text((0,), 1000.0) == ours.extract_text(space_width=1000)


def test_layout_options():
    ours = both(TURNED)[1]

    def layout(**options):
        return ours.extract_text(extraction_mode="layout", **options)

    assert layout(layout_mode_strip_rotated=True).split() == ["upright", "bottom"]
    assert len(layout().split()) == 5 == len(layout(layout_mode_strip_rotated=False).split())
    assert "\n\n" in layout() and "\n\n" not in layout(layout_mode_space_vertically=False)
    assert layout(layout_mode_font_height_weight=3).count("\n") < layout().count("\n")
    wide = layout(layout_mode_scale_weight=2.5).splitlines()
    assert next(x for x in wide if "ninety" in x).count(" ") > next(x for x in layout().splitlines() if "ninety" in x).count(" ")


def test_wrong_options():
    p = both("")[1]
    for bad in ({"orientations": "0"}, {"orientations": None}, {"space_width": "wide"}):
        with pytest.raises(TypeError):
            p.extract_text(**bad)
    for bad in ({"space_width": float("nan")}, {"space_width": 1e9}):
        with pytest.raises(ValueError):
            p.extract_text(**bad)
    with pytest.raises(ValueError):
        p.extract_text(extraction_mode="layout", layout_mode_scale_weight=0)
    with pytest.warns(UserWarning, match="layout_mode_magic"):
        p.extract_text(layout_mode_magic=3)


def record(page, **more):
    steps, texts = [], []
    text = page.extract_text(
        visitor_operand_before=lambda op, args, cm, tm: steps.append(("before", op, args, list(cm), list(tm))),
        visitor_operand_after=lambda op, args, cm, tm: steps.append(("after", op, args, list(cm), list(tm))),
        visitor_text=lambda text, cm, tm, font, size: (
            texts.append((text, list(cm), list(tm), font and font["/BaseFont"], size)) if text.strip() else None
        ),
        **more,
    )
    return text, steps, texts


STYLED = (
    "q 1 0 0 1 10 20 cm BT /F1 12 Tf 72 700 Td (Hello) Tj ( there) Tj /F2 9 Tf (bold) Tj 0 -14 Td [(ne)-20(xt)] TJ 14 TL (x) ' ET Q "
    + line("outside", 72, 100)
    + "/Fm0 Do 1 0 0 rg [1 2] 0 d /P <</MCID 3/A[1 (two) /three]>> BDC EMC BI /W 2 /H 1 /CS /G /BPC 8 ID ab EI"
)
PARTS = {
    "page": "/Resources<</Font<</F1 3 0 R/F2 51 0 R>>/XObject<</Fm0 52 0 R>>>>",
    "more": {
        51: FONT.replace("Helvetica", "Courier"),
        52: obj(
            line("inside", 5, 5).encode(), Type="/XObject", Subtype="/Form", BBox="[0 0 99 99]", Matrix="[2 0 0 2 9 9]",
            Resources="<</Font<</F1 3 0 R>>>>",
        ),
    },
}  # fmt: skip


def test_every_command_and_text_is_seen():
    theirs, ours = both(STYLED, **PARTS)
    a, b = record(theirs), record(ours)
    assert b[0] == ours.extract_text()
    assert [x[:2] for x in b[1]] == [x[:2] for x in a[1]]
    form = range(*(i for i, x in enumerate(b[1]) if x[1] == b"Do"))
    assert {tuple(b[1][i][3]) for i in form} == {(1, 0, 0, 1, 0, 0), (2, 0, 0, 2, 9, 9)}, "mapped to the page"
    for i, (mine, yours) in enumerate(zip(b[1], a[1])):
        assert i in form or mine[3] + mine[4] == pytest.approx([float(v) for v in yours[3] + yours[4]]), mine
        if mine[1] == b"INLINE IMAGE":
            assert mine[2]["data"].strip() == yours[2]["data"].strip() == b"ab"
            assert dict(mine[2]["settings"]) == {"/W": 2, "/H": 1, "/CS": "/G", "/BPC": 8}
        else:
            assert repr(mine[2]) == repr(yours[2]), mine
    assert [(t[0].split(), t[3], t[4]) for t in b[2]] == [(t[0].split(), t[3], t[4]) for t in a[2]]
    for mine, yours in zip(b[2], a[2]):
        assert "inside" in mine[0] or mine[1] + mine[2] == pytest.approx([float(v) for v in yours[1] + yours[2]]), mine


def test_text_by_position():
    """The usual reason for a visitor: leaving out headers and footers."""
    content = line("Header", 72, 760) + line("Body", 72, 400) + line("Footer", 72, 20)
    parts = []
    both(content)[1].extract_text(visitor_text=lambda text, cm, tm, font, size: parts.append(text) if 50 < tm[5] < 720 else None)
    assert "".join(parts).strip() == "Body"


def test_visitor_errors_reach_the_caller(reader):
    def stop(*_):
        raise KeyError("mine")

    with pytest.raises(KeyError, match="mine"):
        reader.pages[0].extract_text(visitor_text=stop)
    assert reader.pages[0].extract_text() == "First page"


def test_layout_ignores_visitors(reader, caplog):
    seen = []
    assert reader.pages[0].extract_text(extraction_mode="layout", visitor_text=seen.append).strip() == "First page"
    assert seen == [] and "ignored in layout mode" in caplog.text


def test_form_text():
    theirs, ours = both(STYLED, **PARTS)
    for page in (theirs, ours):
        form = page["/Resources"]["/XObject"]["/Fm0"]
        assert page.extract_xform_text(form) == "inside"
    with pytest.raises(ValueError):
        ours.extract_xform_text(ContentStream(b""))


def test_operations():
    theirs, ours = both(STYLED, **PARTS)
    a, b = theirs.get_contents().operations, ours.get_contents().operations
    assert [op for _, op in b] == [op for _, op in a]
    assert all(repr(x[0]) == repr(y[0]) for x, y in zip(a, b) if x[1] != b"INLINE IMAGE")


def test_changed_operations_are_written(check):
    w = bpypdf.PdfWriter(clone_from=pages(STYLED, **PARTS))
    page = w.pages[0]
    before = page.extract_text()
    content = page.get_contents()
    page.replace_contents(content)
    content.operations = content.operations
    page.replace_contents(content)
    assert page.extract_text() == before and len(page.images) == 1
    content.operations = [(args, op) for args, op in content.operations if op != b"Tj"]
    page.replace_contents(content)
    assert "Hello" not in page.extract_text() and "next" in page.extract_text()
    assert "Hello" not in check(w).pages[0].extract_text()
    page.replace_contents(None)
    assert page.extract_text() == "" and page.get_contents() is None


def test_a_stream_can_be_changed_in_place():
    w = bpypdf.PdfWriter(clone_from=pages(line("one")))
    w.pages[0].replace_contents([ContentStream(line("two").encode()), ContentStream(line("three", 72, 600).encode())])
    assert w.pages[0].extract_text() == "two\nthree"
    alone = ContentStream(w.pages[0]["/Contents"])
    alone.isolate_graphics_state()
    assert alone.operations[0][1] == b"q" and alone.operations[-1][1] == b"Q"
    with pytest.raises(TypeError):
        alone.operations = [([w.pages[0].indirect_reference], b"Do")]
        alone.get_data()


@pytest.mark.parametrize("content", [
    "BT (no font) Tj ET", "Q Q ET EMC", "[ [ << (", "BI /W 5 ID xxxx", "\x00\xff binary \x80 Tj", "(" * 200, "[" * 200, "/Fm0 Do", "BI",
])  # fmt: skip
def test_odd_content(content):
    page = bpypdf.PdfReader(pages(content)).pages[0]
    for got in (record(page)[0], page.extract_text(visitor_operand_after=print)):
        assert got == page.extract_text()
    if content.startswith("[["):
        # Writing back what could only be read in part would lose the rest.
        with pytest.raises(bpypdf.errors.LimitReachedError):
            _ = page.get_contents().operations
    else:
        assert isinstance(page.get_contents().operations, list)


def test_a_form_that_draws_itself_ends():
    loop = obj(line("again").encode() + b" /Fm0 Do", Type="/XObject", Subtype="/Form", BBox="[0 0 9 9]",
               Resources="<</Font<</F1 3 0 R>>/XObject<</Fm0 52 0 R>>>>")  # fmt: skip
    page = bpypdf.PdfReader(pages("/Fm0 Do", page="/Resources<</XObject<</Fm0 52 0 R>>>>", more={52: loop})).pages[0]
    assert record(page)[0] == "again"


def test_too_many_commands_are_refused():
    page = bpypdf.PdfReader(pages("", more={11: deflate(b"q Q " * 600_000)})).pages[0]
    with pytest.raises(bpypdf.errors.LimitReachedError):
        page.extract_text(visitor_operand_before=print)
    with pytest.raises(bpypdf.errors.LimitReachedError):
        _ = page.get_contents().operations
    assert page.extract_text() == "" and json.dumps(page.extract_text(visitor_text=print)) == '""'
