"""Ready-made annotations for `PdfWriter.add_annotation` and `PageObject.add_annotation`."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import Any

from .constants import AnnotationFlag
from .generic import ArrayObject, DictionaryObject, Fit, NameObject, RectangleObject, _num

__all__ = [
    "NO_FLAGS",
    "AnnotationDictionary",
    "Ellipse",
    "FreeText",
    "Highlight",
    "Line",
    "Link",
    "PolyLine",
    "Polygon",
    "Popup",
    "Rectangle",
    "Text",
]

Point = tuple[float, float]

NO_FLAGS = AnnotationFlag(0)


def _color(value: str | Sequence[float]) -> ArrayObject:
    """From `ff0000`, `#ff0000` or numbers from 0 to 1."""
    if isinstance(value, str):
        h = value.lstrip("#")
        if len(h) != 6:
            raise ValueError(f"not a colour: {value!r}")
        value = [int(h[i : i + 2], 16) / 255 for i in (0, 2, 4)]
    return ArrayObject([_num(v) for v in value])


def _around(points: Iterable[Point]) -> RectangleObject:
    xs, ys = zip(*points)
    return RectangleObject((min(xs), min(ys), max(xs), max(ys)))


class AnnotationDictionary(DictionaryObject):
    """An annotation of any kind: fill in `/Subtype`, `/Rect` and what belongs to it."""

    def __init__(self) -> None:
        super().__init__({"/Type": NameObject("/Annot")})

    @property
    def flags(self) -> AnnotationFlag:
        return AnnotationFlag(self.get("/F", 0))

    @flags.setter
    def flags(self, value: int) -> None:
        self["/F"] = int(value)


class _Annotation(AnnotationDictionary):
    def __init__(self, subtype: str, rect: Iterable[float], title_bar: str | None = None, **entries: Any) -> None:
        super().__init__()
        self["/Subtype"] = NameObject(subtype)
        self["/Rect"] = ArrayObject(RectangleObject(rect)._data)
        #: Printed along with the page.
        self["/F"] = 4
        if title_bar is not None:
            self["/T"] = title_bar
        for key, value in entries.items():
            if value is not None:
                self[f"/{key}"] = value


class Text(_Annotation):
    """A note that opens from an icon."""

    def __init__(self, *, rect: Iterable[float], text: str, open: bool = False, **more: Any) -> None:
        super().__init__("/Text", rect, Contents=text, Open=open, **more)


class FreeText(_Annotation):
    """Text written on the page."""

    def __init__(
        self,
        *,
        text: str,
        rect: Iterable[float],
        font: str = "Helvetica",
        bold: bool = False,
        italic: bool = False,
        font_size: str | float = 14,
        font_color: str = "000000",
        border_color: str | None = "000000",
        background_color: str | None = "ffffff",
        **more: Any,
    ) -> None:
        size = float(font_size.removesuffix("pt")) if isinstance(font_size, str) else float(font_size)
        rgb = " ".join(f"{float(v):g}" for v in _color(border_color or font_color))
        family = "".join(c for c in font if c.isalnum() or c in " -")
        style = f"font: {'italic ' * italic}{'bold ' * bold}{size:g}pt {family}; color: #{font_color.lstrip('#')}"
        _color(font_color)
        super().__init__("/FreeText", rect, Contents=text, DA=f"/Helv {size:g} Tf {rgb} rg", DS=style, **more)
        if background_color:
            self["/C"] = _color(background_color)
        if not border_color:
            self["/BS"] = DictionaryObject({"/W": 0})


class Line(_Annotation):
    def __init__(self, *, p1: Point, p2: Point, rect: Iterable[float] | None = None, text: str = "", **more: Any) -> None:
        super().__init__("/Line", rect or _around((p1, p2)), Contents=text, **more)
        self["/L"] = ArrayObject([_num(v) for v in (*p1, *p2)])


class _Path(_Annotation):
    def __init__(self, subtype: str, vertices: Sequence[Point], **more: Any) -> None:
        if len(vertices) < 2:
            raise ValueError("a path needs at least two points")
        super().__init__(subtype, _around(vertices), **more)
        self["/Vertices"] = ArrayObject([_num(v) for p in vertices for v in p])


class PolyLine(_Path):
    def __init__(self, *, vertices: Sequence[Point], **more: Any) -> None:
        super().__init__("/PolyLine", vertices, **more)


class Polygon(_Path):
    def __init__(self, *, vertices: Sequence[Point], **more: Any) -> None:
        super().__init__("/Polygon", vertices, IT=NameObject("/PolygonCloud"), **more)


class _Shape(_Annotation):
    def __init__(self, subtype: str, rect: Iterable[float], interior_color: str | None, **more: Any) -> None:
        super().__init__(subtype, rect, **more)
        if interior_color:
            self["/IC"] = _color(interior_color)


class Rectangle(_Shape):
    def __init__(self, rect: Iterable[float], *, interior_color: str | None = None, **more: Any) -> None:
        super().__init__("/Square", rect, interior_color, **more)


class Ellipse(_Shape):
    def __init__(self, rect: Iterable[float], *, interior_color: str | None = None, **more: Any) -> None:
        super().__init__("/Circle", rect, interior_color, **more)


class Highlight(_Annotation):
    """Marks text. `quad_points` has eight numbers for each marked box; without it, `rect` is marked.

    `[Highlight(rect=r) for r in hit.rects]` marks a search result.
    """

    def __init__(
        self, *, rect: Iterable[float], quad_points: Iterable[float] | None = None, highlight_color: str = "ffff00", **more: Any
    ) -> None:
        rect = RectangleObject(rect)
        x0, y0, x1, y1 = rect._data
        super().__init__("/Highlight", rect._data, C=_color(highlight_color), **more)
        self["/QuadPoints"] = ArrayObject([_num(v) for v in quad_points or (x0, y1, x1, y1, x0, y0, x1, y0)])


class Popup(_Annotation):
    """The window of another annotation, which must be on the page already."""

    def __init__(self, *, rect: Iterable[float], parent: DictionaryObject | None = None, open: bool = False, **more: Any) -> None:
        super().__init__("/Popup", rect, Open=open, **more)
        if parent is not None:
            if parent.indirect_reference is None:
                raise ValueError("add the parent to a page first")
            self["/Parent"] = parent.indirect_reference


class Link(_Annotation):
    """A link to a web address or, by page index, to a page."""

    def __init__(
        self,
        *,
        rect: Iterable[float],
        border: Any = None,
        url: str | None = None,
        target_page_index: int | None = None,
        fit: Fit | None = None,
    ) -> None:
        if (url is None) == (target_page_index is None):
            raise ValueError("give either url or target_page_index")
        super().__init__("/Link", rect, Border=ArrayObject(border or [0, 0, 0]))
        if url is not None:
            self["/A"] = DictionaryObject({"/S": NameObject("/URI"), "/URI": url})
        else:
            # The page is filled in when the link is added to one.
            self["/Dest"] = ArrayObject([target_page_index, *(fit or Fit.fit())._tail()])
