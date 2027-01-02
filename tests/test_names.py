"""The smaller parts of pypdf's API, compared with pypdf."""

from __future__ import annotations

import io

import pytest

import bpypdf
from bpypdf import PdfReader, PdfWriter, Transformation
from bpypdf.actions import Action, JavaScript, PageTrigger
from bpypdf.annotations import NO_FLAGS, AnnotationDictionary, Text
from bpypdf.constants import AnnotationFlag
from bpypdf.generic import (
    ArrayObject,
    ByteStringObject,
    DictionaryObject,
    NameObject,
    StreamObject,
    TextStringObject,
    TreeObject,
    create_string_object,
)  # fmt: skip
from samples import form, hostile, line, obj, pages

pypdf = pytest.importorskip("pypdf")


def theirs(data: bytes):
    return pypdf.PdfReader(io.BytesIO(data))


def test_encryption_can_be_read_on_a_locked_file(writer):
    writer.encrypt("secret", algorithm="AES-256")
    data = writer.to_bytes()
    ours, other = PdfReader(data), theirs(data)
    for entry in (ours.trailer["/Encrypt"], ours.trailer.raw_get("/Encrypt").get_object()):
        assert dict(entry).keys() == dict(other.trailer["/Encrypt"]).keys()
        assert entry["/Filter"] == "/Standard" and entry["/V"] == 5 and entry["/CF"]["/StdCF"]["/CFM"] == "/AESV3"
        assert entry["/U"].original_bytes == other.trailer["/Encrypt"]["/U"].original_bytes
    with pytest.raises(bpypdf.errors.FileNotDecryptedError):
        ours.trailer["/Root"]["/Pages"]
    with pytest.raises(bpypdf.errors.FileNotDecryptedError):
        assert "/Nothing" in ours.trailer["/Root"]
    with pytest.raises(bpypdf.errors.FileNotDecryptedError):
        ours.trailer["/Encrypt"]["/V"] = 1
    assert ours.trailer["/Size"] and ours.decrypt("secret") and ours.pages[0].extract_text() == "First page"


def test_annotation_dictionary(writer, check):
    note = AnnotationDictionary()
    assert note == {"/Type": "/Annot"} and note.flags == NO_FLAGS
    note.flags = AnnotationFlag.PRINT | AnnotationFlag.LOCKED
    note["/Subtype"] = NameObject("/Text")
    note["/Rect"] = ArrayObject([1, 2, 3, 4])
    writer.add_annotation(0, note)
    assert check(writer).pages[0]["/Annots"][0].get_object()["/F"] == 132
    assert Text(rect=(0, 0, 9, 9), text="x").flags == AnnotationFlag.PRINT


def test_transformation_compress():
    t = Transformation().rotate(30).translate(3, 4)
    assert t.compress(t.matrix) == t.ctm == Transformation.compress(t.matrix)


@pytest.mark.parametrize("args", [
    ("text",), (b"plain",), (b"\xfe\xff\x00A\x20\xac",), (b"caf\xe9",), (b"\x93\x94",), (b"caf\xe9", "latin-1"), (b"ab", "bytes"),
    (b"ab\xff", ["x"] * 98), (b"ab", {97: "AA"}),
])  # fmt: skip
def test_create_string_object(args):
    got, want = create_string_object(*args), pypdf.generic.create_string_object(*args)
    assert got == want and type(got).__name__ == type(want).__name__ and got.original_bytes == want.original_bytes


def test_create_string_object_needs_text():
    with pytest.raises(TypeError):
        create_string_object(5)  # type: ignore[arg-type]


def test_header(writer, check):
    assert writer.pdf_header == "%PDF-1.7" and not writer.is_encrypted
    writer.pdf_header = "%PDF-2.0"
    assert check(writer).pdf_header == "%PDF-2.0"
    writer.pdf_header = b"%PDF-1.3"
    assert writer.to_bytes(compact=False).startswith(b"%PDF-1.3\n")
    assert writer.to_bytes(compact=True).startswith(b"%PDF-1.5\n"), "packed objects need 1.5"
    for bad in ("1.7", "%PDF-", "%PDF-17\n%evil", "%PDF-1.7\n1 0 obj"):
        with pytest.raises(ValueError):
            writer.pdf_header = bad


