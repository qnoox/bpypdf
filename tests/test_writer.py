from __future__ import annotations

import io

import pytest

from bpypdf import PageObject, PageRange, PdfReader, PdfWriter, errors
from bpypdf.generic import Fit, NameObject
from samples import form, line, obj, pages


def texts(w: PdfWriter) -> list[str]:
    return PdfReader(w.to_bytes(), strict=True).extract_text()


def test_append_and_merge(three, check):
    other = pages(line("Alpha"), line("Beta"))
    w = PdfWriter()
    w.append(three)
    w.merge(1, io.BytesIO(other))
    w.append(PdfReader(other), pages=PageRange("1:"))
    w.merge(-1, other, pages=[0])
    expect = ["First page", "Alpha", "Beta", "Second page", "Third page", "Alpha", "Beta"]
    assert [p.extract_text() for p in check(w).pages] == expect == w.extract_text()


@pytest.mark.parametrize(("spec", "expect"), [
    ((0, 2), [0, 1]), ((0, 3, 2), [0, 2]), ("0,-1", [0, 2]), ("::-1", [2, 1, 0]), ([2, 0, 0], [2, 0, 0]),
    (slice(1, None), [1, 2]), (None, [0, 1, 2]), (PageRange("-1"), [2]),
])  # fmt: skip
def test_ways_to_pick_pages(three, spec, expect):
    w = PdfWriter()
    w.append(three, pages=spec)
    names = ["First page", "Second page", "Third page"]
    assert texts(w) == [names[i] for i in expect]


@pytest.mark.parametrize("spec", [[3], "7", "x", [-4]])
def test_pages_that_do_not_exist(three, spec):
    with pytest.raises((IndexError, ValueError)):
        PdfWriter().append(three, pages=spec)


def test_add_and_insert_page(reader, check):
    w = PdfWriter()
    copy = w.add_page(reader.pages[2])
    w.insert_page(reader.pages[0])
    assert w.get_page_number(copy) == 1
    copy.rotate(90)
    assert reader.pages[2].rotation == 0
    out = check(w)
    assert [p.extract_text() for p in out.pages] == ["First page", "Third page"]
    assert out.pages[1].rotation == 90


def test_adding_a_page_of_the_same_document_copies_it(writer, check):
    copy = writer.add_page(writer.pages[0])
    copy.rotate(180)
    out = check(writer)
    assert [p.rotation for p in out.pages] == [0, 0, 0, 180]


def test_removing_reordering(writer, check):
    del writer.pages[1]
    writer.pages.move(0, 1)
    assert [p.extract_text() for p in check(writer).pages] == ["Third page", "First page"]
    writer.pages.reverse()
    writer.remove_page(writer.pages[0])
    assert texts(writer) == ["Third page"]
    with pytest.raises(IndexError):
        writer.remove_page(4)


def test_removed_pages_leave_no_trace():
    """Even when a bookmark, a link and a destination still point to the page."""
    source = pages(line("Keep"), "%SECRET-CONTENT\n" + line("Hidden"), page="/Annots[50 0 R]",
                   catalog="/Outlines 51 0 R/Names<</Dests<</Names[(x)[12 0 R/Fit]]>>>>", more={
        50: "<</Type/Annot/Subtype/Link/Rect[0 0 9 9]/Dest[12 0 R/Fit]>>",
        51: "<</First 52 0 R/Last 52 0 R/Count 1>>",
        52: "<</Title(To secret)/Parent 51 0 R/Dest[12 0 R/Fit]>>",
    })  # fmt: skip
    w = PdfWriter(clone_from=source)
    w.remove_page(1)
    data = w.to_bytes()
    assert b"SECRET" in source and b"SECRET" not in data
    r = PdfReader(data, strict=True)
    assert r.extract_text() == ["Keep"]
    assert sum(1 for n in range(1, 60) if getattr(r.get_object(n), "get", lambda _: 0)("/Type") == "/Page") == 1


