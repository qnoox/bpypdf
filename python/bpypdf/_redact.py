"""Redaction: the options, and pictures in formats that only Pillow reads."""

from __future__ import annotations

import io
import json
from collections.abc import Iterable, Sequence
from typing import Any, Literal

from . import errors
from ._engine import Document, PictureError, floats
from .generic import DictionaryObject, NameObject, NumberObject, _load, to_pdf

Files = Literal["error", "remove", "keep"]
Fill = tuple[float, float, float] | None

_FILES = {"error": 0, "keep": 2, "remove": 4}
_UNREADABLE = {"error": 0, "keep": 8}
_SPACES = {"1": "/DeviceGray", "L": "/DeviceGray", "RGB": "/DeviceRGB", "CMYK": "/DeviceCMYK"}


def _flag(name: str, value: str, known: dict[str, int]) -> int:
    if value not in known:
        raise ValueError(f"{name} is one of {', '.join(map(repr, known))}")
    return known[value]


def redact(
    doc: Document,
    page: int,
    areas: Iterable[Sequence[float]],
    words: list[str],
    fill: Fill,
    attachments: str,
    unreadable: str,
    case_sensitive: bool = False,
) -> int:
    """`page` is zero for words in the whole document, else the object number of a page."""
    flags = case_sensitive | _flag("attachments", attachments, _FILES) | _flag("unreadable", unreadable, _UNREADABLE)
    numbers: list[float] = []
    for area in areas:
        if len(area) != 4:
            raise ValueError("an area is four numbers: x0, y0, x1, y1")
        numbers += [float(v) for v in area]
    color = () if fill is None else tuple(fill)
    if fill is not None and not (len(color) == 3 and all(0 <= v <= 1 for v in color)):
        raise ValueError("fill is three numbers from 0 to 1, or None for no box")
    changed: dict[int, int] = {}
    try:
        while True:
            try:
                return int(doc.call("redact", page, floats(numbers), json.dumps(words), floats(color), flags))
            except PictureError as e:
                num = int(str(e))
                if not num or num in changed:
                    raise errors.RedactionError("a picture under an area is in a format that cannot be changed") from None
                changed[num] = unpack(doc, num)
    except Exception:
        for num, original in changed.items():
            doc.call("move", original, num)
        raise


def unpack(doc: Document, num: int) -> int:
    """Stores an image as plain pixels, so it looks the same. Gives the number that the original has now."""
    image = _load(doc, num, "")
    filters = str(image.get("/Filter"))
    kind = next((i for i in ("JPX", "CCITTFax") if i in filters), None)
    if kind is None:
        name = "JBIG2" if "JBIG2" in filters else "an unusual JPEG" if "DCT" in filters else "an unknown"
        raise errors.RedactionError(f"a picture under an area is in {name} format, which cannot be changed")
    try:
        from PIL import Image
    except ImportError as e:
        raise errors.RedactionError(f"a picture under an area is in {kind} format, which needs Pillow: pip install pillow") from e
    try:
        picture: Any = Image.open(io.BytesIO(doc.call("image", 0, num, 0).partition(b"\n")[2]))
        picture.load()
    except Exception as e:
        raise errors.RedactionError("a picture under an area is damaged") from e
    if picture.mode not in _SPACES or image.get("/SMaskInData"):
        raise errors.RedactionError(f"a picture under an area has pixels that cannot be changed ({picture.mode})")
    new = int(doc.call("add", to_pdf(DictionaryObject({key: image.raw_get(key) for key in image}), doc)))
    doc.call("set_data", new, picture.tobytes())
    plain = _load(doc, new, "")
    plain["/Width"], plain["/Height"] = map(NumberObject, picture.size)
    if not image.get("/ImageMask"):
        plain["/BitsPerComponent"] = NumberObject(1 if picture.mode == "1" else 8)
        if "/ColorSpace" not in image:
            plain["/ColorSpace"] = NameObject(_SPACES[picture.mode])
    original = int(doc.call("add", "null"))
    doc.call("move", num, original)
    doc.call("move", new, num)
    return original
