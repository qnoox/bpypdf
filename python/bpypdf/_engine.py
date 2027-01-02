"""The only module that talks to the native library."""

from __future__ import annotations

import ctypes as C
import itertools
import json
import os
import sys
import threading
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from . import errors

ABI_VERSION = 2

_BUF = (C.c_char_p, C.c_size_t)
_F64 = (C.POINTER(C.c_double), C.c_size_t)
_U32 = (C.POINTER(C.c_uint32), C.c_size_t)
_U64 = (C.POINTER(C.c_uint64), C.c_size_t)
_h, _n, _q, _i, _d = C.c_uint64, C.c_uint32, C.c_uint64, C.c_int64, C.c_double

# Argument types after the handle. Every one of these returns an i64 status.
_CALLS: dict[str, tuple[Any, ...]] = {
    "info": (),
    "unlock": _BUF,
    "encrypt": (*_BUF, *_BUF, _q, _i, *_BUF),
    "save": (_n,),
    "dedupe": (),
    "get": (_n, *_BUF, _n),
    "set": (_n, *_BUF, *_BUF),
    "remove": (_n, *_BUF),
    "add": _BUF,
    "move": (_n, _n),
    "set_version": _BUF,
    "data": (_n, _n),
    "set_data": (_n, *_BUF),
    "import": (_h, _n),
    "pages": (),
    "set_pages": _U32,
    "box": (_n, *_BUF),
    "add_blank": (_q, _d, _d),
    "append": (_h, *_U64, _q, *_BUF, _n),
    "stamp": (_n, _h, _n, *_F64, _n),
    "transform": (_n, *_F64, _n),
    "content": (_n,),
    "set_content": (_n, *_BUF),
    "text": (_n, _n, *_F64),
    "visit": (_n, _n, *_F64),
    "operations": _BUF,
    "texts": (*_U32, _n),
    "markdown": (*_U32, _n),
    "words": (_n,),
    "tables": (_n, _n),
    "page_markdown": (_n,),
    "search": (*_BUF, _q, _q, _q, _n),
    "outline": (),
    "add_outline": (_n, *_BUF, *_BUF, *_BUF, *_F64, _n),
    "dests": (),
    "add_dest": (*_BUF, *_BUF),
    "labels": (),
    "attachments": (),
    "attach": (*_BUF, *_BUF, *_BUF, *_BUF),
    "fields": (),
    "fill": (*_BUF, *_BUF, _n),
    "flatten": (_n, _n),
    "images": (_n,),
    "image": (_n, _n, _q),
    "audit": (),
    "sanitize": (_n,),
    "strip": (_n, _n),
    "redact": (_n, *_F64, *_BUF, *_F64, _n),
}


class PictureError(errors.RedactionError):
    """The image object with this number must be converted before it can be redacted."""


_ERRORS: dict[int, type[errors.PyPdfError]] = {
    -2: errors.PdfStreamError,
    -3: errors.PdfReadError,
    -4: errors.LimitReachedError,
    -5: errors.FileNotDecryptedError,
    -6: errors.PdfReadError,
    -8: errors.RedactionError,
    -9: PictureError,
}

_SUFFIX = {"win32": "dll", "darwin": "dylib"}.get(sys.platform, "so")


def _load() -> C.CDLL:
    # Only the library inside the package is ever loaded: no environment variable and no search
    # path can put another one in its place.
    path = Path(__file__).with_name(f"libbpypdf.{_SUFFIX}")
    if not path.exists():
        raise ImportError(f"{path.name} is missing. Install a wheel, or run `python tools/build.py` in a source checkout.")
    lib = C.CDLL(os.fspath(path))
    lib.bpdf_abi_version.restype = _n
    if lib.bpdf_abi_version() != ABI_VERSION:
        raise ImportError(f"{path.name} does not fit this version of bpypdf")
    for name, args in _CALLS.items():
        fn = getattr(lib, f"bpdf_{name}")
        fn.argtypes, fn.restype = (_h, *args), _i
    for name, args, result in (
        ("bpdf_open", (*_BUF, *_BUF, _q), _h),
        ("bpdf_new", (_q,), _h),
        ("bpdf_clone", (_h, _q), _h),
        ("bpdf_status", (_h,), _i),
        ("bpdf_waiting", (_h,), _i),
        ("bpdf_take", (_h, C.c_void_p, C.c_size_t), _i),
        ("bpdf_close", (_h,), _n),
        ("blood_last_trap_msg", (), C.c_char_p),
    ):
        fn = getattr(lib, name)
        fn.argtypes, fn.restype = args, result
    return lib