def test_blank_pages(check):
    w = PdfWriter()
    with pytest.raises(errors.PageSizeNotDefinedError):
        w.add_blank_page()
    w.add_blank_page(200, 300)
    w.insert_blank_page(index=0)
    w.add_blank_page(width=50)
    out = check(w)
    assert [(p.mediabox.width, p.mediabox.height) for p in out.pages] == [(200, 300), (200, 300), (50, 300)]
    page = PageObject.create_blank_page(width=10, height=20)
    w.add_page(page)
    assert w.pages[-1].mediabox.height == 20


def test_an_empty_writer_writes_a_valid_file():
    assert len(PdfReader(PdfWriter().to_bytes()).pages) == 0


def test_outline_round_trip(writer, check):
    a = writer.add_outline_item("Chapter ①", 0, color="#ff0000", bold=True, fit=Fit.xyz(top=700))
    writer.add_outline_item("Section", writer.pages[1], parent=a, italic=True)
    writer.add_outline_item("Web", None, uri="https://example.com")
    out = check(writer)
    top, (sub,), web = out.outline
    assert (top.title, sub.title, web.title) == ("Chapter ①", "Section", "Web")
    assert out.get_destination_page_number(top) == 0 and out.get_destination_page_number(sub) == 1
    assert list(top.color) == [1, 0, 0] and top.font_format == 2
    mine = PdfReader(writer.to_bytes()).outline
    assert (mine[0].top, mine[1][0].italic, mine[2].uri) == (700, True, "https://example.com")


def test_bookmarks_and_links_follow_merged_pages(check):
    linked = pages(line("One"), line("Two"), page="/Annots[53 0 R]",
                   catalog="/Outlines 51 0 R/Names<</Dests<</Names[(two)[12 0 R/Fit]]>>>>", more={
        51: "<</First 52 0 R/Last 52 0 R/Count 1>>",
        52: "<</Title(Go two)/Parent 51 0 R/Dest(two)>>",
        53: "<</Type/Annot/Subtype/Link/Rect[0 0 9 9]/Dest(two)>>",
    })  # fmt: skip
    w = PdfWriter()
    w.append(linked, outline_item="A")
    w.append(linked, outline_item="B")
    w.append(linked, import_outline=False)
    out = check(w)
    a, (in_a,), b, (in_b,) = out.outline
    assert [a.title, b.title, in_a.title, in_b.title] == ["A", "B", "Go two", "Go two"]
    assert [out.get_destination_page_number(d) for d in (a, in_a, b, in_b)] == [0, 1, 2, 3]
    numbers = {p.indirect_reference.idnum: i for i, p in enumerate(out.pages)}
    for page, target in ((0, 1), (2, 3), (4, 5)):
        dest = out.pages[page]["/Annots"][0].get_object()["/Dest"]
        assert numbers[dest[0].idnum] == target


def test_links(writer, check):
    writer.add_uri(0, "https://example.com/ü", (10, 10, 100, 30))
    writer.add_link(1, 2, (10, 10, 100, 30), Fit.fit_horizontally(500))
    out = check(writer)
    link = out.pages[0]["/Annots"][0].get_object()
    assert link["/A"]["/URI"] == "https://example.com/ü"
    dest = out.pages[1]["/Annots"][0].get_object()["/Dest"]
    assert dest[0] == out.pages[2].indirect_reference and dest[2] == 500
    writer.remove_links()
    assert "/Annots" not in check(writer).pages[0] or not check(writer).pages[0]["/Annots"]


def test_metadata(writer, check):
    writer.add_metadata({"/Title": "Títle", "/Pages": 3})
    assert check(writer).metadata.title == "Títle"
    writer.metadata = {"/Author": "Me"}
    assert dict(check(writer).metadata) == {"/Author": "Me"}
    writer.metadata = None
    assert check(writer).metadata is None


def test_page_labels(writer, check):
    writer.set_page_label(0, 0, "/r")
    writer.set_page_label(1, 1, "/D", prefix="A-", start=5)
    assert check(writer).page_labels == ["i", "A-5", "3"] == writer.page_labels
    for bad in ((2, 1, "/D"), (0, 9, "/D"), (0, 0, "/Q"), (0, 0, None)):
        with pytest.raises(ValueError):
            writer.set_page_label(*bad)


