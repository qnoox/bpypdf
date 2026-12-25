from __future__ import annotations

import pytest

from bpypdf import PdfReader, PdfWriter
from bpypdf.generic import NameObject
from samples import FORM, form, line, pages


def test_reading_fields():
    f = PdfReader(form()).get_fields()
    assert set(f) == {"name", "agree", "address.city", "address.zip", "colour"}
    assert (f["name"].value, f["name"].tooltip, f["name"].field_type, f["name"].pages) == ("old", "Your name", "/Tx", [0])
    assert f["agree"].value == "/Off" and set(f["agree"].states) >= {"/Yes"}
    assert f["colour"].options == [("red", "red"), ("g", "green"), ("blue", "blue")]
    assert f["name"]["/V"] == "old" and f["address.city"]["/T"] == "city"
    assert PdfReader(pages("")).get_fields() is None
    assert PdfReader(form()).get_form_text_fields() == {"name": "old", "city": None, "zip": None}


def test_filling(check):
    w = PdfWriter(clone_from=form())
    w.fill({"name": "Zoë (1)", "agree": True, "city": "Oslo", "address.zip": "01234", "colour": "g"})
    out = check(w)
    f = out.get_fields()
    assert f["name"]["/V"] == "Zoë (1)" and f["agree"]["/V"] == "/Yes" and f["address.city"]["/V"] == "Oslo"
    assert f["colour"]["/V"] == "g"
    notes = [a.get_object() for a in out.pages[0]["/Annots"]]
    assert notes[1]["/AS"] == "/Yes"
    # Drawn, so that viewers which do not build appearances show it too.
    assert "Zoë (1)".encode("latin-1").hex().encode() in notes[0]["/AP"]["/N"].get_data()
    w.fill({"agree": False})
    assert check(w).get_fields()["agree"]["/V"] == "/Off"
    w.fill({"agree": "/Yes"})
    assert w.get_fields()["agree"].value == "/Yes"


def test_pypdf_spelling(check):
    w = PdfWriter(clone_from=form())
    w.update_page_form_field_values(w.pages[0], {"name": "Ada"}, auto_regenerate=False)
    assert check(w).get_form_text_fields()["name"] == "Ada"


@pytest.mark.parametrize("values", [{"nope": "x"}, {"agree": "/Maybe"}, {"colour": "pink"}])
def test_wrong_names_and_values(values):
    w = PdfWriter(clone_from=form())
    with pytest.raises(ValueError):
        w.fill(values)


def test_flatten(check):
    w = PdfWriter(clone_from=form())
    w.fill({"name": "Ada", "city": "Oslo", "zip": "12345", "colour": "blue", "agree": True}, flatten=True)
    out = check(w)
    text = out.pages[0].extract_text()
    assert out.get_fields() is None and not out.pages[0].get("/Annots")
    for part in ("A form", "Ada", "Oslo", "blue"):
        assert part in text
    assert all(d in text for d in "12345")
    words = {x.text: x for x in PdfReader(w.to_bytes()).pages[0].extract_words()}
    assert 72 <= words["Ada"].x0 <= 80 and 600 <= words["Ada"].y0 <= 620


def test_flatten_keeps_links():
    w = PdfWriter(clone_from=form())
    w.add_uri(0, "https://example.com", (0, 0, 5, 5))
    assert w.pages[0].flatten() == 5
    (link,) = PdfReader(w.to_bytes()).pages[0].annotations
    assert link["/Subtype"] == "/Link"


def test_text_cannot_escape_the_appearance(check):
    w = PdfWriter(clone_from=form())
    w.fill({"name": ") Tj ET Q /Evil Do ("}, flatten=True)
    assert "Evil" in check(w).pages[0].extract_text()
    assert b"/Evil Do" not in w.pages[0].content.replace(b"\\)", b"").split(b"(")[0]


def test_choice_takes_labels_and_free_text_only_where_allowed():
    w = PdfWriter(clone_from=form())
    w.fill({"colour": "green"})
    assert w.get_fields()["colour"].value == "g"
    w.get_object(56)["/Ff"] = 131072 | 262144
    w.fill({"colour": "pink"})
    assert w.get_fields()["colour"].value == "pink"


def test_radio_buttons(check):
    group = pages(line("Pick"), catalog="/AcroForm<</Fields[50 0 R]>>", page="/Annots[51 0 R 52 0 R]", more={
        50: "<</FT/Btn/Ff 49152/T(size)/V/Off/Kids[51 0 R 52 0 R]>>",
        51: "<</Type/Annot/Subtype/Widget/Parent 50 0 R/AS/Off/Rect[0 0 9 9]/AP<</N<</small 57 0 R/Off 58 0 R>>>>>>",
        52: "<</Type/Annot/Subtype/Widget/Parent 50 0 R/AS/Off/Rect[9 0 18 9]/AP<</N<</large 57 0 R/Off 58 0 R>>>>>>",
        57: FORM["more"][57], 58: FORM["more"][58],
    })  # fmt: skip
    w = PdfWriter(clone_from=group)
    w.fill({"size": NameObject("/large")})
    out = check(w)
    assert out.get_fields()["size"]["/V"] == "/large"
    assert [a.get_object()["/AS"] for a in out.pages[0]["/Annots"]] == ["/Off", "/large"]
