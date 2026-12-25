"""Reading documents."""

from __future__ import annotations

import logging

from . import errors
from ._common import PdfDocument, StrByteType, read_input
from ._engine import Document
from .constants import PasswordType

logger = logging.getLogger("bpypdf")


class PdfReader(PdfDocument):
    """Opens a PDF from a path, a binary file or bytes.

    `password` opens an encrypted file. `strict` refuses files that need repair. The input is read
    at once, so a file can be closed right after.
    """

    def __init__(self, stream: StrByteType, strict: bool = False, password: str | bytes | None = None) -> None:
        data = read_input(stream)
        if not data:
            raise errors.EmptyFileError("the file is empty")
        self.strict = strict
        # A wrong password leaves the document locked, as no password does.
        first = password.encode("utf-8") if isinstance(password, str) else password or b""
        self._doc = Document.open(data, first)
        self._info = self._doc.json("info")
        locked = self.is_encrypted and not self._info["access"]
        if locked and password is not None and not self.decrypt(password):
            self.close()
            raise errors.WrongPasswordError("the password does not open this file")
        self._after_open()

    def _after_open(self) -> None:
        self._info = self._doc.json("info")
        for w in self.warnings:
            if self.strict:
                self.close()
                raise errors.PdfReadError(w)
            logger.warning("%s", w)

    @property
    def warnings(self) -> list[str]:
        """What had to be repaired."""
        return list(self._info["warnings"])

    @property
    def is_encrypted(self) -> bool:
        return bool(self._info["encrypted"])

    @property
    def encryption_method(self) -> str | None:
        """Such as `AES-256`, or `None`."""
        return self._info["method"] or None

    def decrypt(self, password: str | bytes) -> PasswordType:
        """Tries a password. Falsy when it is wrong. A file with an empty user password needs none."""
        tries = [password] if isinstance(password, bytes) else [password.encode("utf-8")]
        if isinstance(password, str) and not password.isascii():
            # Files before PDF 2.0 use a single-byte encoding.
            tries.append(password.encode("latin-1", "replace"))
        for p in tries:
            got = PasswordType(int(self._doc.call("unlock", p)))
            if got:
                self._numbers = None
                self._after_open()
                return got
        return PasswordType.NOT_DECRYPTED

    @property
    def pdf_header(self) -> str:
        return f"%PDF-{self._info['version']}"

    def __repr__(self) -> str:
        return "<PdfReader>"
