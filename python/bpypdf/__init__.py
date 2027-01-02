"""Read, change and write PDF files. The API follows pypdf; the engine is written in Blood."""

from ._common import DocumentInformation, EmbeddedFile, Field, Finding
from ._page import ImageFile, PageObject, SearchResult, Table, TableCell, Transformation, Word
from ._reader import PdfReader
from ._version import __version__
from ._writer import PdfWriter
from .constants import PasswordType, UserAccessPermissions
from .pagerange import PageRange, parse_pages
from .papersizes import PaperSize

__all__ = [
    "DocumentInformation",
    "EmbeddedFile",
    "Field",
    "Finding",
    "ImageFile",
    "PageObject",
    "PageRange",
    "PaperSize",
    "PasswordType",
    "PdfReader",
    "PdfWriter",
    "SearchResult",
    "Table",
    "TableCell",
    "Transformation",
    "UserAccessPermissions",
    "Word",
    "__version__",
    "parse_pages",
]
