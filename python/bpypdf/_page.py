"""Pages."""

from __future__ import annotations

import io
import math
import re
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Literal, overload

from . import errors
from ._engine import Document, floats
from ._redact import Files, Fill, redact
from ._visit import ALL_SIDES, PLAIN_TEXT, TextRequest, Visitor
from .generic import (
    ArrayObject,
    ContentStream,
    DictionaryObject,
    IndirectObject,
    NameObject,
    NumberObject,
    RectangleObject,
    StreamObject,
    _load,
    to_pdf,
)

if TYPE_CHECKING:
    from ._common import PdfDocument

Matrix = tuple[float, float, float, float, float, float]


class Transformation:
    """An affine transform, built step by step: `Transformation().rotate(45).translate(10, 20)`."""

    def __init__(self, ctm: Sequence[float] = (1, 0, 0, 1, 0, 0)) -> None:
        if len(ctm) != 6:
            raise ValueError("a transformation has six numbers")
        self.ctm: Matrix = tuple(float(v) for v in ctm)  # type: ignore[assignment]

    @property
    def matrix(self) -> tuple[tuple[float, float, float], ...]:
        a, b, c, d, e, f = self.ctm
        return (a, b, 0.0), (c, d, 0.0), (e, f, 1.0)

    @staticmethod
    def compress(matrix: Sequence[Sequence[float]]) -> Matrix:
        """The six numbers of a 3 by 3 `matrix`."""
        return matrix[0][0], matrix[0][1], matrix[1][0], matrix[1][1], matrix[2][0], matrix[2][1]

    def transform(self, other: Transformation) -> Transformation:
        """This one first, then `other`."""
        a, b, c, d, e, f = self.ctm
        A, B, C, D, E, F = other.ctm
        return Transformation((a * A + b * C, a * B + b * D, c * A + d * C, c * B + d * D, e * A + f * C + E, e * B + f * D + F))

    def translate(self, tx: float = 0, ty: float = 0) -> Transformation:
        return self.transform(Transformation((1, 0, 0, 1, tx, ty)))

    def scale(self, sx: float | None = None, sy: float | None = None) -> Transformation:
        if sx is None and sy is None:
            raise ValueError("give sx, sy or both")
        sx, sy = (sy if sx is None else sx), (sx if sy is None else sy)
        assert sx is not None and sy is not None
        return self.transform(Transformation((sx, 0, 0, sy, 0, 0)))

    def rotate(self, rotation: float) -> Transformation:
        """Counter-clockwise, in degrees."""
        quarter = {0.0: (1, 0), 90.0: (0, 1), 180.0: (-1, 0), 270.0: (0, -1)}.get(float(rotation % 360))
        cos, sin = quarter or (math.cos(math.radians(rotation)), math.sin(math.radians(rotation)))
        return self.transform(Transformation((cos, sin, -sin, cos, 0, 0)))

    def apply_on(self, pt: Sequence[float]) -> tuple[float, float]:
        a, b, c, d, e, f = self.ctm
        return a * pt[0] + c * pt[1] + e, b * pt[0] + d * pt[1] + f

    def __repr__(self) -> str:
        return f"Transformation(ctm={self.ctm})"


@dataclass(frozen=True)
class TableCell:
    """A cell of a table. One that covers several rows or columns is there once."""

    text: str
    #: Its first row and column, from zero, and how many of each it covers.
    row: int
    column: int
    rows: int
    columns: int
    bbox: tuple[float, float, float, float]


@dataclass(frozen=True)
class Table:
    """A table on a page, with its box in points."""

    bbox: tuple[float, float, float, float]
    #: The text of every row. Where a cell covers more than one place, the others are empty.
    rows: list[list[str]]
    cells: list[TableCell]
    _markdown: str = field(repr=False, compare=False)

    def to_markdown(self) -> str:
        """The table in Markdown, with its first row as the header."""
        return self._markdown


@dataclass(frozen=True)
class Word:
    """A word and its box in points, with the origin at the bottom left of the page."""

    text: str
    x0: float
    y0: float
    x1: float
    y1: float
    size: float
    font: str
    #: Words with the same number are on the same line.
    line: int

    @property
    def rect(self) -> tuple[float, float, float, float]:
        return self.x0, self.y0, self.x1, self.y1


