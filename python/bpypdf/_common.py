"""What readers and writers share."""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import IO, TYPE_CHECKING, Any

from ._engine import Document, numbers
from ._page import PageList, PageObject, SearchResult, _search
from .constants import UserAccessPermissions
from .generic import ArrayObject, Destination, DictionaryObject, IndirectObject, StreamObject, _load, to_pdf

if TYPE_CHECKING:
    from .xmp import XmpInformation

StrByteType = str | Path | IO[bytes] | bytes | bytearray | memoryview


def read_input(source: StrByteType) -> bytes:
    if isinstance(source, (bytes, bytearray, memoryview)):
        return bytes(source)
    if isinstance(source, (str, Path)):
        return Path(source).read_bytes()
    if hasattr(source, "seek") and (not hasattr(source, "seekable") or source.seekable()):
        source.seek(0)
    data = source.read()
    if not isinstance(data, bytes):
        raise TypeError("open the file in binary mode")
    return data


_DATE = re.compile(r"(?:D:)?(\d{4})(\d\d)?(\d\d)?(\d\d)?(\d\d)?(\d\d)?\s*(?:([Zz+-])\s*(\d\d)?'?(\d\d)?)?")


def parse_date(text: str) -> datetime | None:
    m = _DATE.match(text)
    if not m:
        return None
    y, mo, d, h, mi, s, sign, oh, om = m.groups()
    zone = None
    if sign:
        shift = timedelta(hours=int(oh or 0), minutes=int(om or 0))
        zone = timezone(-shift if sign == "-" else shift) if shift < timedelta(hours=24) else timezone.utc
    try:
        return datetime(int(y), int(mo or 1), int(d or 1), int(h or 0), int(mi or 0), int(s or 0), tzinfo=zone)
    except ValueError:
        return None


class DocumentInformation(dict[str, Any]):
    """The document's `/Info` dictionary as a snapshot, with properties for the usual entries."""

    def _text(self, key: str) -> str | None:
        v = self.get(key)
        return str(v) if isinstance(v, str) else None

    title = property(lambda s: s._text("/Title"))
    author = property(lambda s: s._text("/Author"))
    subject = property(lambda s: s._text("/Subject"))
    keywords = property(lambda s: s._text("/Keywords"))
    creator = property(lambda s: s._text("/Creator"))
    producer = property(lambda s: s._text("/Producer"))
    title_raw = property(lambda s: s.get("/Title"))
    author_raw = property(lambda s: s.get("/Author"))
    subject_raw = property(lambda s: s.get("/Subject"))
    keywords_raw = property(lambda s: s.get("/Keywords"))
    creator_raw = property(lambda s: s.get("/Creator"))
    producer_raw = property(lambda s: s.get("/Producer"))
    creation_date_raw = property(lambda s: s._text("/CreationDate"))
    modification_date_raw = property(lambda s: s._text("/ModDate"))

    @property
    def creation_date(self) -> datetime | None:
        return parse_date(self.creation_date_raw or "")

    @property
    def modification_date(self) -> datetime | None:
        return parse_date(self.modification_date_raw or "")


class Field(dict[str, Any]):
    """A form field, with pypdf's keys (`/T`, `/FT`, `/V`, ...) and plain attributes."""

    def __init__(self, raw: dict[str, Any], doc: Document) -> None:
        self.name: str = raw["name"]
        #: `/Tx` text, `/Btn` button, `/Ch` choice or `/Sig` signature.
        self.field_type: str = "/" + raw["kind"]
        button = raw["kind"] == "Btn"
        self.value: str | list[str] | None = raw["values"] if len(raw["values"]) > 1 else raw["value"]
        if button and self.value is not None:
            self.value = f"/{self.value}"
        self.default_value: str | None = raw["default"]
        self.flags: int = raw["flags"]
        #: `(value, label)` pairs of a choice field.
        self.options: list[tuple[str, str]] = [(o["value"], o["label"]) for o in raw["options"]]
        #: What a check box or radio button can be set to.
        self.states: list[str] = ["/" + s for s in raw["states"]]
        #: Pages the field is on, from zero.
        self.pages: list[int] = [p for p in raw["pages"] if p >= 0]
        self.tooltip: str = raw["tooltip"]
        self.indirect_reference = IndirectObject(raw["num"], 0, doc)
        super().__init__({"/T": self.name.rpartition(".")[2], "/FT": self.field_type})
        for key, value in (("/V", self.value), ("/DV", self.default_value), ("/TU", self.tooltip)):
            if value:
                self[key] = value
        if self.flags:
            self["/Ff"] = self.flags
        if self.states:
            self["/_States_"] = self.states
        elif self.options:
            self["/_States_"] = [list(o) if o[0] != o[1] else o[0] for o in self.options]


