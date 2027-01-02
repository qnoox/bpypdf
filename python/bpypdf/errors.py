"""Everything bpypdf raises. The names match pypdf's, so `except` clauses keep working."""


class PyPdfError(Exception):
    """Base of every error raised here."""


class PdfReadError(PyPdfError):
    """The file is damaged beyond repair, or uses something unsupported."""


class PdfStreamError(PdfReadError):
    """The input is not a PDF."""


class EmptyFileError(PdfReadError):
    """The input has no bytes."""


class FileNotDecryptedError(PdfReadError):
    """The document is encrypted and no correct password was given."""


class WrongPasswordError(FileNotDecryptedError):
    """The password does not open the document."""


class DependencyError(PyPdfError):
    """An optional package is missing, such as Pillow for `ImageFile.image`."""


class PageSizeNotDefinedError(PyPdfError):
    """A blank page needs a size and there is no page to take it from."""


class LimitReachedError(PdfReadError):
    """A safety limit stopped the operation, for example on a decompression bomb."""


class RedactionError(PyPdfError):
    """Something in the document cannot be redacted for certain. Nothing was changed."""


class ClosedError(PyPdfError):
    """The document was closed, or lost to an earlier `BloodTrapError`."""


class BloodTrapError(PyPdfError):
    """A runtime check in the engine failed. The document is closed; Python keeps running.

    This is a bug in bpypdf. No memory was corrupted: the check fired before that.
    """


class PdfReadWarning(UserWarning):
    """For `warnings` filters written for pypdf. bpypdf logs its warnings and lists them in `reader.warnings`."""


BpypdfError = PyPdfError
ParseError = PyPdfError