@dataclass(frozen=True)
class SearchResult:
    """One hit. `rects` has a box for every line the text runs over."""

    page_number: int
    text: str
    rects: tuple[tuple[float, float, float, float], ...]


class ImageFile:
    """An image on a page. The data is only read when it is used."""

    def __init__(self, page: PageObject, info: dict[str, Any], index: int) -> None:
        self._page, self._index = page, index
        self._file: tuple[str, bytes] | None = None
        self._num: int = info["num"]
        self._name: str = info["name"]
        self.width: int = info["width"]
        self.height: int = info["height"]
        self.filter: str = info["filter"]

    def _load(self) -> tuple[str, bytes]:
        if self._file is None:
            raw = self._page._document.call("image", self._page._num, self._num, self._index)
            ext, _, data = raw.partition(b"\n")
            self._file = ext.decode(), data
        return self._file

    @property
    def extension(self) -> str:
        """`jpg`, `jp2`, `png`, `tif`, `jb2`, or `bin` for pixels in an unusual colour space."""
        return self._load()[0]

    @property
    def data(self) -> bytes:
        """A complete image file."""
        return self._load()[1]

    @property
    def name(self) -> str:
        """The name in the PDF and the extension. It is safe as a file name: a PDF cannot put a path in it."""
        stem = re.sub(r"[^\w.+-]+", "_", self._name)[:100].strip(".")
        return f"{stem or 'image'}.{self.extension}"

    @property
    def indirect_reference(self) -> IndirectObject | None:
        return IndirectObject(self._num, 0, self._page._doc) if self._num else None

    def replace(self, new_image: Any, **options: Any) -> None:
        """Puts a Pillow image in the place of this one, wherever the document uses it.

        `options` go to Pillow's PDF writer, such as `quality=90` for photos. Pictures keep their
        place and size on the page. An image in the page's own content cannot be replaced.
        """
        try:
            from PIL import Image
        except ImportError as e:
            raise errors.DependencyError("ImageFile.replace needs Pillow: pip install pillow") from e
        if not self._num:
            raise TypeError("an inline image cannot be replaced")
        if not isinstance(new_image, Image.Image):
            raise TypeError("the new image is a Pillow image")
        doc = self._page._document
        out = io.BytesIO()
        new_image.save(out, "PDF", **options)
        made = Document.open(out.getvalue(), b"")
        try:
            num = made.json("images", made.json("pages")[0])[0]["num"]
            new = int(doc.call_with("import", made, (), (num,)))
        finally:
            made.close()
        old, fresh = _load(doc, self._num, ""), _load(doc, new, "")
        for key in ("/OC", "/StructParent"):
            # Whether the picture shows, and what it means to a screen reader.
            if key in old:
                fresh[key] = old.raw_get(key)
        doc.call("move", new, self._num)
        self._file = None
        info = next(i for i in self._page._document.json("images", self._page._num) if i["num"] == self._num)
        self.width, self.height, self.filter = info["width"], info["height"], info["filter"]

    @property
    def image(self) -> Any:
        """The image as a Pillow object. Needs Pillow; everything else here does not."""
        try:
            from PIL import Image
        except ImportError as e:
            raise errors.DependencyError("ImageFile.image needs Pillow: pip install pillow") from e
        return Image.open(io.BytesIO(self.data))

    def __repr__(self) -> str:
        return f"ImageFile(name={self._name!r}, {self.width}x{self.height}, {self.filter or 'raw'})"


class ImageList(Sequence[ImageFile]):
    """The images of a page, by position or by resource name."""

    def __init__(self, page: PageObject) -> None:
        inline = 0
        self._items: list[ImageFile] = []
        for info in page._document.json("images", page._num):
            self._items.append(ImageFile(page, info, inline))
            inline += info["num"] == 0

    def keys(self) -> list[str]:
        return [i._name for i in self._items]

    def __len__(self) -> int:
        return len(self._items)

    def __getitem__(self, index: Any) -> Any:
        if isinstance(index, str):
            for i in self._items:
                if i._name == index.lstrip("/"):
                    return i
            raise KeyError(index)
        return self._items[index]