@dataclass(frozen=True)
class Finding:
    """Something `audit()` found. `severity` is `high`, `medium` or `info`."""

    severity: str
    kind: str
    detail: str
    object_number: int


class EmbeddedFile:
    """An attached file. Its content is only read when it is used."""

    def __init__(self, doc: Document, raw: dict[str, Any]) -> None:
        self._doc = doc
        self._num: int = raw["num"]
        #: As stored in the PDF. It can hold path separators: never use it as a path unchecked.
        self.name: str = raw["name"]
        self.size: int | None = raw["size"] if raw["size"] >= 0 else None
        self.description: str = raw["description"]

    @property
    def content(self) -> bytes:
        return self._doc.call("data", self._num, 1)

    def __repr__(self) -> str:
        return f"<EmbeddedFile {self.name!r}>"


class PdfDocument:
    """Base of `PdfReader` and `PdfWriter`."""

    _doc: Document
    _numbers: list[int] | None = None

    # ---- Pages

    def _page_numbers(self) -> list[int]:
        self._doc._require()
        if self._numbers is None:
            self._numbers = self._doc.json("pages")
        return self._numbers

    def _set_pages(self, order: list[int]) -> None:
        self._doc.call("set_pages", numbers(order))
        self._numbers = None

    @property
    def pages(self) -> PageList:
        return PageList(self)

    def get_page(self, page_number: int) -> PageObject:
        return self.pages[page_number]

    def get_num_pages(self) -> int:
        return len(self.pages)

    def get_page_number(self, page: PageObject) -> int | None:
        return self._page_numbers().index(page._num) if page._doc is self._doc and page._num in self._page_numbers() else None

    @property
    def page_labels(self) -> list[str]:
        """The label of every page, such as `iv` or `A-3`."""
        return self._doc.json("labels")  # type: ignore[no-any-return]

    # ---- Text

    def extract_text(self, extraction_mode: str = "plain") -> list[str]:
        """The text of every page, extracted on several threads."""
        if extraction_mode not in ("plain", "layout"):
            raise ValueError("extraction_mode is 'plain' or 'layout'")
        return self._doc.json("texts", numbers(self._page_numbers()), int(extraction_mode == "layout"))  # type: ignore[no-any-return]

    def to_markdown(self, *, headers: bool = True) -> str:
        """The whole document as Markdown: headings, paragraphs, lists, tables, code, bold, italic and links.

        Headings come from the bookmarks, or from the size of the type compared with the rest of the
        text. Columns are read one after the other. `headers=False` leaves out headers, footers and
        page numbers that repeat. Pictures are not included; `PageObject.images` has them.
        """
        return self._markdown(range(len(self._page_numbers())), headers)

    def _markdown(self, pages: Iterable[int], headers: bool) -> str:
        """The pages with these indices as one Markdown text."""
        every = self._page_numbers()
        return self._doc.call("markdown", numbers([every[i] for i in pages]), int(not headers)).decode()

    def search(self, query: str, *, case_sensitive: bool = False, limit: int = 1000) -> list[SearchResult]:
        """Finds text in the whole document, with its position on the page."""
        return _search(self._doc, query, 0, len(self._page_numbers()), limit, case_sensitive)

    # ---- Objects

    @property
    def trailer(self) -> DictionaryObject:
        return DictionaryObject._live(self._doc, 0, "")  # type: ignore[no-any-return]

    @property
    def root_object(self) -> DictionaryObject:
        """The document catalog."""
        return self.trailer["/Root"]  # type: ignore[no-any-return]

    _root_object = root_object

    def get_object(self, reference: int | IndirectObject) -> Any:
        num = reference if isinstance(reference, int) else reference.idnum
        return _load(self._doc, num, "")

    # ---- Information

    @property
    def metadata(self) -> DocumentInformation | None:
        # The trailer of a locked document can be read, but what it says is that there is nothing.
        self._page_numbers()
        info = self.trailer.get("/Info")
        return DocumentInformation(info.items()) if isinstance(info, DictionaryObject) else None

    @property
    def xmp(self) -> bytes | None:
        """The XMP packet as stored: XML, not parsed."""
        stream = self.root_object.get("/Metadata")
        return stream.get_data() if isinstance(stream, StreamObject) else None

    @property
    def xmp_metadata(self) -> XmpInformation | None:
        """The XMP metadata, parsed."""
        stream = self.root_object.get("/Metadata")
        if not isinstance(stream, StreamObject):
            return None
        from .xmp import XmpInformation

        return XmpInformation(stream)

    @property
    def page_layout(self) -> str | None:
        """How viewers lay out pages, such as `/TwoColumnLeft`."""
        return self.root_object.get("/PageLayout")

    @property
    def page_mode(self) -> str | None:
        """What viewers show beside the page, such as `/UseOutlines`."""
        return self.root_object.get("/PageMode")

    @property
    def viewer_preferences(self) -> DictionaryObject | None:
        value = self.root_object.get("/ViewerPreferences")
        return value if isinstance(value, DictionaryObject) else None

    def _destination(self, title: str, target: dict[str, Any]) -> Destination:
        page = target["page"] if target["page"] >= 0 else None
        ref = None if page is None else IndirectObject(self._page_numbers()[page], 0, self._doc)
        return Destination(title, ref, page, "/" + (target["fit"] or "Fit"), target["args"])

    @property
    def outline(self) -> list[Any]:
        """The bookmarks. The children of an item are a list right after it."""
        top: list[Any] = []
        stack = [top]
        for raw in self._doc.json("outline"):
            item = self._destination(raw["title"], raw["target"])
            item.uri = raw["uri"] or None
            item.color, item.bold, item.italic = tuple(raw["color"]), raw["bold"], raw["italic"]
            item.is_open = raw["open"]
            item.indirect_reference = IndirectObject(raw["num"], 0, self._doc)
            level = min(raw["level"], len(stack))
            if level == len(stack):
                stack[-1].append([])
                stack.append(stack[-1][-1])
            del stack[level + 1 :]
            stack[level].append(item)
        return top

    @property
    def named_destinations(self) -> dict[str, Destination]:
        return {d["name"]: self._destination(d["name"], d["target"]) for d in self._doc.json("dests")}

    def get_destination_page_number(self, destination: Destination) -> int | None:
        return destination.page_number

    @property
    def open_destination(self) -> Destination | str | None:
        """Where viewers open the document: a destination, or the name of one."""
        target = self.root_object.get("/OpenAction")
        if not isinstance(target, ArrayObject) or len(target) < 2:
            return target if isinstance(target, str) else None
        ref = target.raw_get(0)
        pages = self._page_numbers()
        known = isinstance(ref, IndirectObject) and ref.idnum in pages
        number = pages.index(ref.idnum) if known else None
        return Destination("OpenAction", ref if known else None, number, str(target[1]), list(target)[2:])

    @property
    def threads(self) -> ArrayObject | None:
        """The article threads, which lead a reader through columns."""
        value = self.root_object.get("/Threads")
        return value if isinstance(value, ArrayObject) else None

    # ---- Attachments

    @property
    def attachment_list(self) -> list[EmbeddedFile]:
        return [EmbeddedFile(self._doc, a) for a in self._doc.json("attachments")]

    @property
    def attachments(self) -> dict[str, list[bytes]]:
        """Attached files by name. A name can be used more than once."""
        out: dict[str, list[bytes]] = {}
        for a in self.attachment_list:
            out.setdefault(a.name, []).append(a.content)
        return out

    # ---- Forms

    def get_fields(self) -> dict[str, Field] | None:
        """Form fields by full name, or `None` when there is no form."""
        if "/AcroForm" not in self.root_object:
            return None
        return {f["name"]: Field(f, self._doc) for f in self._doc.json("fields")}

    def get_form_text_fields(self, full_qualified_name: bool = False) -> dict[str, Any]:
        """The values of the text fields."""
        out: dict[str, Any] = {}
        for name, field in (self.get_fields() or {}).items():
            if field.field_type == "/Tx":
                short = name if full_qualified_name else name.rpartition(".")[2]
                out[name if short in out else short] = field.value
        return out

    @property
    def xfa(self) -> dict[str, bytes] | None:
        """The parts of an XFA form by name, or `None` when there is no form."""
        form = self.root_object.get("/AcroForm")
        if not isinstance(form, DictionaryObject):
            return None
        parts = form.get("/XFA")
        if not isinstance(parts, ArrayObject):
            return {}
        pairs = zip(parts[::2], parts[1::2])
        return {str(name): part.get_data() for name, part in pairs if isinstance(part, StreamObject)}

    def get_pages_showing_field(self, field: Field | DictionaryObject | IndirectObject) -> list[PageObject]:
        """The pages a form field is on."""
        ref = getattr(field, "indirect_reference", None)
        if not isinstance(ref, IndirectObject):
            raise ValueError("not a form field of this document")
        node = ref.get_object()
        above, steps = node, 0
        while isinstance(above, DictionaryObject) and "/FT" not in above and steps < 64:
            above, steps = above.get("/Parent"), steps + 1
        if not isinstance(above, DictionaryObject) or "/FT" not in above:
            raise ValueError("not a form field of this document")
        boxes = {ref.idnum} if node.get("/Subtype") == "/Widget" else set()
        kids = node.get("/Kids") if not boxes else None
        for kid in kids._raw_values() if isinstance(kids, ArrayObject) else []:
            box = kid.get_object() if isinstance(kid, IndirectObject) else None
            if isinstance(box, DictionaryObject) and "/T" not in box:
                boxes.add(kid.idnum)
        shown = []
        for page in self.pages:
            notes = page.annotations
            on = notes._raw_values() if notes is not None else []
            shown += [page for a in on if isinstance(a, IndirectObject) and a.idnum in boxes]
        return shown

    def _form_fields(self) -> DictionaryObject | None:
        form = self.root_object.get("/AcroForm")
        return form if isinstance(form, DictionaryObject) and isinstance(form.get("/Fields"), ArrayObject) else None

    def add_form_topname(self, name: str) -> DictionaryObject | None:
        """Puts all form fields under a new one, so `a` becomes `name.a`. `None` when there is no form."""
        form = self._form_fields()
        if form is None:
            return None
        kids = form["/Fields"]._raw_values()
        num = int(self._doc.call("add", to_pdf(DictionaryObject({"/T": name, "/Kids": ArrayObject(kids)}), self._doc)))
        top = IndirectObject(num, 0, self._doc)
        for kid in kids:
            field = kid.get_object() if isinstance(kid, IndirectObject) else None
            if isinstance(field, DictionaryObject):
                field["/Parent"] = top
        form["/Fields"] = ArrayObject([top])
        return top.get_object()  # type: ignore[no-any-return]

    def rename_form_topname(self, name: str) -> DictionaryObject | None:
        """Renames the first field at the top, such as the one `add_form_topname` made."""
        form = self._form_fields()
        top = form["/Fields"][0] if form is not None and len(form["/Fields"]) else None
        if not isinstance(top, DictionaryObject):
            return None
        top["/T"] = name
        return top

    # ---- Safety

    def audit(self) -> list[Finding]:
        """Lists scripts, launch actions, attachments and other things a page view does not need."""
        return [Finding(f["severity"], f["kind"], f["detail"], f["num"]) for f in self._doc.json("audit")]

    @property
    def user_access_permissions(self) -> UserAccessPermissions | None:
        """What the encryption allows users to do, or `None` when the file is not encrypted."""
        info = self._doc.json("info")
        return UserAccessPermissions(info["permissions"] & 0xFFFFFFFF) if info["encrypted"] else None

    # ---- Lifetime

    def close(self) -> None:
        """Frees the document's memory now instead of when it is collected."""
        self._doc.close()

    def __enter__(self) -> Any:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()


def page_indices(pages: Any, count: int, owner: PdfDocument | None = None) -> list[int]:
    """Page indices for any of the forms pypdf accepts."""
    from .pagerange import PageRange, parse_pages

    if pages is None:
        return list(range(count))
    if isinstance(pages, str):
        return parse_pages(pages, count)
    if isinstance(pages, (PageRange, slice)):
        return list(range(*PageRange(pages).indices(count)))
    if isinstance(pages, tuple):
        return list(range(*slice(*pages).indices(count)))
    if isinstance(pages, Iterable):
        out = []
        for p in pages:
            i = owner.get_page_number(p) if isinstance(p, PageObject) and owner else p
            if not isinstance(i, int) or not -count <= i < count:
                raise IndexError(f"no page {p!r}; the document has {count}")
            out.append(i % count)
        return out
    raise TypeError("pages is a PageRange, a string like '0:3', a tuple or a list")
