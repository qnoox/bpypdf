from __future__ import annotations

import io
import logging
from datetime import datetime, timedelta, timezone

import pytest

import bpypdf
from bpypdf import PdfReader, PdfWriter, errors
from samples import FONT, line, obj, pages, pdf


@pytest.mark.parametrize("kind", ["bytes", "bytearray", "memoryview", "path", "str", "stream"])
def test_every_kind_of_input(three, tmp_path, kind):
    path = tmp_path / "a.pdf"
    path.write_bytes(three)
    source = {
        "bytes": three, "bytearray": bytearray(three), "memoryview": memoryview(three),
        "path": path, "str": str(path), "stream": io.BytesIO(three),
    }[kind]  # fmt: skip
    assert len(PdfReader(source).pages) == 3


def test_stream_is_read_from_its_start(three):
    f = io.BytesIO(three)
    f.read(100)
    assert len(PdfReader(f).pages) == 3


def test_text_mode_is_refused(tmp_path):
    with pytest.raises(TypeError, match="binary"):
        PdfReader(io.StringIO("%PDF-1.7"))


def test_pages_and_inherited_attributes(reader):
    page = reader.pages[1]
    assert page.extract_text() == "Second page"
    assert page.page_number == 1
    assert page.mediabox.width == 612
    assert page["/Resources"]["/Font"]["/F1"]["/BaseFont"] == "/Helvetica"
    assert reader.pages[-1].extract_text() == "Third page"
    assert [p.page_number for p in reader.pages[::2]] == [0, 2]
    assert reader.get_page_number(page) == 1
    with pytest.raises(IndexError):
        reader.pages[3]


def test_all_text_equals_page_by_page(reader):
    assert reader.extract_text() == [p.extract_text() for p in reader.pages] == ["First page", "Second page", "Third page"]
    with pytest.raises(ValueError):
        reader.extract_text("fancy")


def test_metadata():
    r = PdfReader(pages("", trailer="/Info 50 0 R", more={
        50: b"<</Title(Caf\\351 \\(1\\))/Author<FEFF65E5672C>/Subject(\xe3\x83\x88\xe3\x83\xa9)/CreationDate(D:20240229103015+05'30')/ModDate(D:2023)>>",
    }))  # fmt: skip
    m = r.metadata
    assert (m.title, m.author, m.subject, m.creator) == ("Café (1)", "日本", "トラ", None)
    assert m.creation_date == datetime(2024, 2, 29, 10, 30, 15, tzinfo=timezone(timedelta(hours=5, minutes=30)))
    assert m.modification_date == datetime(2023, 1, 1)
    assert m["/Title"] == "Café (1)"
    assert PdfReader(pages("")).metadata is None


@pytest.mark.parametrize("date", ["", "garbage", "D:20241399", "D:99999999999999", "D:20240101000000+99'99'"])
def test_bad_dates_do_not_raise(date):
    from bpypdf._common import parse_date

    assert parse_date(date) is None or date.endswith("99'")


def test_outline_nests_and_resolves():
    r = PdfReader(pages("", "", catalog="/Outlines 50 0 R/Dests<</chap 53 0 R>>", more={
        50: "<</First 51 0 R/Last 54 0 R/Count 3>>",
        51: "<</Title(One)/Parent 50 0 R/Next 54 0 R/First 52 0 R/Last 52 0 R/Count 1/Dest[10 0 R/XYZ 5 700 null]/C[1 0 0]/F 3>>",
        52: "<</Title(One.a)/Parent 51 0 R/Dest/chap>>",
        53: "[12 0 R/FitH 300]",
        54: "<</Title(Web)/Parent 50 0 R/Prev 51 0 R/A<</S/URI/URI(https://example.com)>>>>",
    }))  # fmt: skip
    one, (child,), web = r.outline
    assert (one.title, one.page_number, one.typ, one.left, one.top, one.zoom) == ("One", 0, "/XYZ", 5, 700, None)
    assert one.bold and one.italic and one.color == (1, 0, 0)
    assert (child.title, child.page_number, child.top) == ("One.a", 1, 300)
    assert (web.uri, web.page) == ("https://example.com", None)
    assert r.named_destinations["/chap"].page_number == 1
    assert one.page.get_object().extract_text() == ""


def test_page_labels():
    r = PdfReader(pages(*[""] * 6, catalog="/PageLabels<</Nums[0<</S/r>>2<</S/D/St 5/P(A-)>>4<</S/A>>5<</P(end)>>]>>"))
    assert r.page_labels == ["i", "ii", "A-5", "A-6", "A", "end"]
    assert PdfReader(pages("", "")).page_labels == ["1", "2"]


def test_context_manager_closes(three):
    with PdfReader(three) as r:
        page = r.pages[0]
    with pytest.raises(errors.ClosedError):
        page.extract_text()
    r.close()


