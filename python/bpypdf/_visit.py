"""The options and visitor functions of `extract_text()`."""

from __future__ import annotations

import logging
import warnings
from collections.abc import Callable, Iterable
from typing import Any

from ._engine import Document, floats
from .generic import DictionaryObject, IndirectObject, NameObject, _free_operands

logger = logging.getLogger("bpypdf")

Visitor = Callable[..., None]

_SIDES = {0: 16, 90: 32, 180: 64, 270: 128}
_LAYOUT = {"space_vertically": True, "scale_weight": 1.25, "strip_rotated": False, "font_height_weight": 1.0}

ALL_SIDES = (0, 90, 180, 270)
# What `TextRequest` makes of a call without options, which is nearly every call.
PLAIN_TEXT = (0xF0, floats((-1.0, 1.25, 1.0)))


class TextRequest:
    """What one call of `extract_text()` asks for, in the engine's terms."""

    def __init__(
        self,
        args: tuple[Any, ...],
        orientations: int | Iterable[int],
        space_width: float | None,
        extraction_mode: str,
        before: Visitor | None,
        after: Visitor | None,
        text: Visitor | None,
        more: dict[str, Any],
    ) -> None:
        if extraction_mode not in ("plain", "layout"):
            raise ValueError("extraction_mode is 'plain' or 'layout'")
        # pypdf's older calls begin with two strings that mean nothing today.
        rest = args[2:] if args and isinstance(args[0], str) else args
        if rest:
            orientations = rest[0]
            if len(rest) > 1:
                space_width = rest[1]
        if isinstance(orientations, int):
            orientations = (orientations,)
        if not isinstance(orientations, Iterable) or isinstance(orientations, str):
            raise TypeError("orientations is an angle or several: 0, 90, 180, 270")
        if space_width is not None and not isinstance(space_width, (int, float)):
            raise TypeError("space_width is a number")
        layout = dict(_LAYOUT)
        for name, value in more.items():
            key = name.removeprefix("layout_mode_")
            if name != key and key in layout:
                layout[key] = value
            elif value is not None:
                warnings.warn(f"extract_text() has no option {name!r}; it is ignored", stacklevel=4)
        self.before, self.after, self.text = before, after, text
        self.layout = extraction_mode == "layout"
        if self.layout:
            for name, visitor in (("before", before), ("after", after), ("text", text)):
                if visitor is not None:
                    logger.warning("the %s visitor is ignored in layout mode", name)
            flags = 1 | (not layout["space_vertically"]) << 1 | bool(layout["strip_rotated"]) << 2 | 0xF0
            self.sizes = (-1.0, layout["scale_weight"], layout["font_height_weight"])
        else:
            flags = sum({_SIDES.get(a, 0) for a in orientations})
            self.sizes = (-1.0 if space_width is None else max(float(space_width), 0.0), 1.25, 1.0)
        self.flags = int(flags)

    def run(self, doc: Document, num: int, owner: Any) -> str:
        if self.layout or not (self.before or self.after or self.text):
            return doc.call("text", num, self.flags, floats(self.sizes)).decode()
        return self._visit(doc, num, owner)

    def _visit(self, doc: Document, num: int, owner: Any) -> str:
        """Calls the visitors in the order things are drawn."""
        got = doc.json("visit", num, self.flags | bool(self.before or self.after) << 3, floats(self.sizes))
        runs: list[Any] = got["runs"]
        fonts: dict[tuple[int, str], DictionaryObject | None] = {}
        done = 0

        def show(until: int) -> None:
            nonlocal done
            while done < len(runs) and runs[done][1] <= until:
                text, _, ctm, line, font, name, size = runs[done]
                done += 1
                if self.text is not None and text:
                    key = (font, name)
                    if key not in fonts:
                        fonts[key] = _font(doc, font, name)
                    self.text(text, list(ctm), list(line), fonts[key], size)

        mats: list[list[float]] = got["mats"]
        open_steps: list[tuple[bytes, Any]] = []
        for i, step in enumerate(got["steps"]):
            ctm, line = step[-2:]
            if len(step) == 4:
                operator = step[0].encode("utf-8", "replace")
                operands = _free_operands(step[1], True)
                open_steps.append((operator, operands))
                if self.before is not None:
                    self.before(operator, operands, list(mats[ctm]), list(mats[line]))
                show(i)
            else:
                operator, operands = open_steps.pop()
                show(i)
                if self.after is not None:
                    self.after(operator, operands, list(mats[ctm]), list(mats[line]))
        show(1 << 64)
        return "".join(r[0] for r in runs)


def _font(doc: Document, num: int, name: str) -> DictionaryObject | None:
    if num:
        value = IndirectObject(num, 0, doc).get_object()
        return value if isinstance(value, DictionaryObject) else None
    return DictionaryObject({"/Type": NameObject("/Font"), "/BaseFont": NameObject("/" + name)}) if name else None
