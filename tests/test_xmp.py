from __future__ import annotations

import io
from datetime import datetime, timedelta, timezone

import pytest

import bpypdf
from bpypdf import PdfReader, PdfWriter
from bpypdf.xmp import XmpInformation
from samples import hostile, line, obj, pages

pypdf = pytest.importorskip("pypdf")

HEAD = '<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
TAIL = "</rdf:RDF></x:xmpmeta>"


def packet(xml: str | bytes) -> bytes:
    body = xml.encode() if isinstance(xml, str) else xml
    return pages(line("x"), catalog="/Metadata 50 0 R", more={50: obj(body, Type="/Metadata", Subtype="/XML")})


VALUES = {
    "dc_contributor": ["Ada", "Grace & co"], "dc_coverage": "World", "dc_creator": ["Ada Lovelace", "Zoë"],
    "dc_description": {"x-default": "<b>", "de": "Größe"}, "dc_format": "application/pdf", "dc_identifier": "id-1",
    "dc_language": ["en", "de"], "dc_publisher": ["P"], "dc_relation": ["R"], "dc_rights": {"x-default": "©"}, "dc_source": "S",
    "dc_subject": ["a", "b"], "dc_title": {"x-default": "Title"}, "dc_type": ["Text"], "pdf_keywords": "k1, k2",
    "pdf_pdfversion": "1.7", "pdf_producer": "me", "xmp_creator_tool": "tool", "xmpmm_document_id": "uuid:1",
    "xmpmm_instance_id": "uuid:2", "pdfaid_part": "3", "pdfaid_conformance": "B",
    "xmp_create_date": datetime(2026, 1, 2, 3, 4, 5, 600000), "xmp_modify_date": datetime(2026, 1, 2), "xmp_metadata_date": datetime(1999, 12, 31, 23, 59),
    "dc_date": [datetime(2020, 5, 17), datetime(2021, 1, 1, 12)],
}  # fmt: skip


def test_every_entry_can_be_written(writer, check):
    assert writer.xmp_metadata is None
    writer.xmp_metadata = XmpInformation.create()
    meta = writer.xmp_metadata
    for key, value in VALUES.items():
        setattr(meta, key, value)
    theirs, ours = check(writer).xmp_metadata, PdfReader(writer.to_bytes()).xmp_metadata
    for key, value in VALUES.items():
        assert getattr(ours, key) == value == getattr(theirs, key), key
    for key in VALUES:
        setattr(meta, key, None)
    for key, value in VALUES.items():
        assert not getattr(PdfReader(writer.to_bytes()).xmp_metadata, key), (key, value)
    writer.xmp_metadata = None
    assert "/Metadata" not in writer.root_object


def test_other_time_zones(writer):
    meta = XmpInformation.create()
    meta.xmp_create_date = datetime(2026, 1, 1, 1, tzinfo=timezone(timedelta(hours=2)))
    writer.xmp_metadata = meta
    assert writer.xmp_metadata.xmp_create_date == datetime(2025, 12, 31, 23)
    meta.dc_date = ["2026-01", "2026"]
    assert meta.dc_date == [datetime(2026, 1, 1)] * 2


@pytest.mark.parametrize("text", [
    "2026", "2026-03", "2026-03-04", "2026-03-04T05:06", "2026-03-04T05:06Z", "2026-03-04T05:06:07.25+05:30", "2026-03-04T05:06:07-08:00",
])  # fmt: skip
def test_dates_are_read_as_pypdf_does(text):
    data = packet(f'{HEAD}<rdf:Description xmp:CreateDate="{text}" xmlns:xmp="http://ns.adobe.com/xap/1.0/"/>{TAIL}')
    assert PdfReader(data).xmp_metadata.xmp_create_date == pypdf.PdfReader(io.BytesIO(data)).xmp_metadata.xmp_create_date


