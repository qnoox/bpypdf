"""Things viewers do by themselves, for `PdfWriter.add_open_action` and `PageObject.add_action`."""

from __future__ import annotations

from enum import Enum

from .generic import DictionaryObject, NameObject

__all__ = ["Action", "JavaScript", "PageTrigger"]


class PageTrigger(str, Enum):
    """When the action of a page runs."""

    OPEN = "open"
    CLOSE = "close"


class Action(DictionaryObject):
    """An action of any kind: fill in `/S` and what belongs to it."""

    def __init__(self) -> None:
        super().__init__({"/Type": NameObject("/Action")})


class JavaScript(Action):
    """Runs a script. Many viewers ask first, or never do it."""

    def __init__(self, java_script: str) -> None:
        super().__init__()
        self["/S"] = NameObject("/JavaScript")
        self["/JS"] = java_script