_lib = _load()
_ids = itertools.count(1)
_bytes_from_size = C.pythonapi.PyBytes_FromStringAndSize
_bytes_from_size.argtypes, _bytes_from_size.restype = (C.c_char_p, C.c_ssize_t), C.py_object
_bytes_address = C.pythonapi.PyBytes_AsString
_bytes_address.argtypes, _bytes_address.restype = (C.py_object,), C.c_void_p


def _trap() -> errors.BloodTrapError:
    message = _lib.blood_last_trap_msg() or b"unknown trap"
    return errors.BloodTrapError(message.decode("utf-8", "replace"))


def _array(kind: Any, values: Sequence[Any]) -> tuple[Any, int]:
    return (kind * len(values))(*values), len(values)


class Document:
    """One open document in the engine. Calls from several threads wait for each other."""

    __slots__ = ("__weakref__", "_handle", "_lock")

    def __init__(self, handle: int) -> None:
        self._lock = threading.RLock()
        self._handle = handle
        if not handle:
            raise _trap()

    @classmethod
    def open(cls, data: bytes, password: bytes) -> Document:
        doc = cls(_lib.bpdf_open(data, len(data), password, len(password), next(_ids)))
        status = _lib.bpdf_status(doc._handle)
        if status:
            try:
                doc._fail(status)
            finally:
                doc.close()
        return doc

    @classmethod
    def blank(cls) -> Document:
        return cls(_lib.bpdf_new(next(_ids)))

    def clone(self) -> Document:
        with self._lock:
            handle = _lib.bpdf_clone(self._require(), next(_ids))
        doc = Document(handle)
        status = _lib.bpdf_status(handle)
        if status:
            doc._fail(status)
        return doc

    def _require(self) -> int:
        if not self._handle:
            raise errors.ClosedError("the document is closed")
        return self._handle

    def _take(self) -> bytes:
        size = _lib.bpdf_waiting(self._handle)
        if size <= 0:
            return b""
        # Filled in place, so a large result is copied once and not twice.
        out: bytes = _bytes_from_size(None, size)
        if _lib.bpdf_take(self._handle, _bytes_address(out), size) != size + 1:
            raise _trap()
        return out

    def _fail(self, code: int) -> None:
        if code == 0:
            self._handle = 0
            raise _trap()
        if code == -1:
            self._handle = 0
            raise errors.ClosedError("the document is closed")
        message = self._take().decode("utf-8", "replace")
        if code == -7:
            raise ValueError(message)
        raise _ERRORS.get(code, errors.PdfReadError)(message)

    def call(self, name: str, *args: Any) -> bytes:
        """Runs `bpdf_<name>`. Bytes and strings are passed with their length."""
        flat: list[Any] = []
        for arg in args:
            a = arg.encode("utf-8", "replace") if isinstance(arg, str) else arg
            if isinstance(a, bytes):
                flat += (a, len(a))
            elif isinstance(a, tuple):
                flat += a
            else:
                flat.append(a)
        with self._lock:
            code = getattr(_lib, f"bpdf_{name}")(self._require(), *flat)
            if code <= 0:
                self._fail(code)
            return self._take() if code > 1 else b""

    def call_with(self, name: str, other: Document, before: tuple[Any, ...], after: tuple[Any, ...]) -> bytes:
        """Runs a call on two documents, locking both in a fixed order."""
        first, second = sorted((self, other), key=id)
        with first._lock, second._lock:
            return self.call(name, *before, other._require(), *after)

    def json(self, name: str, *args: Any) -> Any:
        raw = self.call(name, *args)
        return json.loads(raw) if raw else None

    def close(self) -> None:
        with self._lock:
            handle, self._handle = self._handle, 0
            if handle:
                _lib.bpdf_close(handle)

    def __del__(self) -> None:
        # At interpreter exit the globals may be gone already.
        if getattr(self, "_handle", 0) and _lib is not None:
            self.close()


def floats(values: Sequence[float]) -> tuple[Any, int]:
    return _array(C.c_double, [float(v) for v in values])


def numbers(values: Sequence[int]) -> tuple[Any, int]:
    return _array(C.c_uint32, values)


def indices(values: Sequence[int]) -> tuple[Any, int]:
    return _array(C.c_uint64, values)
