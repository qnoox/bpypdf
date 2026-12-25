"""Page ranges in slice syntax, such as `:3`, `-1` or `1:10:2`."""

from __future__ import annotations

import re
from typing import Any

_RANGE = re.compile(r"\s*(-?\d+)?\s*(?:(:)\s*(-?\d+)?\s*(?::\s*(-?\d+)?\s*)?)?$")


class PageRange:
    """A Python slice of pages that can be written as text."""

    _slice: slice[Any, Any, Any]

    def __init__(self, arg: slice[Any, Any, Any] | PageRange | str) -> None:
        if isinstance(arg, PageRange):
            self._slice = arg._slice
        elif isinstance(arg, slice):
            self._slice = arg
        else:
            m = isinstance(arg, str) and arg.strip() and _RANGE.match(arg)
            if not m:
                raise ValueError(f"not a page range: {arg!r}")
            start, colon, stop, step = m.groups()
            if colon:
                self._slice = slice(*(None if v is None else int(v) for v in (start, stop, step)))
            else:
                i = int(start)
                # -1 is the last page alone; -1:0 would be nothing.
                self._slice = slice(i, i + 1 if i != -1 else None)

    @staticmethod
    def valid(arg: Any) -> bool:
        try:
            PageRange(arg)
        except (ValueError, TypeError):
            return False
        return True

    def to_slice(self) -> slice[Any, Any, Any]:
        return self._slice

    def indices(self, n: int) -> tuple[int, int, int]:
        return self._slice.indices(n)

    def __str__(self) -> str:
        s = self._slice
        text = f"{'' if s.start is None else s.start}:{'' if s.stop is None else s.stop}"
        return text if s.step is None else f"{text}:{s.step}"

    def __repr__(self) -> str:
        return f"PageRange({str(self)!r})"

    def __eq__(self, other: object) -> bool:
        return isinstance(other, PageRange) and self._slice == other._slice

    def __hash__(self) -> int:
        return hash(str(self))


def parse_pages(spec: str, count: int) -> list[int]:
    """Page indices for a list of ranges such as `0,3:5,-1`."""
    out: list[int] = []
    for part in spec.split(","):
        r = PageRange(part)
        found = list(range(*r.indices(count)))
        if not found:
            raise ValueError(f"page range {part.strip()!r} matches no page (the document has {count})")
        out += found
    return out


PageRangeSpec = str | PageRange | tuple[int, int] | tuple[int, int, int] | list[Any] | None
