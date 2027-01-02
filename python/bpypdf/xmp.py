"""XMP metadata: the XML packet that describes a document, next to the older `/Info` entries.

The XML of a PDF comes from whoever made the file. Document types and entities are refused, which rules
out both expansion attacks and reading other files, and there are limits on size, depth and elements.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Iterator
from datetime import datetime, timedelta, timezone
from typing import Any
from xml.parsers import expat

from . import errors
from .generic import StreamObject

__all__ = ["XmpInformation"]

MAX_BYTES = 5_000_000
MAX_ELEMENTS = 100_000
MAX_DEPTH = 100

RDF = "http://www.w3.org/1999/02/22-rdf-syntax-ns#"
DC = "http://purl.org/dc/elements/1.1/"
XMP = "http://ns.adobe.com/xap/1.0/"
PDF = "http://ns.adobe.com/pdf/1.3/"
XMPMM = "http://ns.adobe.com/xap/1.0/mm/"
PDFAID = "http://www.aiim.org/pdfa/ns/id/"
PDFX = "http://ns.adobe.com/pdfx/1.3/"
_XMLNS = "http://www.w3.org/2000/xmlns/"
_PREFIX = {DC: "dc", XMP: "xmp", PDF: "pdf", XMPMM: "xmpMM", PDFAID: "pdfaid", PDFX: "pdfx"}

_EMPTY = f"""<?xpacket begin="\ufeff" id="W5M0MpCehiHzreSzNTczkc9d"?>
<x:xmpmeta xmlns:x="adobe:ns:meta/">
<rdf:RDF xmlns:rdf="{RDF}">
<rdf:Description rdf:about=""/>
</rdf:RDF>
</x:xmpmeta>
<?xpacket end="r"?>"""

_DATE = re.compile(r"(\d{4})(?:-(\d\d)(?:-(\d\d)(?:T(\d\d):(\d\d)(?::(\d\d)(?:\.(\d+))?)?(Z|[+-]\d\d:\d\d)?)?)?)?", re.ASCII)
_NOT_XML = re.compile("[^\t\n\r\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")


def _check(data: bytes) -> None:
    """Reads the XML once without keeping anything, so what follows is known to be harmless."""
    if len(data) > MAX_BYTES:
        raise errors.LimitReachedError(f"the XMP metadata is larger than {MAX_BYTES} bytes")
    parser = expat.ParserCreate()
    depth = count = 0

    def doctype(*_: Any) -> None:
        raise errors.PdfReadError("the XMP metadata declares a document type")

    def start(*_: Any) -> None:
        nonlocal depth, count
        depth, count = depth + 1, count + 1
        if depth > MAX_DEPTH or count > MAX_ELEMENTS:
            raise errors.LimitReachedError("the XMP metadata has too many elements")

    def end(*_: Any) -> None:
        nonlocal depth
        depth -= 1

    parser.StartDoctypeDeclHandler = parser.EntityDeclHandler = doctype
    parser.StartElementHandler, parser.EndElementHandler = start, end
    parser.Parse(data, True)


def _read_date(text: str) -> datetime:
    """A date with any precision, as UTC without a time zone."""
    m = _DATE.fullmatch(text.strip())
    if m is None:
        raise ValueError(f"not an XMP date: {text!r}")
    year, month, day, hour, minute, second, fraction, zone = m.groups()
    micro = int(((fraction or "0") + "00000")[:6])
    date = datetime(int(year), int(month or 1), int(day or 1), int(hour or 0), int(minute or 0), int(second or 0), micro)
    if zone and zone != "Z":
        offset = timedelta(hours=int(zone[1:3]), minutes=int(zone[4:]))
        date += offset if zone[0] == "-" else -offset
    return date


def _write_date(value: Any) -> str:
    if not isinstance(value, datetime):
        return str(value)
    if value.tzinfo is not None:
        value = value.astimezone(timezone.utc).replace(tzinfo=None)
    return f"{value.isoformat(timespec='microseconds')}Z"


def _same(value: str) -> str:
    return value


def _entry(ns: str, name: str, kind: str, doc: str, dates: bool = False) -> Any:
    read: Callable[[str], Any] = _read_date if dates else _same

    def get(self: XmpInformation) -> Any:
        return self._get(ns, name, kind, read)

    def put(self: XmpInformation, value: Any) -> None:
        if dates and value is not None:
            value = _write_date(value) if kind == "" else [_write_date(v) for v in value]
        self._set(ns, name, kind, value)

    return property(get, put, doc=doc)


class XmpInformation:
    """The XMP metadata of a document.

    Every entry can be read and set; `None` removes it. Lists of names are lists, and texts in several
    languages are dictionaries such as `{"x-default": "Report", "de": "Bericht"}`. Entries of
    `writer.xmp_metadata` change the document at once. Dates are in UTC.
    """

    def __init__(self, stream: StreamObject) -> None:
        from xml.dom import minidom

        self.stream = stream
        data = stream.get_data()
        try:
            _check(data)
            self._dom: Any = minidom.parseString(data)
        except (expat.ExpatError, ValueError, LookupError) as e:
            raise errors.PdfReadError(f"the XMP metadata is not valid XML: {e}") from e
        roots = self._dom.getElementsByTagNameNS(RDF, "RDF")
        if not roots:
            raise errors.PdfReadError("the XMP metadata has no rdf:RDF element")
        self.rdf_root: Any = roots[0]

    @classmethod
    def create(cls) -> XmpInformation:
        """Empty metadata, to fill and then assign to `writer.xmp_metadata`."""
        return cls(StreamObject(data=_EMPTY.encode()))

    # ---- Reading

    def _descriptions(self, about: str) -> list[Any]:
        return [d for d in self.rdf_root.getElementsByTagNameNS(RDF, "Description") if d.getAttributeNS(RDF, "about") == about]

    def get_element(self, about_uri: str, namespace: str, name: str) -> Iterator[Any]:
        """The XML nodes of one entry, elements and attributes alike."""
        for d in self._descriptions(about_uri):
            attribute = d.getAttributeNodeNS(namespace, name)
            if attribute is not None:
                yield attribute
            yield from d.getElementsByTagNameNS(namespace, name)

    def get_nodes_in_namespace(self, about_uri: str, namespace: str) -> Iterator[Any]:
        """The XML nodes of every entry with this namespace."""
        for d in self._descriptions(about_uri):
            yield from (a for a in d.attributes.values() if a.namespaceURI == namespace)
            yield from (c for c in d.childNodes if c.namespaceURI == namespace)

    def _get(self, ns: str, name: str, kind: str, read: Callable[[str], Any]) -> Any:
        nodes = list(self.get_element("", ns, name))
        if kind == "":
            return read(_text(nodes[0])) if nodes else None
        if kind == "Alt":
            texts: dict[str, str] = {}
            for node in nodes:
                items = _items(node, ("Alt",))
                if items is None:
                    texts["x-default"] = _text(node)
                for item in items or ():
                    texts[item.getAttribute("xml:lang")] = _text(item)
            return texts
        values: list[Any] = []
        for node in nodes:
            # Some programs write an unordered list where an ordered one belongs, and the other way round.
            items = _items(node, ("Seq", "Bag"))
            values += [read(_text(x)) for x in ([node] if items is None else items)]
        return values

    @property
    def custom_properties(self) -> dict[str, str]:
        """The document's own entries, which have no fixed names."""
        return {
            re.sub("\u2182([0-9A-Fa-f]{4})", lambda m: chr(int(m[1], 16)), node.localName): _text(node)
            for node in self.get_nodes_in_namespace("", PDFX)
        }

    # ---- Changing

    def _set(self, ns: str, name: str, kind: str, value: Any) -> None:
        for d in self._descriptions(""):
            attribute = d.getAttributeNodeNS(ns, name)
            if attribute is not None:
                d.removeAttributeNode(attribute)
            for old in d.getElementsByTagNameNS(ns, name):
                old.parentNode.removeChild(old)
        if value is not None and (kind == "" or value):
            places = self._descriptions("")
            if not places:
                places = [self.rdf_root.appendChild(self._element(RDF, "rdf", "Description"))]
                places[0].setAttributeNS(RDF, "rdf:about", "")
            node = places[0].appendChild(self._element(ns, _PREFIX[ns], name))
            if kind == "":
                self._write(node, value)
            else:
                box = node.appendChild(self._element(RDF, "rdf", kind))
                for v in value.items() if kind == "Alt" else value:
                    item = box.appendChild(self._element(RDF, "rdf", "li"))
                    if kind == "Alt":
                        item.setAttribute("xml:lang", _clean(v[0]))
                    self._write(item, v[1] if kind == "Alt" else v)
        self.stream.set_data(self._bytes())

    def _element(self, ns: str, prefix: str, name: str) -> Any:
        node = self._dom.createElementNS(ns, f"{prefix}:{name}")
        # The packet may not know the prefix, or use it for something else.
        if ns != RDF or self.rdf_root.prefix != "rdf":
            node.setAttributeNS(_XMLNS, f"xmlns:{prefix}", ns)
        return node

    def _write(self, node: Any, value: Any) -> None:
        node.appendChild(self._dom.createTextNode(_clean(value)))

    def _bytes(self) -> bytes:
        # Node by node, which leaves out the XML declaration: a packet must not have one.
        parts: Iterable[Any] = self._dom.childNodes
        for node in parts:
            if node.nodeType == node.PROCESSING_INSTRUCTION_NODE and node.target == "xpacket" and node.data.startswith("end"):
                # There is no padding, so nobody can change the packet in place.
                node.data = 'end="r"'
        return b"\n".join(node.toxml(encoding="utf-8") for node in parts)

    dc_contributor = _entry(DC, "contributor", "Bag", "People who contributed.")
    dc_coverage = _entry(DC, "coverage", "", "Extent or scope.")
    dc_creator = _entry(DC, "creator", "Seq", "The authors, the most important one first.")
    dc_date = _entry(DC, "date", "Seq", "Dates that matter to the document.", dates=True)
    dc_description = _entry(DC, "description", "Alt", "Description by language.")
    dc_format = _entry(DC, "format", "", "The file type, such as `application/pdf`.")
    dc_identifier = _entry(DC, "identifier", "", "A unique identifier.")
    dc_language = _entry(DC, "language", "Bag", "Languages used.")
    dc_publisher = _entry(DC, "publisher", "Bag", "Publishers.")
    dc_relation = _entry(DC, "relation", "Bag", "Related documents.")
    dc_rights = _entry(DC, "rights", "Alt", "Rights by language.")
    dc_source = _entry(DC, "source", "", "The work this one comes from.")
    dc_subject = _entry(DC, "subject", "Bag", "Keywords.")
    dc_title = _entry(DC, "title", "Alt", "Title by language.")
    dc_type = _entry(DC, "type", "Bag", "Kinds of document.")
    pdf_keywords = _entry(PDF, "Keywords", "", "Keywords as one text.")
    pdf_pdfversion = _entry(PDF, "PDFVersion", "", "The PDF version, such as `1.7`.")
    pdf_producer = _entry(PDF, "Producer", "", "The program that made the PDF.")
    xmp_create_date = _entry(XMP, "CreateDate", "", "When the document was created.", dates=True)
    xmp_modify_date = _entry(XMP, "ModifyDate", "", "When the document was last changed.", dates=True)
    xmp_metadata_date = _entry(XMP, "MetadataDate", "", "When the metadata was last changed.", dates=True)
    xmp_creator_tool = _entry(XMP, "CreatorTool", "", "The program the document was written with.")
    xmpmm_document_id = _entry(XMPMM, "DocumentID", "", "Identifies the document in all its versions.")
    xmpmm_instance_id = _entry(XMPMM, "InstanceID", "", "Identifies this version.")
    pdfaid_part = _entry(PDFAID, "part", "", "Part of PDF/A the document claims to follow.")
    pdfaid_conformance = _entry(PDFAID, "conformance", "", "Level of PDF/A the document claims to follow.")


def _text(node: Any) -> str:
    if node.nodeType == node.ATTRIBUTE_NODE:
        return str(node.nodeValue)
    return "".join(c.data for c in node.childNodes if c.nodeType in (c.TEXT_NODE, c.CDATA_SECTION_NODE))


def _items(node: Any, kinds: tuple[str, ...]) -> list[Any] | None:
    """The items of a list, or `None` when the node is no list."""
    if node.nodeType == node.ATTRIBUTE_NODE:
        return None
    for kind in kinds:
        lists = node.getElementsByTagNameNS(RDF, kind)
        if lists:
            return [item for x in lists for item in x.getElementsByTagNameNS(RDF, "li")]
    return None


def _clean(value: Any) -> str:
    text = str(value)
    if _NOT_XML.search(text):
        raise ValueError(f"XML cannot hold all characters of {text[:40]!r}")
    return text
