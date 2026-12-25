"""Draws pages with PDFium, the engine in Chrome, to see that they still look the same."""

from __future__ import annotations

import pytest
from PIL import ImageChops, ImageStat

import bpypdf
from bpypdf import PdfReader, PdfWriter
from conftest import CORPUS
from samples import form, line, pages
from test_corpus import EACH, PASSWORDS

pdfium = pytest.importorskip("pypdfium2")


def draw(data: bytes, password: str | None = None, limit: int = 4) -> list:
    pdf = pdfium.PdfDocument(data, password=password)
    pdf.init_forms()
    if pdf.formenv:
        # Without the blue that marks fields on screen.
        pdfium.raw.FPDF_SetFormFieldHighlightAlpha(pdf.formenv, 0)
    return [pdf[i].render(scale=0.6).to_pil().convert("RGB") for i in range(min(len(pdf), limit))]


def difference(a, b) -> float:
    assert a.size == b.size
    return sum(ImageStat.Stat(ImageChops.difference(a, b)).mean)


@EACH
def test_saved_files_look_the_same(name):
    data = (CORPUS / name).read_bytes()
    for password in (PASSWORDS.get(name, ""), "asdfzxcv"):
        r = PdfReader(data)
        if not r.is_encrypted or r.decrypt(password):
            break
    try:
        before = draw(data, password or None)
    except pdfium.PdfiumError:
        pytest.skip("PDFium cannot open the original")
    w = PdfWriter()
    w.append(r)
    assert before
    for a, b in zip(before, draw(w.to_bytes(compact=True))):
        assert difference(a, b) < 0.01


def test_flattening_looks_like_the_form():
    w = PdfWriter(clone_from=form())
    w.fill({"name": "Ada Lovelace", "agree": True, "city": "London", "zip": "12345", "colour": "blue"})
    (before,) = draw(w.to_bytes())
    assert w.flatten() == 5
    (after,) = draw(w.to_bytes())
    assert difference(before, after) < 0.5  # Smoothing at the edges; without the fields it is 1.0.


def test_rotation_moved_into_the_content_looks_the_same(writer):
    for angle in (90, 180, 270):
        w = PdfWriter(clone_from=pages(line("Turn me", 100, 600, 40) + "50 50 200 90 re f"))
        w.pages[0].rotate(angle)
        (before,) = draw(w.to_bytes())
        w.pages[0].transfer_rotation_to_content()
        (after,) = draw(w.to_bytes())
        assert difference(before, after) < 1.5


def test_a_transformed_stamp_lands_where_it_should():
    stamp = PdfReader(pages("0 0 100 100 re f")).pages[0]
    w = PdfWriter(clone_from=pages("0.5 0 0 0.5 0 0 cm 1 0 0 rg"))
    w.pages[0].merge_transformed_page(stamp, bpypdf.Transformation().scale(2).translate(100, 300))
    (image,) = draw(w.to_bytes())
    dark = [image.getpixel((int(x * 0.6), int((792 - y) * 0.6))) for x, y in ((110, 310), (290, 490), (200, 400))]
    light = [image.getpixel((int(x * 0.6), int((792 - y) * 0.6))) for x, y in ((90, 400), (310, 400), (200, 290), (200, 510))]
    assert set(dark) == {(0, 0, 0)}
    assert set(light) == {(255, 255, 255)}