def test_file_identifiers(writer, check):
    writer.generate_file_identifiers()
    first = writer.trailer["/ID"]
    a, b = (v.original_bytes for v in first)
    assert a == b and len(a) == 16
    writer.generate_file_identifiers()
    c, d = (v.original_bytes for v in check(writer).trailer["/ID"])
    assert c == a and d != a


def test_page_layout_and_outline(writer, check):
    writer.set_page_layout("/TwoColumnLeft")
    assert check(writer).page_layout == "/TwoColumnLeft"
    with pytest.raises(NotImplementedError, match="add_outline_item"):
        writer.add_outline()


def test_actions(writer, check):
    writer.add_open_action(JavaScript("one()"))
    page = writer.pages[0]
    for n in ("a", "b", "c"):
        page.add_action(PageTrigger.OPEN, JavaScript(n))
    page.add_action("close", JavaScript("bye"))
    got = check(writer)
    names = got.trailer["/Root"]["/Names"]["/JavaScript"]["/Names"]
    assert names[1].get_object()["/JS"] == "one()"
    chain, seen = got.pages[0]["/AA"]["/O"], []
    while chain:
        seen.append(chain["/JS"])
        chain = chain.get("/Next")
    assert seen == ["a", "b", "c"] and got.pages[0]["/AA"]["/C"]["/JS"] == "bye"
    page.delete_action(PageTrigger.OPEN)
    assert "/O" not in page["/AA"]
    page.delete_action("close")
    page.delete_action("close")
    assert "/AA" not in page
    with pytest.raises(ValueError):
        writer.add_open_action(Action())
    assert {f.kind for f in writer.audit()} >= {"javascript"}


def test_open_destination(writer):
    assert writer.open_destination is None
    root, page = writer.root_object, writer.pages[1]
    root["/OpenAction"] = ArrayObject([page.indirect_reference, NameObject("/XYZ"), 5, 700, 0])
    got = PdfReader(writer.to_bytes())
    assert got.open_destination.page_number == 1 and got.open_destination.typ == "/XYZ" and got.open_destination.top == 700
    want = theirs(writer.to_bytes()).open_destination
    assert (want.left, want.top, want.zoom) == (got.open_destination.left, got.open_destination.top, got.open_destination.zoom)
    root["/OpenAction"] = "chapter 1"
    assert writer.open_destination == "chapter 1"
    assert PdfReader(hostile()).open_destination is None


def test_threads_and_xfa():
    parts = {
        "catalog": "/Threads[50 0 R]/AcroForm<</Fields[]/XFA[(preamble) 51 0 R(data) 52 0 R(odd)]>>",
        "more": {50: "<</Type/Thread>>", 51: obj(b"<xdp>"), 52: obj(b"<data/>")},
    }
    data = pages(line("x"), **parts)
    assert PdfReader(data).threads[0]["/Type"] == "/Thread"
    assert PdfReader(data).xfa == {"preamble": b"<xdp>", "data": b"<data/>"}
    plain = PdfReader(pages(line("x")))
    assert plain.threads is None and plain.xfa is None and PdfReader(form()).xfa == {} == theirs(form()).xfa


def test_pages_showing_field():
    ours, other = PdfReader(form()), theirs(form())
    want = other.get_fields()
    for name, field in ours.get_fields().items():
        shown = [p.page_number for p in ours.get_pages_showing_field(field)]
        assert shown == [p.page_number for p in other.get_pages_showing_field(want[name].indirect_reference.get_object())] or shown == [0]
    with pytest.raises(ValueError):
        ours.get_pages_showing_field(ours.pages[0])
    with pytest.raises(ValueError):
        ours.get_pages_showing_field(DictionaryObject())


