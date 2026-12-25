"""Permission bits and password results."""

from __future__ import annotations

from enum import IntEnum, IntFlag


class PasswordType(IntEnum):
    """What a password opened."""

    NOT_DECRYPTED = 0
    USER_PASSWORD = 1
    OWNER_PASSWORD = 2


class UserAccessPermissions(IntFlag):
    """What readers may do without the owner password. Viewers are trusted to respect this."""

    PRINT = 1 << 2
    MODIFY = 1 << 3
    EXTRACT = 1 << 4
    ADD_OR_MODIFY = 1 << 5
    FILL_FORM_FIELDS = 1 << 8
    EXTRACT_TEXT_AND_GRAPHICS = 1 << 9
    ASSEMBLE_DOC = 1 << 10
    PRINT_TO_REPRESENTATION = 1 << 11

    @classmethod
    def all(cls) -> UserAccessPermissions:
        return ~cls(0)