def _box(key: str, doc: str) -> Any:
    def get(self: PageObject) -> RectangleObject:
        r = RectangleObject(self._document.json("box", self._num, key))
        r._owner = (self, "/" + key)
        return r

    def put(self: PageObject, value: Iterable[float]) -> None:
        self["/" + key] = ArrayObject(RectangleObject(value)._data)

    return property(get, put, doc=doc)


class PageObject(DictionaryObject):
    """A page. It is also its PDF dictionary: `page["/Resources"]["/Font"]`."""

    @property
    def _document(self) -> Document:
        if self._doc is None:
            raise errors.PyPdfError("this page is not in a document")
        return self._doc

    @staticmethod
    def create_blank_page(pdf: Any = None, width: float | None = None, height: float | None = None) -> PageObject:
        """A new empty page in a document of its own, ready to draw on or to add to a writer."""
        if width is None or height is None:
            if pdf is None or not len(pdf.pages):
                raise errors.PageSizeNotDefinedError("give a width and height")
            box = pdf.pages[-1].mediabox
            width, height = width or box.width, height or box.height
        doc = Document.blank()
        num = int(doc.call("add_blank", 0, float(width), float(height)))
        return PageObject._live(doc, num, "")  # type: ignore[no-any-return]

    mediabox = _box("MediaBox", "The full page area, in points.")
    cropbox = _box("CropBox", "What viewers show. The media box unless the page says otherwise.")
    bleedbox = _box("BleedBox", "The area with bleed, for printing.")
    trimbox = _box("TrimBox", "The page after trimming.")
    artbox = _box("ArtBox", "The area of the content proper.")

    @property
    def page_number(self) -> int | None:
        """Position in the document from zero, or `None` when the page was taken out."""
        pages = self._document.json("pages")
        return pages.index(self._num) if self._num in pages else None

    @property
    def user_unit(self) -> float:
        return float(self.get("/UserUnit", 1))

    # ---- Text

    def extract_text(
        self,
        *args: Any,
        orientations: int | Iterable[int] = ALL_SIDES,
        space_width: float | None = None,
        visitor_operand_before: Visitor | None = None,
        visitor_operand_after: Visitor | None = None,
        visitor_text: Visitor | None = None,
        extraction_mode: str = "plain",
        **options: Any,
    ) -> str:
        """The text of the page.

        `orientations` picks text by its direction, in degrees. `space_width` is the width of a space
        in thousandths of the font size, for files whose fonts state it wrongly.

        `visitor_text(text, cm, tm, font, size)` sees each piece of text as it is found.
        `visitor_operand_before` and `visitor_operand_after(operator, operands, cm, tm)` see every
        drawing command. `cm` always maps to the page, inside reused parts too. `extract_words` is
        faster and simpler when you only need positions.

        `extraction_mode="layout"` keeps columns where they are, using spaces. Its options are
        `layout_mode_space_vertically`, `layout_mode_scale_weight`, `layout_mode_strip_rotated` and
        `layout_mode_font_height_weight`. Rotated text stays unless `layout_mode_strip_rotated` is true.
        """
        if not (args or options or visitor_operand_before or visitor_operand_after or visitor_text or space_width is not None) and (
            orientations is ALL_SIDES and extraction_mode == "plain"
        ):
            return self._document.call("text", self._num, *PLAIN_TEXT).decode()
        ask = TextRequest(
            args, orientations, space_width, extraction_mode, visitor_operand_before, visitor_operand_after, visitor_text, options
        )
        return ask.run(self._document, self._num, self)

    def extract_xform_text(
        self,
        xform: StreamObject,
        orientations: int | Iterable[int] = ALL_SIDES,
        space_width: float | None = None,
        visitor_operand_before: Visitor | None = None,
        visitor_operand_after: Visitor | None = None,
        visitor_text: Visitor | None = None,
    ) -> str:
        """The text of one form XObject of this document."""
        if xform._doc is not self._doc or xform._path or xform.get("/Subtype") != "/Form":
            raise ValueError("not a form XObject of this document")
        ask = TextRequest((), orientations, space_width, "plain", visitor_operand_before, visitor_operand_after, visitor_text, {})
        return ask.run(self._document, xform._num, self)

    def extract_words(self) -> list[Word]:
        """Every word with its box, size and font, in drawing order."""
        got = self._document.json("words", self._num)
        names = got["fonts"]
        return [Word(w["text"], w["x0"], w["y0"], w["x1"], w["y1"], w["size"], names[w["font"]], w["line"]) for w in got["words"]]

    def to_markdown(self) -> str:
        """The page as Markdown: headings, paragraphs, lists, tables, code, bold, italic and links.

        Headings come from the bookmarks, or from the size of the type compared with the rest of the
        page. `PdfReader.to_markdown` does the whole document, where there is more to compare with.
        """
        return self._document.call("page_markdown", self._num).decode()

    def find_tables(self, *, lines: bool = True) -> list[Table]:
        """The tables on the page, from top to bottom.

        Tables are found by the lines and boxes that are drawn. With `lines=False` they are guessed
        from how the words line up, for tables without lines.
        """
        out = []
        for t in self._document.json("tables", self._num, int(lines)):
            rows = [[""] * t["cols"] for _ in range(t["rows"])]
            cells = [TableCell(c["text"], c["row"], c["col"], c["rows"], c["cols"], tuple(c["bbox"])) for c in t["cells"]]
            for c in cells:
                rows[c.row][c.column] = c.text
            out.append(Table(tuple(t["bbox"]), rows, cells, t["markdown"]))
        return out

    def search(self, query: str, *, case_sensitive: bool = False, limit: int = 1000) -> list[SearchResult]:
        """Finds text on this page. Line breaks and spaces match each other."""
        n = self.page_number
        return [] if n is None else _search(self._document, query, n, n + 1, limit, case_sensitive)

    # ---- Geometry

    @property
    def rotation(self) -> int:
        """Clockwise rotation in degrees: 0, 90, 180 or 270."""
        value = self.get("/Rotate", 0)
        return int(value) // 90 * 90 % 360 if isinstance(value, (int, float)) else 0

    @rotation.setter
    def rotation(self, angle: float) -> None:
        if angle % 90:
            raise ValueError("pages rotate in steps of 90 degrees")
        self["/Rotate"] = NumberObject(angle % 360)

    def rotate(self, angle: int) -> PageObject:
        """Turns the page clockwise by a multiple of 90 degrees."""
        self.rotation = self.rotation + angle
        return self

    def add_transformation(self, ctm: Transformation | Sequence[float], expand: bool = False) -> None:
        """Transforms the page's content. `expand` fits the page size to the result."""
        self._document.call("transform", self._num, floats(_ctm(ctm)), int(expand))

    def scale(self, sx: float, sy: float) -> None:
        """Scales content, boxes and annotations."""
        self.add_transformation((sx, 0, 0, sy, 0, 0))
        self._each_rectangle(lambda r: RectangleObject(r).scale(sx, sy))

    def scale_by(self, factor: float) -> None:
        self.scale(factor, factor)

    def scale_to(self, width: float, height: float) -> None:
        self.scale(width / self.mediabox.width, height / self.mediabox.height)

    def _each_rectangle(self, change: Any) -> None:
        for key in ("/MediaBox", "/CropBox", "/BleedBox", "/TrimBox", "/ArtBox"):
            if key in self or key == "/MediaBox":
                box = getattr(self, key[1:].lower())
                self[key] = ArrayObject(change(box._data)._data)
        for a in self.annotations or ():
            if isinstance(a, DictionaryObject) and isinstance(a.get("/Rect"), ArrayObject):
                a["/Rect"] = ArrayObject(change(list(a["/Rect"]))._data)
                if "/QuadPoints" in a:
                    del a["/QuadPoints"]

    def transfer_rotation_to_content(self) -> None:
        """Bakes `/Rotate` into the content, so the page looks the same with a rotation of 0."""
        if not self.rotation:
            return
        box = self.mediabox
        t = Transformation().rotate(-self.rotation)
        corners = [t.apply_on(p) for p in (box.lower_left, box.upper_right)]
        t = t.translate(-min(x for x, _ in corners), -min(y for _, y in corners))

        def turn(r: Sequence[float]) -> RectangleObject:
            (x0, y0), (x1, y1) = t.apply_on(r[:2]), t.apply_on(r[2:])
            return RectangleObject((min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)))

        self.add_transformation(t)
        self._each_rectangle(turn)
        self["/Rotate"] = NumberObject(0)

    # ---- Combining pages

    def merge_page(self, page2: PageObject, expand: bool = False, over: bool = True) -> None:
        """Draws another page on top of this one, or below it with `over=False`."""
        self.merge_transformed_page(page2, Transformation(), over, expand)

    def merge_transformed_page(
        self, page2: PageObject, ctm: Transformation | Sequence[float], over: bool = True, expand: bool = False
    ) -> None:
        """Draws another page after transforming it. Stamping one page many times stores it once."""
        flags = int(over) | int(expand) << 1
        self._document.call_with("stamp", page2._document, (self._num,), (page2._num, floats(_ctm(ctm)), flags))

    def merge_scaled_page(self, page2: PageObject, scale: float, over: bool = True, expand: bool = False) -> None:
        self.merge_transformed_page(page2, Transformation().scale(scale), over, expand)

    def merge_rotated_page(self, page2: PageObject, rotation: float, over: bool = True, expand: bool = False) -> None:
        self.merge_transformed_page(page2, Transformation().rotate(rotation), over, expand)

    def merge_translated_page(self, page2: PageObject, tx: float, ty: float, over: bool = True, expand: bool = False) -> None:
        self.merge_transformed_page(page2, Transformation().translate(tx, ty), over, expand)

    # ---- Content

    def get_contents(self) -> ContentStream | None:
        """The page's content streams, decoded and joined. Give it to `replace_contents` after changing it."""
        return ContentStream(self.content) if "/Contents" in self else None

    def replace_contents(self, content: StreamObject | Iterable[Any] | None) -> None:
        """Replaces what the page draws; `None` empties it."""
        if content is None:
            self.pop("/Contents", None)
        else:
            self.content = (content if isinstance(content, ContentStream) else ContentStream(content)).get_data()

    @property
    def content(self) -> bytes:
        """The decoded content. Assign to replace it."""
        return self._document.call("content", self._num)

    @content.setter
    def content(self, data: bytes) -> None:
        self._document.call("set_content", self._num, data)

    def compress_content_streams(self, level: int = -1) -> None:
        """Joins the content into one compressed stream."""
        self.content = self.content

    def remove_text(self) -> None:
        """Removes all text from the content, not just from view. Text inside images stays."""
        self._document.call("strip", self._num, 1)

    def remove_images(self) -> None:
        """Removes all images from the content and the file."""
        self._document.call("strip", self._num, 2)

    def redact(
        self,
        areas: Iterable[Sequence[float]],
        *,
        fill: Fill = (0, 0, 0),
        attachments: Files = "error",
        unreadable: Literal["error", "keep"] = "error",
    ) -> int:
        """Takes everything in some areas out of the page for good, and gives the number of characters.

        An area is `(x0, y0, x1, y1)` in points, such as `SearchResult.rects` has. Characters that it
        touches go, and so do shapes and parts of pictures under it. Annotations and form fields that
        it touches go as a whole. Nothing outside the page changes: bookmarks and metadata can still
        have the same text, which `PdfWriter.redact` finds. See there for the options.
        """
        return redact(self._document, self._num, areas, [], fill, attachments, unreadable)

    @property
    def images(self) -> ImageList:
        """The images on the page, inline ones and those inside form XObjects included."""
        return ImageList(self)

    @property
    def annotations(self) -> ArrayObject | None:
        value = self.get("/Annots")
        return value if isinstance(value, ArrayObject) else None

    @annotations.setter
    def annotations(self, value: Iterable[Any] | None) -> None:
        if value is None:
            self.pop("/Annots", None)
        else:
            self["/Annots"] = ArrayObject(value)

    def add_annotation(self, annotation: DictionaryObject | dict[str, Any]) -> DictionaryObject:
        """Adds an annotation and returns it as it is in the document."""
        body = DictionaryObject(annotation)
        body["/Type"] = NameObject("/Annot")
        body["/P"] = self.indirect_reference
        dest = body.get("/Dest")
        if isinstance(dest, ArrayObject) and len(dest) and isinstance(dest[0], int):
            # Within a document a target is the page object; a number would mean another file.
            body["/Dest"] = ArrayObject([IndirectObject(self._document.json("pages")[dest[0]], 0, self._doc), *dest[1:]])
        num = int(self._document.call("add", to_pdf(body, self._document)))
        if self.annotations is None:
            self["/Annots"] = ArrayObject()
        self.annotations.append(IndirectObject(num, 0, self._doc))  # type: ignore[union-attr]
        return DictionaryObject._live(self._document, num, "")  # type: ignore[no-any-return]

    def remove_annotations(self, subtypes: str | Iterable[str] | None = None) -> None:
        """Removes annotations, all of them or only some subtypes such as `/Link`."""
        kinds = None if subtypes is None else {subtypes} if isinstance(subtypes, str) else set(subtypes)
        notes = self.annotations
        for i in reversed(range(len(notes) if notes is not None else 0)):
            a = notes[i]  # type: ignore[index]
            if kinds is None or (isinstance(a, DictionaryObject) and a.get("/Subtype") in kinds):
                del notes[i]  # type: ignore[union-attr]

    def add_action(self, trigger: str, action: DictionaryObject) -> None:
        """Does something when the page is opened or closed, after what it does already. See `actions`."""
        key = {"open": "/O", "close": "/C"}[trigger]
        if not isinstance(self.get("/AA"), DictionaryObject):
            self["/AA"] = DictionaryObject()
        place, seen = self["/AA"], 0
        while isinstance(place.get(key), DictionaryObject) and seen < 1000:
            place, key, seen = place[key], "/Next", seen + 1
            following = place.get("/Next")
            if isinstance(following, ArrayObject):
                following.append(action)
                return
        place[key] = action

    def delete_action(self, trigger: str) -> None:
        """Removes what happens when the page is opened or closed."""
        actions = self.get("/AA")
        if isinstance(actions, DictionaryObject):
            actions.pop({"open": "/O", "close": "/C"}[trigger], None)
            if not len(actions):
                del self["/AA"]

    def flatten(self) -> int:
        """Draws annotations into the page and removes them, links aside. Returns how many."""
        return int(self._document.call("flatten", self._num, 1))

    def __repr__(self) -> str:
        return f"<PageObject {self.page_number}>" if self._doc is not None else "<PageObject>"