def test_form_topname():
    ours, other = PdfReader(form()), theirs(form())
    for r in (ours, other):
        r.add_form_topname("top")
    assert list(ours.get_fields()) == [k for k in other.get_fields() if k not in ("top", "top.address")]
    assert ours.rename_form_topname("other")["/T"] == "other"
    assert "other.name" in ours.get_fields() and "other.address.city" in PdfWriter(clone_from=ours).get_fields()
    empty = PdfReader(pages(line("x")))
    assert empty.add_form_topname("x") is None and empty.rename_form_topname("x") is None


def test_need_appearances(writer, check):
    writer.set_need_appearances_writer()
    assert check(writer).trailer["/Root"]["/AcroForm"]["/NeedAppearances"]
    writer.set_need_appearances_writer(False)
    assert check(writer).trailer["/Root"]["/AcroForm"]["/NeedAppearances"] == False  # noqa: E712


def test_reattach_fields(check):
    w = PdfWriter(clone_from=form())
    assert w.reattach_fields() == []
    del w.root_object["/AcroForm"]
    w.pages[0]["/Annots"].append(DictionaryObject({"/Subtype": NameObject("/Widget"), "/FT": NameObject("/Tx"), "/T": "direct"}))
    added = [f["/T"] for f in w.reattach_fields()]
    assert added == ["name", "agree", "colour", "direct"] == list(check(w).get_fields())
    assert w.reattach_fields(w.pages[0]) == []


def test_tree(writer, check):
    root = writer.get_outline_root()
    assert isinstance(root, TreeObject) and not root.has_children() and list(root.children()) == []
    a, b = writer.add_outline_item("A", 0), writer.add_outline_item("B", 1)
    assert [c["/Title"] for c in root.children()] == ["A", "B"]
    mid = writer.add_object(
        DictionaryObject({"/Title": "M", "/Dest": ArrayObject([writer.pages[2].indirect_reference, NameObject("/Fit")])})
    )
    root.insert_child(mid, b, writer)
    last = writer.add_object(DictionaryObject({"/Title": "Z"}))
    root.add_child(last, writer)
    below = writer.add_object(DictionaryObject({"/Title": "below"}))
    first = next(iter(root.children()))
    first.add_child(below)
    assert root["/Count"] == 5 and first["/Count"] == 1
    assert [o["/Title"] for o in PdfReader(writer.to_bytes()).outline if not isinstance(o, list)] == ["A", "M", "B", "Z"]
    assert [o.title for o in check(writer).outline if not isinstance(o, list)][:3] == ["A", "M", "B"]
    with pytest.raises(ValueError):
        root.add_child(last)
    with pytest.raises(ValueError):
        root.add_child(DictionaryObject())
    root.remove_child(mid)
    with pytest.raises(ValueError):
        root.remove_child(mid)
    TreeObject._live(writer._doc, last.idnum, "").remove_from_tree()
    assert [c["/Title"] for c in root.children()] == ["A", "B"] and root["/Count"] == 3
    assert "/Next" not in b.get_object() and b.get_object()["/Prev"]["/Title"] == "A" == a.get_object()["/Title"]
    root.empty_tree()
    assert not root.has_children() and "/Count" not in root and check(writer).outline == []


def test_a_looping_tree_ends(writer):
    writer.add_outline_item("A", 0)
    node = next(iter(writer.get_outline_root().children()))
    node["/Next"] = node.indirect_reference
    assert len(list(writer.get_outline_root().children())) == 1


def test_an_outline_that_is_not_an_object(writer):
    writer.root_object["/Outlines"] = DictionaryObject({"/Type": NameObject("/Outlines")})
    assert writer.get_outline_root().indirect_reference is not None


def test_types():
    assert isinstance(create_string_object(b"\x00", "bytes"), ByteStringObject)
    assert isinstance(create_string_object("x"), TextStringObject)
    assert StreamObject(data=b"x").get_data() == b"x"
