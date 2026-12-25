from __future__ import annotations

import pytest

from bpypdf import PdfReader, PdfWriter
from bpypdf.generic import (
    ArrayObject,
    DictionaryObject,
    Fit,
    IndirectObject,
    NameObject,
    NullObject,
    RectangleObject,
    StreamObject,
)
from samples import pages

KINDS = "/X<</Int 7/Neg -3/Real 1.5/True true/Null null/Name/A#20B/Str(a\\)b)/Bytes<00FF>/Arr[1[2 3]<</K/V>>]/Ref 50 0 R>>"


@pytest.fixture
def x():
    return PdfReader(pages("", catalog=KINDS, more={50: "(far)"})).root_object["/X"]


def test_reading_every_type(x):
    assert (x["/Int"], x["/Neg"], x["/Real"]) == (7, -3, 1.5)
    assert x["/True"] == True and bool(x["/True"])  # noqa: E712
    assert x["/Null"] == None  # noqa: E711
    assert x["/Name"] == "/A B" and isinstance(x["/Name"], NameObject)
    assert x["/Str"] == "a)b"
    assert x["/Bytes"].original_bytes == b"\x00\xff"
    assert x["/Arr"][1][-1] == 3 and x["/Arr"][2]["/K"] == "/V"
    assert x["/Ref"] == "far"
    assert isinstance(x.raw_get("/Ref"), IndirectObject)
    assert len(x) == 10 and next(iter(x)) == "/Int"


def test_missing_keys(x):
    assert "/Nope" not in x and x.get("/Nope") is None and x.get("/Nope", 5) == 5
    with pytest.raises(KeyError):
        x["/Nope"]
    with pytest.raises(KeyError):
        del x["/Nope"]
    with pytest.raises(IndexError):
        x["/Arr"][3]


def test_writes_survive_a_save():
    w = PdfWriter(clone_from=pages("", catalog=KINDS, more={50: "(far)"}))
    x = w.root_object["/X"]
    x["/Int"] = 8
    x["/New Key"] = NameObject("/with space#")
    x["/Text"] = "Ünïcode 🙂"
    x["/Raw"] = b"\x00(\\"
    x["/Arr"].append(DictionaryObject({"/Deep": [1.25, True, None]}))
    x["/Arr"][1][0] = 20
    x["/Arr"].insert(0, "first")
    del x["/Real"]
    got = PdfReader(w.to_bytes(), strict=True).root_object["/X"]
    assert (got["/Int"], got["/New Key"], got["/Text"]) == (8, "/with space#", "Ünïcode 🙂")
    assert got["/Raw"].original_bytes == b"\x00(\\"
    assert "/Real" not in got
    arr = got["/Arr"]
    assert (arr[0], arr[1], arr[2][0]) == ("first", 1, 20)
    assert list(arr[4]["/Deep"]) == [1.25, True, None]


def test_a_free_dictionary_becomes_live_when_stored(writer):
    d = DictionaryObject({"/A": 1})
    writer.root_object["/Mine"] = d
    d["/B"] = 2
    assert dict(writer.root_object["/Mine"]) == {"/A": 1, "/B": 2}


def test_array_behaves_like_a_list(writer):
    writer.root_object["/L"] = [1, 2, 3, 4, 5]
    a = writer.root_object["/L"]
    a.reverse()
    assert list(a) == [5, 4, 3, 2, 1] and a[1:3] == [4, 3]
    del a[0], a[-1]
    a[1:2] = [30, 31]
    assert a == [4, 30, 31, 2]
    assert a.pop() == 2 and 31 in a and a.index(30) == 1
    a.extend((8, 9))
    assert len(a) == 5


def test_streams(writer, check):
    s = StreamObject({"/Kind": NameObject("/Mine")}, b"payload" * 100)
    ref = writer.add_object(s)
    writer.root_object["/S"] = ref
    s.set_data(b"changed" * 200)
    got = check(writer).trailer["/Root"]["/S"]
    assert got.get_data() == b"changed" * 200 and got["/Kind"] == "/Mine"


def test_objects_of_another_document_are_copied(reader, writer):
    writer.root_object["/Copied"] = reader.pages[0]["/Resources"]["/Font"]["/F1"]
    writer.root_object["/Again"] = reader.pages[0]["/Resources"]["/Font"]["/F1"]
    r = PdfReader(writer.to_bytes())
    assert r.root_object["/Copied"]["/BaseFont"] == "/Helvetica"
    assert r.root_object.raw_get("/Copied") == r.root_object.raw_get("/Again")


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), object(), {1, 2}.__iter__])
def test_what_a_pdf_cannot_hold(writer, bad):
    with pytest.raises((ValueError, TypeError)):
        writer.root_object["/Bad"] = bad


def test_keys_need_a_slash(writer):
    with pytest.raises(ValueError):
        writer.root_object["Bad"] = 1


def test_injection_through_values_is_impossible(writer):
    evil = ") >> endobj 99 0 obj << /S /JavaScript"
    writer.root_object["/T"] = evil
    writer.root_object["/N"] = NameObject("/a>>/b(")
    writer.root_object["/K>> /OpenAction"] = 1
    r = PdfReader(writer.to_bytes(), strict=True)
    assert r.root_object["/T"] == evil and r.root_object["/N"] == "/a>>/b("
    assert "/OpenAction" not in r.root_object and r.root_object["/K>> /OpenAction"] == 1


def test_deep_values_are_refused_not_crashed(writer):
    deep: list = []
    for _ in range(400):
        deep = [deep]
    with pytest.raises((ValueError, RecursionError, Exception)):
        writer.root_object["/Deep"] = deep
    assert len(writer.pages) == 3


def test_rectangle():
    r = RectangleObject((10, 20, 110.5, 220))
    assert (r.width, r.height, r.upper_left, r.lower_right) == (100.5, 200, (10, 220), (110.5, 20))
    r.upper_right = (50, 60)
    assert list(r) == [10, 20, 50, 60]
    with pytest.raises(ValueError):
        RectangleObject((1, 2, 3))


def test_changing_a_box_changes_the_page(writer, check):
    page = writer.pages[0]
    page.mediabox.right = 300
    page.cropbox = (10, 10, 200, 200)
    page.cropbox.upper_right = (150, 160)
    p = check(writer).pages[0]
    assert (p.mediabox.width, list(p.cropbox)) == (300, [10, 10, 150, 160])


def test_null_and_fit():
    assert NullObject() == None and not NullObject()  # noqa: E711
    assert Fit.xyz(top=5).fit_args == [None, 5, None]
    assert IndirectObject(1, 0, None).get_object() == NullObject()
    assert ArrayObject([1, 2]) == [1, 2] and DictionaryObject({"/A": 1}) == {"/A": 1}


def test_names_in_old_encodings_keep_working(check):
    w = PdfWriter(clone_from=pages("", catalog="/X<</caf\xe9 1/N/na\xefve/#E3#83 2>>"))
    x = w.root_object["/X"]
    assert dict(x.items()) == {"/caf\xe9": 1, "/N": "/na\xefve", "/\xe3\x83": 2}
    x["/Copy"] = x["/N"]
    check(w)
    y = PdfReader(w.to_bytes()).root_object["/X"]
    assert y["/Copy"] == "/na\xefve" and len(list(y.values())) == 4


def test_quotes_in_names(writer):
    writer.root_object['/a"b\\c'] = {'/x"': [1, {'/"': 2}]}
    d = PdfReader(writer.to_bytes()).root_object['/a"b\\c']
    assert list(d) == ['/x"'] and d['/x"'][1]['/"'] == 2
