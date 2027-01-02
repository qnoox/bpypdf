"""Building and changing documents."""

from __future__ import annotations

import json
import os
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import IO, TYPE_CHECKING, Any, Literal

from . import errors
from ._common import PdfDocument, StrByteType, page_indices
from ._engine import Document, floats, indices
from ._page import PageObject
from ._reader import PdfReader
from ._redact import Files, Fill, redact
from .constants import UserAccessPermissions
from .generic import (
    ArrayObject,
    ByteStringObject,
    DictionaryObject,
    Fit,
    IndirectObject,
    NameObject,
    RectangleObject,
    StreamObject,
    TreeObject,
    _Container,
    _load,
    to_pdf,
)

if TYPE_CHECKING:
    from .xmp import XmpInformation

_CLEAN = {"scripts": 1, "actions": 2, "attachments": 4, "multimedia": 8, "links": 16, "metadata": 32}


class PdfWriter(PdfDocument):
    """Creates a PDF, or changes a copy of an existing one with `PdfWriter(clone_from=...)`."""

    def __init__(self, fileobj: Any = None, clone_from: Any = None) -> None:
        source = clone_from if clone_from is not None else fileobj
        self._target: str | Path | None = None
        if source is None or source == "":
            self._doc = Document.blank()
            self.add_metadata({"/Producer": "bpypdf"})
            return
        if isinstance(source, PdfDocument):
            self._doc = source._doc.clone()
            return
        self._doc = PdfReader(source)._doc

    # ---- Adding pages

    def _pull(self, source: PdfDocument, pages: list[int], at: int, title: str | None, outline: bool) -> list[PageObject]:
        if source is self or source._doc is self._doc:
            # A copy to read from, because a document cannot be changed and read in one step.
            other = PdfDocument()
            other._doc = self._doc.clone()
            return self._pull(other, pages, at, title, outline)
        flags = int(outline) | (0 if title is None else 2)
        raw = self._doc.call_with("append", source._doc, (), (indices(pages), at, title or "", flags))
        self._numbers = None
        return [PageObject._live(self._doc, n, "") for n in json.loads(raw)]

    def add_page(self, page: PageObject) -> PageObject:
        """Adds a copy of a page at the end and returns the copy."""
        return self.insert_page(page, len(self.pages))

    def insert_page(self, page: PageObject, index: int = 0) -> PageObject:
        source = PdfDocument()
        source._doc = page._document
        n = source.get_page_number(page)
        if n is None:
            raise ValueError("the page was removed from its document")
        return self._pull(source, [n], self._position(index), None, False)[0]

    def _position(self, index: int) -> int:
        n = len(self.pages)
        return max(0, index + n) if index < 0 else min(index, n)

    def add_blank_page(self, width: float | None = None, height: float | None = None) -> PageObject:
        return self.insert_blank_page(width, height, len(self.pages))

    def insert_blank_page(self, width: float | None = None, height: float | None = None, index: int = 0) -> PageObject:
        """Inserts an empty page, as large as the last page unless a size is given."""
        if width is None or height is None:
            if not len(self.pages):
                raise errors.PageSizeNotDefinedError("give a width and height for the first page")
            box = self.pages[-1].mediabox
            width, height = width or box.width, height or box.height
        num = int(self._doc.call("add_blank", self._position(index), float(width), float(height)))
        self._numbers = None
        return PageObject._live(self._doc, num, "")  # type: ignore[no-any-return]

    def append(
        self,
        fileobj: StrByteType | PdfDocument,
        outline_item: str | None = None,
        pages: Any = None,
        import_outline: bool = True,
    ) -> None:
        """Adds a document, or some of its pages, at the end. See `merge`."""
        self.merge(None, fileobj, outline_item, pages, import_outline)

    def merge(
        self,
        position: int | None,
        fileobj: StrByteType | PdfDocument,
        outline_item: str | None = None,
        pages: Any = None,
        import_outline: bool = True,
    ) -> None:
        """Inserts a document at a position, with its bookmarks, links and form fields.

        `pages` picks pages: `"0:3"`, `"0,2,-1"`, `PageRange`, `(start, stop[, step])` or a list.
        `outline_item` groups the document under a new bookmark. Form fields that share a name with
        an existing one are renamed, so they keep their own values.
        """
        source = fileobj if isinstance(fileobj, PdfDocument) else PdfReader(fileobj)
        chosen = page_indices(pages, len(source.pages), source)
        self._pull(source, chosen, self._position(len(self.pages) if position is None else position), outline_item, import_outline)

    def append_pages_from_reader(self, reader: PdfReader, after_page_append: Any = None) -> None:
        for page in self._pull(reader, list(range(len(reader.pages))), len(self.pages), None, False):
            if after_page_append:
                after_page_append(page)

    def clone_document_from_reader(self, reader: PdfReader, after_page_append: Any = None) -> None:
        """Makes this a copy of `reader`, replacing what was here."""
        old, self._doc, self._numbers = self._doc, reader._doc.clone(), None
        old.close()
        if after_page_append:
            for page in self.pages:
                after_page_append(page)

    clone_reader_document_root = clone_document_from_reader

    def remove_page(self, page: int | PageObject) -> None:
        """Takes a page out. Its content is not saved, even when a bookmark still points to it."""
        i = page if isinstance(page, int) else self.get_page_number(page)
        if i is None:
            raise ValueError("the page is not in this document")
        del self.pages[i]

    # ---- Objects

    def add_object(self, obj: Any) -> IndirectObject:
        """Stores any PDF value as an object of its own."""
        ref = to_pdf(obj, self._doc)
        if isinstance(obj, _Container) and obj._doc is self._doc and obj._path == "":
            return IndirectObject(obj._num, 0, self._doc)
        num = int(self._doc.call("add", ref))
        if isinstance(obj, _Container) and obj._doc is None:
            obj._attach(self._doc, num, "")
        return IndirectObject(num, 0, self._doc)

    _add_object = add_object

    # ---- Information

    def add_metadata(self, infos: Mapping[str, Any]) -> None:
        """Sets entries of the document information: `{"/Title": "Report"}`."""
        if not isinstance(self.trailer.get("/Info"), DictionaryObject):
            self.trailer["/Info"] = IndirectObject(int(self._doc.call("add", "<<>>")), 0, self._doc)
        info = self.trailer["/Info"]
        for key, value in infos.items():
            info[key] = value if isinstance(value, (str, bytes)) else str(value)

    @property
    def metadata(self) -> Any:
        return super().metadata

    @metadata.setter
    def metadata(self, value: Mapping[str, Any] | None) -> None:
        self.trailer.pop("/Info", None)
        if value is not None:
            self.add_metadata(value)

    @property
    def xmp_metadata(self) -> XmpInformation | None:
        """The XMP metadata, parsed. Setting its entries changes the document at once."""
        return super().xmp_metadata

    @xmp_metadata.setter
    def xmp_metadata(self, value: XmpInformation | bytes | None) -> None:
        if value is None:
            self.root_object.pop("/Metadata", None)
            return
        data = value if isinstance(value, bytes) else value.stream.get_data()
        kind = {"/Type": NameObject("/Metadata"), "/Subtype": NameObject("/XML")}
        self.root_object["/Metadata"] = self.add_object(StreamObject(kind, data))

    @property
    def pdf_header(self) -> str:
        """The first line of the file, such as `%PDF-1.7`. Saving raises the version when a feature needs more."""
        return f"%PDF-{self._doc.json('info')['version']}"

    @pdf_header.setter
    def pdf_header(self, value: str | bytes) -> None:
        text = value.decode("latin-1") if isinstance(value, bytes) else value
        if not text.startswith("%PDF-"):
            raise ValueError(f"not a PDF header: {text[:20]!r}")
        self._doc.call("set_version", text[5:].strip())

    @property
    def is_encrypted(self) -> bool:
        """Always false: `encrypt` takes effect in the file that is written."""
        return False

    def generate_file_identifiers(self) -> None:
        """Gives the file a new random `/ID`. The first half, when there is one, stays: it means the same document."""
        old = self.trailer.get("/ID")
        new = ByteStringObject(os.urandom(16))
        self.trailer["/ID"] = ArrayObject([old[0] if isinstance(old, ArrayObject) and len(old) else new, new])

    def _page_ref(self, page: Any) -> IndirectObject:
        if isinstance(page, PageObject):
            page = self.get_page_number(page)
        elif isinstance(page, IndirectObject):
            return page
        if page is None:
            raise ValueError("the page is not in this document")
        return IndirectObject(self._page_numbers()[page], 0, self._doc)

    def add_outline_item(
        self,
        title: str,
        page_number: int | PageObject | IndirectObject | None,
        parent: IndirectObject | None = None,
        color: str | tuple[float, float, float] | None = None,
        bold: bool = False,
        italic: bool = False,
        fit: Fit | None = None,
        is_open: bool = True,
        uri: str = "",
    ) -> IndirectObject:
        """Adds a bookmark as the last child of `parent` and returns it, to nest others under."""
        dest = "" if page_number is None else to_pdf((fit or Fit.fit())._array(self._page_ref(page_number)), self._doc)
        if isinstance(color, str):
            h = color.lstrip("#")
            color = (int(h[:2], 16) / 255, int(h[2:4], 16) / 255, int(h[4:6], 16) / 255)
        flags = int(italic) | int(bold) << 1 | int(is_open) << 2
        up = parent.idnum if parent is not None else 0
        num = int(self._doc.call("add_outline", up, title, dest, uri, floats(color or (0, 0, 0)), flags))
        return IndirectObject(num, 0, self._doc)

    def add_outline(self) -> None:
        """In pypdf this exists and never worked. It raises the same error here."""
        raise NotImplementedError("use add_outline_item()")

    def get_outline_root(self) -> TreeObject:
        """The object all bookmarks hang on, made when it is missing."""
        root = self.root_object
        if not isinstance(root.get("/Outlines"), DictionaryObject):
            root["/Outlines"] = self.add_object(DictionaryObject({"/Type": NameObject("/Outlines")}))
        elif not isinstance(root.raw_get("/Outlines"), IndirectObject):
            root["/Outlines"] = self.add_object(DictionaryObject(root["/Outlines"].items()))
        return TreeObject._live(self._doc, root.raw_get("/Outlines").idnum, "")  # type: ignore[no-any-return]

    def add_named_destination(self, title: str, page_number: int, fit: Fit | None = None) -> None:
        self._doc.call("add_dest", title, to_pdf((fit or Fit.fit())._array(self._page_ref(page_number)), self._doc))

    def add_attachment(self, filename: str, data: str | bytes, mime: str = "", description: str = "") -> IndirectObject:
        """Embeds a file."""
        body = data.encode() if isinstance(data, str) else bytes(data)
        return IndirectObject(int(self._doc.call("attach", filename, body, mime, description)), 0, self._doc)

    def set_page_label(
        self, page_index_from: int, page_index_to: int, style: str | None = None, prefix: str | None = None, start: int = 1
    ) -> None:
        """Labels a run of pages. `style` is `/D`, `/R`, `/r`, `/A` or `/a`."""
        if not 0 <= page_index_from <= page_index_to < len(self.pages):
            raise ValueError("no such pages")
        if style is None and prefix is None:
            raise ValueError("give a style, a prefix or both")
        if style is not None and style not in ("/D", "/R", "/r", "/A", "/a"):
            raise ValueError(f"unknown label style {style!r}")
        rule = DictionaryObject()
        if style:
            rule["/S"] = NameObject(style)
        if prefix:
            rule["/P"] = prefix
        if start != 1:
            rule["/St"] = start
        rules: dict[int, Any] = {}
        tree = self.root_object.get("/PageLabels")
        if isinstance(tree, DictionaryObject) and isinstance(tree.get("/Nums"), ArrayObject):
            flat = list(tree["/Nums"])
            rules = {int(k): DictionaryObject(v.items()) for k, v in zip(flat[::2], flat[1::2])}
        after = page_index_to + 1
        if after < len(self.pages) and after not in rules:
            # What followed goes on counting where it was.
            before = max((k for k in rules if k < after), default=None)
            if before is None:
                rules[after] = DictionaryObject({"/S": NameObject("/D"), "/St": after + 1})
            else:
                rest = DictionaryObject(rules[before].items())
                rest["/St"] = int(rest.get("/St", 1)) + after - before
                rules[after] = rest
        rules = {k: v for k, v in rules.items() if not page_index_from <= k <= page_index_to}
        rules[page_index_from] = rule
        rules.setdefault(0, DictionaryObject({"/S": NameObject("/D")}))
        nums = [x for k in sorted(rules) for x in (k, rules[k])]
        self.root_object["/PageLabels"] = DictionaryObject({"/Nums": ArrayObject(nums)})

    @property
    def page_layout(self) -> str | None:
        return super().page_layout

    @page_layout.setter
    def page_layout(self, value: str) -> None:
        self.root_object["/PageLayout"] = NameObject(value)

    @property
    def page_mode(self) -> str | None:
        return super().page_mode

    @page_mode.setter
    def page_mode(self, value: str) -> None:
        self.root_object["/PageMode"] = NameObject(value)

    @property
    def viewer_preferences(self) -> Any:
        return super().viewer_preferences

    @viewer_preferences.setter
    def viewer_preferences(self, value: Mapping[str, Any]) -> None:
        """Such as `{"/HideToolbar": True}`."""
        self.root_object["/ViewerPreferences"] = DictionaryObject(value)

    def set_page_layout(self, layout: str) -> None:
        self.page_layout = layout

    def add_open_action(self, action: Mapping[str, Any]) -> None:
        """Runs an action, such as `actions.JavaScript`, when the document is opened."""
        if action.get("/S") != "/JavaScript" or not isinstance(action.get("/JS"), str):
            raise ValueError("only JavaScript actions can run when a document is opened")
        self.add_js(action["/JS"])

    def add_js(self, javascript: str) -> None:
        """Adds a script that viewers run when the document is opened."""
        root = self.root_object
        names = root.get("/Names")
        if not isinstance(names, DictionaryObject):
            root["/Names"] = names = DictionaryObject()
        old = names.get("/JavaScript")
        entries = list(old["/Names"]) if isinstance(old, DictionaryObject) and "/Names" in old else []
        action = DictionaryObject({"/S": NameObject("/JavaScript"), "/JS": javascript})
        entries += [f"bpypdf-{len(entries) // 2:06}", self.add_object(action)]
        # The names in a name tree have to be in order.
        pairs = sorted(zip(entries[::2], entries[1::2]), key=lambda p: p[0])
        names["/JavaScript"] = DictionaryObject({"/Names": ArrayObject([x for p in pairs for x in p])})

    # ---- Annotations

    def add_annotation(self, page_number: int | PageObject, annotation: Mapping[str, Any]) -> DictionaryObject:
        page = self.pages[page_number] if isinstance(page_number, int) else page_number
        return page.add_annotation(DictionaryObject(annotation))

    def add_uri(self, page_number: int | PageObject, uri: str, rect: Iterable[float]) -> DictionaryObject:
        """Makes an area of a page a link to a web address."""
        action = DictionaryObject({"/S": NameObject("/URI"), "/URI": uri})
        return self._link(page_number, rect, {"/A": action})

    def add_link(
        self, page_number: int | PageObject, target: int | PageObject, rect: Iterable[float], fit: Fit | None = None
    ) -> DictionaryObject:
        """Makes an area of a page a link to another page."""
        return self._link(page_number, rect, {"/Dest": (fit or Fit.fit())._array(self._page_ref(target))})

    def _link(self, page: int | PageObject, rect: Iterable[float], what: dict[str, Any]) -> DictionaryObject:
        body = {"/Subtype": NameObject("/Link"), "/Rect": ArrayObject(RectangleObject(rect)._data), "/Border": [0, 0, 0]}
        return self.add_annotation(page, {**body, **what})

    def remove_annotations(self, subtypes: str | Iterable[str] | None = None) -> None:
        """Removes annotations from every page, all of them or only some subtypes such as `/Link`."""
        for page in self.pages:
            page.remove_annotations(subtypes)

    def remove_links(self) -> None:
        self.remove_annotations("/Link")

    def remove_images(self) -> None:
        """Removes all images from the pages and the file."""
        for page in self.pages:
            page.remove_images()

    def remove_text(self) -> None:
        """Removes all text from the pages, and the structure tree, which can repeat it."""
        for page in self.pages:
            page.remove_text()
        for key in ("/StructTreeRoot", "/MarkInfo"):
            self.root_object.pop(key, None)

    # ---- Forms

    def fill(self, values: Mapping[str, Any], *, flatten: bool = False) -> None:
        """Fills form fields by full name, or by last name when that is unique.

        Text takes a string. A check box takes `True`, `False` or one of its `states`. A list that
        allows several values takes a list. The new values are drawn into the page, so every viewer
        shows them. `flatten` then turns the whole form into plain page content.
        """
        fields = {}
        if any(isinstance(v, bool) for v in values.values()):
            fields = self.get_fields() or {}
        for name, given in values.items():
            value = given
            if isinstance(value, bool):
                hits = [f for n, f in fields.items() if n == name or n.endswith("." + name)]
                on = next((s for f in hits for s in f.states if s != "/Off"), "/Yes")
                value = on if value else "/Off"
            many = value if isinstance(value, (list, tuple)) else [value]
            texts = ["" if v is None else str(v) for v in many]
            if isinstance(value, NameObject) or (len(texts) == 1 and self._is_button(name, texts[0])):
                texts = [t.removeprefix("/") for t in texts]
            self._doc.call("fill", name, json.dumps(texts), 1)
        if flatten:
            self.flatten()

    def set_need_appearances_writer(self, state: bool = True) -> None:
        """Asks viewers to draw the form fields themselves. bpypdf draws what it fills in, so it does not need this."""
        if not isinstance(self.root_object.get("/AcroForm"), DictionaryObject):
            self.root_object["/AcroForm"] = self.add_object(DictionaryObject({"/Fields": ArrayObject()}))
        self.root_object["/AcroForm"]["/NeedAppearances"] = bool(state)

    def reattach_fields(self, page: PageObject | None = None) -> list[DictionaryObject]:
        """Adds fields that are on a page but missing from the form, and returns them."""
        if not isinstance(self.root_object.get("/AcroForm"), DictionaryObject):
            self.root_object["/AcroForm"] = self.add_object(DictionaryObject())
        form = self.root_object["/AcroForm"]
        if not isinstance(form.get("/Fields"), ArrayObject):
            form["/Fields"] = ArrayObject()
        fields = form["/Fields"]
        known = {r.idnum for r in fields._raw_values() if isinstance(r, IndirectObject)}
        added = []
        for p in self.pages if page is None else [page]:
            notes = p.annotations
            for i in range(len(notes) if notes is not None else 0):
                note = notes[i]  # type: ignore[index]
                if not isinstance(note, DictionaryObject) or note.get("/Subtype") != "/Widget" or "/FT" not in note:
                    continue
                ref = notes.raw_get(i)  # type: ignore[union-attr]
                if not isinstance(ref, IndirectObject):
                    ref = self.add_object(DictionaryObject(note._raw_items()))
                    notes[i] = ref  # type: ignore[index]
                # A field with a parent is in the form already, below it.
                if ref.idnum not in known and "/Parent" not in note:
                    known.add(ref.idnum)
                    fields.append(ref)
                    added.append(ref.get_object())
        return added

    def _is_button(self, name: str, value: str) -> bool:
        if not value.startswith("/"):
            return False
        fields = self.get_fields() or {}
        return any(f.field_type == "/Btn" for n, f in fields.items() if n == name or n.endswith("." + name))

    def update_page_form_field_values(
        self, page: Any, fields: Mapping[str, Any], flags: int = 0, auto_regenerate: bool | None = True, flatten: bool = False
    ) -> None:
        """pypdf's name for `fill`. Field names cover the whole document, so `page` is not used."""
        self.fill(fields, flatten=flatten)

    def flatten(self) -> int:
        """Turns form fields into plain page content. Returns how many there were."""
        return int(self._doc.call("flatten", 0, 0))

    # ---- Safety and size

    def sanitize(
        self,
        *,
        scripts: bool = True,
        actions: bool = True,
        attachments: bool = True,
        multimedia: bool = True,
        links: bool = False,
        metadata: bool = False,
    ) -> dict[str, int]:
        """Removes active content and reports what was removed.

        By default that is JavaScript, XFA forms, launch, submit and remote actions, attached files
        and multimedia. Web links and metadata stay unless asked for.
        """
        chosen = {
            "scripts": scripts,
            "actions": actions,
            "attachments": attachments,
            "multimedia": multimedia,
            "links": links,
            "metadata": metadata,
        }
        what = sum(_CLEAN[k] for k, on in chosen.items() if on)
        return {r["kind"]: r["count"] for r in self._doc.json("sanitize", what)}

    def redact(
        self,
        text: str | Iterable[str],
        *,
        case_sensitive: bool = False,
        fill: Fill = (0, 0, 0),
        attachments: Files = "error",
        unreadable: Literal["error", "keep"] = "error",
    ) -> int:
        """Takes words out of the whole document for good, and gives the number of places.

        The characters are removed from the pages, and from everything else that can repeat them:
        annotations, form fields, bookmarks, metadata, and texts for screen readers. Where they were
        on a page, a box is drawn in the colour `fill`, or nothing if it is `None`. Pictures lose
        what is under the box. After that the whole document is searched again.

        Like `search`, this finds text, not what a picture shows. If something cannot be checked it
        raises `RedactionError` and changes nothing:

        - The document has attachments. `attachments="remove"` removes them, `"keep"` leaves them.
        - There is text in a font without readable characters. `unreadable="keep"` leaves it.
        """
        words = [text] if isinstance(text, str) else list(text)
        return redact(self._doc, 0, (), words, fill, attachments, unreadable, case_sensitive)

    def encrypt(
        self,
        user_password: str,
        owner_password: str | None = None,
        *,
        algorithm: str = "AES-256",
        permissions_flag: int = UserAccessPermissions.all(),
    ) -> None:
        """Encrypts the document when it is written.

        `algorithm` is `AES-256` (PDF 2.0) or `AES-128`, for old viewers. RC4 is broken and is
        refused. Without `owner_password` a random one is set, so nobody holds owner rights.
        """
        bits = {"AES-256": 256, "AES-128": 128}.get(algorithm)
        if bits is None:
            raise ValueError(f"{algorithm!r} is not offered; use 'AES-256' or 'AES-128'")
        code = "utf-8" if bits == 256 else "latin-1"
        owner = os.urandom(24).hex() if owner_password is None else owner_password
        try:
            user_bytes, owner_bytes = user_password.encode(code), owner.encode(code)
        except UnicodeEncodeError:
            raise ValueError("AES-128 passwords are limited to Latin-1 characters; use AES-256") from None
        # The low 32 bits as a signed number, with the reserved bits set as the format demands.
        flags = (int(permissions_flag) & 0xFFFFFFFC | 0xFFFFF0C0) & 0xFFFFFFFF
        self._doc.call("encrypt", user_bytes, owner_bytes, bits, flags - (1 << 32), os.urandom(32))

    def compress_identical_objects(self, remove_identicals: bool = True, remove_orphans: bool = True) -> int:
        """Merges identical images, fonts and streams. Unused objects are never written anyway."""
        return int(self._doc.call("dedupe")) if remove_identicals else 0

    # ---- Writing

    def to_bytes(self, *, compact: bool = False) -> bytes:
        """The finished PDF. `compact` packs objects into compressed streams (PDF 1.5)."""
        return self._doc.call("save", int(compact))

    def write(self, stream: str | Path | IO[Any], *, compact: bool = False) -> tuple[bool, Any]:
        """Writes the PDF to a path or a binary file."""
        data = self.to_bytes(compact=compact)
        if isinstance(stream, (str, Path)):
            Path(stream).write_bytes(data)
            return True, stream
        stream.write(data)
        return False, stream

    def get_object(self, reference: int | IndirectObject) -> Any:
        return _load(self._doc, reference if isinstance(reference, int) else reference.idnum, "")

    def __repr__(self) -> str:
        return "<PdfWriter>"