def _ctm(t: Transformation | Sequence[float]) -> Sequence[float]:
    return t.ctm if isinstance(t, Transformation) else Transformation(t).ctm


def _search(doc: Document, query: str, start: int, stop: int, limit: int, exact: bool) -> list[SearchResult]:
    hits = doc.json("search", query, start, stop, limit, int(exact))
    return [SearchResult(h["page"], h["text"], tuple(tuple(r) for r in h["rects"])) for h in hits]


class PageList(Sequence[PageObject]):
    """The pages of a document. `del pages[i]` takes one out."""

    def __init__(self, owner: PdfDocument) -> None:
        self._owner = owner

    def _numbers(self) -> list[int]:
        return self._owner._page_numbers()

    def __len__(self) -> int:
        return len(self._numbers())

    @overload
    def __getitem__(self, index: int) -> PageObject: ...
    @overload
    def __getitem__(self, index: slice) -> list[PageObject]: ...
    def __getitem__(self, index: Any) -> Any:
        doc = self._owner._doc
        if isinstance(index, slice):
            return [PageObject._live(doc, n, "") for n in self._numbers()[index]]
        try:
            return PageObject._live(doc, self._numbers()[index], "")
        except IndexError:
            raise IndexError("page index out of range") from None

    def __iter__(self) -> Iterator[PageObject]:
        # A copy, so pages can be removed while looping.
        for n in list(self._numbers()):
            yield PageObject._live(self._owner._doc, n, "")

    def __delitem__(self, index: int | slice) -> None:
        numbers = list(self._numbers())
        del numbers[index]
        self._owner._set_pages(numbers)

    def reverse(self) -> None:
        self._owner._set_pages(self._numbers()[::-1])

    def move(self, index: int, to: int) -> None:
        """Moves a page to another position."""
        numbers = list(self._numbers())
        numbers.insert(to, numbers.pop(index))
        self._owner._set_pages(numbers)

    def __repr__(self) -> str:
        return f"<{len(self)} pages>"