def test_repairs_are_reported(three, caplog):
    broken = three.replace(b"startxref\n", b"startxref\n9")
    with caplog.at_level(logging.WARNING, "bpypdf"):
        r = PdfReader(broken)
    assert r.warnings and caplog.records
    assert r.extract_text() == ["First page", "Second page", "Third page"]
    with pytest.raises(errors.PdfReadError):
        PdfReader(broken, strict=True)


@pytest.mark.parametrize(("data", "error"), [
    (b"", errors.EmptyFileError),
    (b"hello world, this is not a PDF", errors.PdfStreamError),
    (b"%PDF-1.7\n", errors.PdfReadError),
    (b"\x00" * 5000, errors.PdfStreamError),
])  # fmt: skip
def test_what_is_not_a_pdf(data, error):
    with pytest.raises(error):
        PdfReader(data)


def test_missing_file():
    with pytest.raises(FileNotFoundError):
        PdfReader("/no/such/file.pdf")


def test_header_after_junk_and_bytes_after_the_end(three):
    r = PdfReader(b"junk before\n" + three + b"\n\n<html>trailing</html>")
    assert len(r.pages) == 3


def test_incremental_update_wins(three):
    start = three.rindex(b"xref\n0")
    at = len(three)
    new = b"11 0 obj\n" + obj(line("Changed").encode()) + b"\nendobj\n"
    more = b"xref\n11 1\n%010d 00000 n \ntrailer\n<</Size 16/Root 1 0 R/Prev %d>>\nstartxref\n%d\n%%%%EOF\n" % (at, start, at + len(new))
    r = PdfReader(three + new + more, strict=True)
    assert r.pages[0].extract_text() == "Changed"
    assert r.pages[1].extract_text() == "Second page"


@pytest.mark.parametrize("tree", ["/Pages 2 0 R", "/Pages 99 0 R", "/Pages 65535 0 R", ""])
def test_saving_repairs_a_missing_page_tree(tree):
    """The catalog points to a page tree that the file does not have, so its pages are found one by one."""
    page = "<</Type/Page/MediaBox[0 0 99 99]/Contents 4 0 R/Resources<</Font<</F1 5 0 R>>>>>>"
    data = pdf({1: f"<</Type/Catalog{tree}>>", 3: page, 4: obj(line("Found", 9, 9).encode()), 5: FONT})
    for compact in (True, False):
        out = PdfWriter(clone_from=data).to_bytes(compact=compact)
        r = PdfReader(out, strict=True)
        assert [p.extract_text() for p in r.pages] == ["Found"] and not r.warnings


def test_page_tree_with_levels_and_overrides():
    r = PdfReader(pdf({
        1: "<</Type/Catalog/Pages 2 0 R>>",
        2: "<</Type/Pages/Count 3/Kids[3 0 R 6 0 R]/MediaBox[0 0 100 200]/Rotate 90>>",
        3: "<</Type/Pages/Parent 2 0 R/Count 2/Kids[4 0 R 5 0 R]/CropBox[10 10 90 190]>>",
        4: "<</Type/Page/Parent 3 0 R>>",
        5: "<</Type/Page/Parent 3 0 R/Rotate 0/MediaBox[0 0 50 50]>>",
        6: "<</Type/Page/Parent 2 0 R>>",
    }))  # fmt: skip
    a, b, c = r.pages
    assert (a.rotation, b.rotation, c.rotation) == (90, 0, 90)
    assert (a.mediabox.height, b.mediabox.height) == (200, 50)
    assert list(a.cropbox) == [10, 10, 90, 190]
    assert list(c.cropbox) == list(c.mediabox)


def test_object_streams_and_xref_streams(writer):
    data = writer.to_bytes(compact=True)
    assert b"/ObjStm" in data and b"/XRef" in data and b"\ntrailer" not in data
    r = PdfReader(data, strict=True)
    assert r.extract_text() == ["First page", "Second page", "Third page"]


def test_xmp_and_attachments():
    w = PdfWriter(clone_from=pages("", catalog="/Metadata 50 0 R", more={50: obj(b"<x/>", Type="/Metadata")}))
    w.add_attachment("a.txt", "héllo", mime="text/plain", description="a note")
    w.add_attachment("a.txt", b"again")
    r = PdfReader(w.to_bytes())
    assert r.xmp == b"<x/>"
    assert r.attachments == {"a.txt": ["héllo".encode(), b"again"]}
    first = r.attachment_list[0]
    assert (first.name, first.size, first.description) == ("a.txt", 6, "a note")


def test_version_is_exposed():
    assert bpypdf.__version__.count(".") == 2


def test_open_file_stays_usable_after_source_is_gone(tmp_path, three):
    path = tmp_path / "a.pdf"
    path.write_bytes(three)
    r = PdfReader(path)
    path.unlink()
    assert r.pages[2].extract_text() == "Third page"