def test_odd_but_readable_packets():
    data = packet(
        f'{HEAD}<rdf:Description rdf:about="" xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:q="http://ns.adobe.com/pdf/1.3/"'
        ' xmlns:pdfx="http://ns.adobe.com/pdfx/1.3/" pdfx:SPDX_2Did="7" q:Producer="attr">'
        "<dc:creator><rdf:Bag><rdf:li>in a bag</rdf:li></rdf:Bag></dc:creator><dc:title>no list</dc:title><dc:subject>alone</dc:subject>"
        "<pdfx:My\u21820020Key>v</pdfx:My\u21820020Key></rdf:Description>"
        f'<rdf:Description rdf:about="" xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:format>second</dc:format></rdf:Description>{TAIL}'
    )
    ours, theirs = PdfReader(data).xmp_metadata, pypdf.PdfReader(io.BytesIO(data)).xmp_metadata
    for meta in (ours, theirs):
        assert meta.dc_creator == ["in a bag"] and meta.dc_title == {"x-default": "no list"} and meta.dc_subject == ["alone"]
        assert meta.pdf_producer == "attr" and meta.dc_format == "second"
    assert ours.custom_properties == theirs.custom_properties == {"SPDX_2Did": "7", "My Key": "v"}
    w = PdfWriter(clone_from=data)
    meta = w.xmp_metadata
    meta.pdf_producer, meta.dc_format = "new", "first"
    # The old value is gone from wherever it was, and prefixes the packet does not know are declared.
    again = pypdf.PdfReader(io.BytesIO(w.to_bytes())).xmp_metadata
    assert again.pdf_producer == "new" and again.dc_format == "first"
    assert b"second" not in w.xmp and b"attr" not in w.xmp


def test_values_xml_cannot_hold(writer):
    meta = XmpInformation.create()
    for bad in ("a\x00b", "\x1b", "\ud800"):
        with pytest.raises(ValueError):
            meta.pdf_producer = bad


def expansion(n: int) -> str:
    entities = "".join(f'<!ENTITY a{i} "{f"&a{i - 1};" * 10 if i else "ha"}">' for i in range(n))
    return f"<!DOCTYPE x [{entities}]>{HEAD}<rdf:Description>&a{n - 1};</rdf:Description>{TAIL}"


@pytest.mark.parametrize("xml", [
    "", "no xml", "<x/>", "<x:xmpmeta/>", HEAD, expansion(9), expansion(2), f'<!DOCTYPE x SYSTEM "file:///etc/passwd">{HEAD}{TAIL}',
    f'<!DOCTYPE x [<!ENTITY f SYSTEM "file:///etc/passwd">]>{HEAD}<rdf:Description>&f;</rdf:Description>{TAIL}',
    f'<?xml version="1.0" encoding="nope"?>{HEAD}{TAIL}',
])  # fmt: skip
def test_bad_packets_are_refused(xml):
    r = PdfReader(packet(xml))
    with pytest.raises(bpypdf.errors.PdfReadError):
        _ = r.xmp_metadata
    assert r.xmp == xml.encode()


@pytest.mark.parametrize("xml", [HEAD + "<a>" * 200 + "</a>" * 200 + TAIL, HEAD + "<a/>" * 100_001 + TAIL, HEAD + " " * 5_000_001 + TAIL])
def test_limits(xml):
    with pytest.raises(bpypdf.errors.LimitReachedError):
        _ = PdfReader(packet(xml)).xmp_metadata


def test_metadata_that_is_no_stream():
    assert PdfReader(pages(line("x"), catalog="/Metadata(x)")).xmp_metadata is None
    with pytest.raises(bpypdf.errors.PdfReadError):
        _ = PdfReader(hostile()).xmp_metadata


def test_other_encodings():
    xml = f"{HEAD}<rdf:Description xmlns:pdf='http://ns.adobe.com/pdf/1.3/' pdf:Producer='Zoë'/>{TAIL}"
    assert PdfReader(packet(("\ufeff" + xml).encode("utf-16-le"))).xmp_metadata.pdf_producer == "Zoë"