def test_layout_and_mode(writer, check):
    writer.page_layout, writer.page_mode = "/TwoColumnLeft", "/UseOutlines"
    root = check(writer).trailer["/Root"]
    assert (root["/PageLayout"], root["/PageMode"]) == ("/TwoColumnLeft", "/UseOutlines")


def test_named_destination(writer, check):
    writer.add_named_destination("spot", 2, Fit.xyz(0, 100))
    out = check(writer)
    assert out.get_destination_page_number(out.named_destinations["spot"]) == 2


def test_identical_objects_are_stored_once(three, check):
    noise = bytes(i * 7919 % 251 for i in range(20000))
    big = pages(line("With font"), more={50: obj(noise)}, page="/Private 50 0 R")
    w = PdfWriter()
    for _ in range(5):
        w.append(big)
    before = len(w.to_bytes())
    assert w.compress_identical_objects() > 0
    after = len(w.to_bytes())
    assert after < before / 3
    assert [p.extract_text() for p in check(w).pages] == ["With font"] * 5


def test_unused_objects_are_not_written():
    w = PdfWriter(clone_from=pages("", more={50: obj(b"ORPHAN" * 10)}))
    assert b"ORPHAN" not in w.to_bytes()


def test_write_targets(writer, tmp_path):
    f = io.BytesIO()
    writer.write(f)
    writer.write(tmp_path / "a.pdf")
    writer.write(str(tmp_path / "b.pdf"), compact=True)
    assert f.getvalue() == (tmp_path / "a.pdf").read_bytes()
    assert (tmp_path / "b.pdf").stat().st_size < len(f.getvalue())


def test_output_is_reproducible(three):
    assert PdfWriter(clone_from=three).to_bytes() == PdfWriter(clone_from=three).to_bytes()


def test_clone_from_everything(three, tmp_path, reader):
    path = tmp_path / "a.pdf"
    path.write_bytes(three)
    for source in (three, path, str(path), io.BytesIO(three), reader, PdfWriter(clone_from=three)):
        assert len(PdfWriter(clone_from=source).pages) == 3
    w = PdfWriter()
    w.clone_document_from_reader(reader)
    assert texts(w) == reader.extract_text()


def test_the_reader_never_changes(three, reader):
    w = PdfWriter(clone_from=reader)
    w.pages[0].rotate(90)
    w.root_object["/X"] = 1
    w.remove_page(1)
    assert reader.pages[0].rotation == 0 and "/X" not in reader.root_object and len(reader.pages) == 3


def test_merged_forms_keep_their_values(check):
    w = PdfWriter()
    for who in ("Ada", "Bob"):
        one = PdfWriter(clone_from=form())
        one.fill({"name": who})
        w.append(one)
    fields = check(w).get_fields()
    assert sorted(str(f.get("/V")) for n, f in fields.items() if n.startswith("name")) == ["Ada", "Bob"]


def test_append_the_document_to_itself(writer, check):
    writer.append(writer)
    assert len(check(writer).pages) == 6


def test_annotation(writer, check):
    a = writer.add_annotation(0, {"/Subtype": NameObject("/Text"), "/Rect": [1, 2, 3, 4], "/Contents": "note"})
    a["/Contents"] = "changed"
    got = check(writer).pages[0]["/Annots"][0].get_object()
    assert got["/Contents"] == "changed" and got["/Type"] == "/Annot"


def test_bookmarks_without_a_page_are_kept_for_whole_documents():
    one = PdfWriter(clone_from=pages("", ""))
    one.add_outline_item("Web", None, uri="https://example.com")
    one.add_outline_item("Second", 1)
    w = PdfWriter()
    w.append(PdfReader(one.to_bytes()))
    w.append(PdfReader(one.to_bytes()), pages=[1])
    assert [(o.title, o.page_number, o.uri) for o in PdfReader(w.to_bytes()).outline] == [
        ("Web", None, "https://example.com"), ("Second", 1, None), ("Second", 2, None),
    ]  # fmt: skip
