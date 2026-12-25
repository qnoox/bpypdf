"""Removing text and images has to remove them from the file, not only from view."""

from __future__ import annotations

from bpypdf import PdfReader, PdfWriter
from bpypdf.generic import DictionaryObject
from samples import line, obj, pages

IMAGE = obj(b"PIXELS", Type="/XObject", Subtype="/Image", Width="2", Height="1", BitsPerComponent="8", ColorSpace="/DeviceRGB")


def mixed() -> bytes:
    inner = obj(b"/Deep Do 7 7 7 7 re f " + line("inner words").encode(), Type="/XObject", Subtype="/Form", BBox="[0 0 99 99]",
                Resources="<</Font<</F1 3 0 R>>/XObject<</Deep 50 0 R/Loop 51 0 R>>>>")  # fmt: skip
    content = (
        "q 9 0 0 9 0 0 cm /Pic Do Q /Form Do 1 2 3 4 re S BI /W 1 /H 1 /CS /G /BPC 8 ID INLINE EI\n"
        "/Span<</ActualText(spoken words)>>BDC " + line("outer words") + "EMC [(kerned)-20( words)] TJ 5 6 m 7 8 l S"
    )
    return pages(content, line("Second"), page="/Resources<</Font<</F1 3 0 R>>/XObject<</Pic 50 0 R/Form 51 0 R>>>>/Thumb 50 0 R",
                 catalog="/StructTreeRoot 52 0 R", more={50: IMAGE, 51: inner, 52: "<</ActualText(tree words)>>"})  # fmt: skip


def test_remove_images():
    w = PdfWriter(clone_from=mixed())
    w.remove_images()
    data = w.to_bytes()
    assert b"PIXELS" not in data and b"INLINE" not in data
    r = PdfReader(data, strict=True)
    p = r.pages[0]
    assert not p.images and "inner words" in p.extract_text() and "spoken words" in p.extract_text()
    assert b"1 2 3 4 re" in p.content and b"5 6 m" in p.content


def test_remove_text():
    w = PdfWriter(clone_from=mixed())
    w.remove_text()
    data = w.to_bytes()
    assert b"words" not in data and b"kerned" not in data
    p = PdfReader(data, strict=True).pages[0]
    assert p.extract_text() == "" and len(p.images) == 2  # The one drawn twice is listed once.
    assert b"1 2 3 4 re" in p.content and b"5 6 m" in p.content


def test_one_page_does_not_affect_another():
    w = PdfWriter(clone_from=mixed())
    w.pages[0].remove_text()
    w.pages[0].remove_images()
    first, second = PdfReader(w.to_bytes()).pages
    assert first.extract_text() == "" and not first.images
    assert second.extract_text() == "Second" and len(second.images) == 1 and "/Pic" in second["/Resources"]["/XObject"]


def test_scripts_and_view_settings(writer, check):
    writer.add_js("app.alert('a')")
    writer.add_js("app.alert('b')")
    writer.viewer_preferences = {"/HideToolbar": True}
    writer.page_mode = "/UseThumbs"
    root = check(writer).trailer["/Root"]
    assert len(root["/Names"]["/JavaScript"]["/Names"]) == 4 and root["/ViewerPreferences"]["/HideToolbar"]
    r = PdfReader(writer.to_bytes())
    assert sum(f.kind == "javascript" for f in r.audit()) == 2
    assert r.page_mode == "/UseThumbs" and r.page_layout is None and isinstance(r.viewer_preferences, DictionaryObject)
