"""PDF objects as Python values.

`DictionaryObject`, `ArrayObject` and `StreamObject` come in two forms with the same interface. One
is *live*: it names a place in an open document, and every read and write goes straight to the
engine, so it is never out of date. The other is *free*: it holds its own values until it is
assigned into a document, and is live from then on.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping, MutableMapping, MutableSequence
from typing import TYPE_CHECKING, Any

from . import errors

if TYPE_CHECKING:
    from ._engine import Document

_PLAIN = frozenset(b for b in range(33, 127) if b not in b"#()<>[]{}/%")


def _escape(name: str) -> str:
    """The engine's spelling of a name: without the slash, unusual bytes as `#XX`."""
    if isinstance(name, NameObject) and name._raw is not None:
        return name._raw
    text = name.removeprefix("/")
    return "".join(chr(b) if b in _PLAIN else f"#{b:02X}" for b in text.encode("utf-8", "surrogatepass"))


def _unescape(raw: str) -> NameObject:
    if "#" not in raw:
        return NameObject("/" + raw)
    head, *rest = raw.split("#")
    data = head.encode()
    for part in rest:
        data += bytes([int(part[:2], 16)]) + part[2:].encode()
    try:
        return NameObject("/" + data.decode("utf-8"))
    except UnicodeDecodeError:
        # Old files use local encodings here. The spelling is kept, so the name still finds its value.
        name = NameObject("/" + data.decode("latin-1"))
        name._raw = raw
        return name


class PdfObject:
    """Base of every PDF object."""

    __slots__ = ()

    def get_object(self) -> Any:
        """The object itself; an `IndirectObject` gives what it refers to."""
        return self


class NullObject(PdfObject):
    __slots__ = ()

    def __repr__(self) -> str:
        return "NullObject"

    def __bool__(self) -> bool:
        return False

    def __eq__(self, other: object) -> bool:
        return other is None or isinstance(other, NullObject)

    def __hash__(self) -> int:
        return hash(None)


class BooleanObject(PdfObject):
    __slots__ = ("value",)

    def __init__(self, value: Any) -> None:
        self.value = bool(value)

    def __bool__(self) -> bool:
        return self.value

    def __eq__(self, other: object) -> bool:
        return isinstance(other, (bool, BooleanObject)) and bool(other) == self.value

    def __hash__(self) -> int:
        return hash(self.value)

    def __repr__(self) -> str:
        return repr(self.value)


class NumberObject(int, PdfObject):
    __slots__ = ()


class FloatObject(float, PdfObject):
    __slots__ = ()


class NameObject(str, PdfObject):
    """A PDF name, written with its slash: `NameObject("/Type")`."""

    __slots__ = ("_raw",)
    _raw: str | None

    def __new__(cls, value: str = "/") -> NameObject:
        self = super().__new__(cls, value)
        self._raw = None
        return self


class TextStringObject(str, PdfObject):
    """A PDF string read as text. `original_bytes` has what the file holds."""

    _raw: bytes | None = None

    @property
    def original_bytes(self) -> bytes:
        return self._raw if self._raw is not None else _text_bytes(self)


class ByteStringObject(bytes, PdfObject):
    __slots__ = ()

    @property
    def original_bytes(self) -> bytes:
        return bytes(self)


def _text_bytes(text: str) -> bytes:
    if all(" " <= c <= "~" or c in "\n\r\t" for c in text):
        return text.encode("ascii")
    return b"\xfe\xff" + text.encode("utf-16-be", "surrogatepass")


class IndirectObject(PdfObject):
    """A reference to an object by number."""

    __slots__ = ("_doc", "generation", "idnum")

    def __init__(self, idnum: int, generation: int, pdf: Any) -> None:
        self.idnum = idnum
        self.generation = generation
        self._doc: Document | None = getattr(pdf, "_doc", pdf)

    def get_object(self) -> Any:
        if self._doc is None:
            return NullObject()
        return _load(self._doc, self.idnum, "")

    @property
    def indirect_reference(self) -> IndirectObject:
        return self

    def __repr__(self) -> str:
        return f"IndirectObject({self.idnum}, {self.generation})"

    def __eq__(self, other: object) -> bool:
        return isinstance(other, IndirectObject) and self.idnum == other.idnum and self._doc is other._doc

    def __hash__(self) -> int:
        return hash((self.idnum, id(self._doc)))

    def __getitem__(self, key: Any) -> Any:
        return self.get_object()[key]


# ---- Values to and from the engine ---------------------------------------------------------------


def _wrap(doc: Document | None, v: Any) -> Any:
    """Turns the engine's JSON into an object."""
    if v is None:
        return NullObject()
    if isinstance(v, bool):
        return BooleanObject(v)
    if isinstance(v, int):
        return NumberObject(v)
    if isinstance(v, float):
        return FloatObject(v)
    if "n" in v:
        return _unescape(v["n"])
    if "s" in v:
        s = TextStringObject(v["t"])
        s._raw = bytes.fromhex(v["s"])
        return s
    if "r" in v:
        return IndirectObject(v["r"][0], v["r"][1], doc)
    num, path = v["at"]
    assert doc is not None
    if "a" in v:
        return ArrayObject._live(doc, num, path)
    if "x" in v:
        return StreamObject._live(doc, num, path)
    if path == "" and any(k == "Type" and t == {"n": "Page"} for k, t in v["d"]):
        from ._page import PageObject

        return PageObject._live(doc, num, "")
    return DictionaryObject._live(doc, num, path)


def _load(doc: Document, num: int, path: str, follow: bool = True) -> Any:
    raw = doc.json("get", num, path, int(follow))
    # Missing gives no JSON at all, which `json` turns into None just as it does null.
    return _wrap(doc, raw)


def to_pdf(value: Any, doc: Document | None) -> str:
    """PDF syntax for a value about to be stored in `doc`. Objects of other documents are copied over."""
    if value is None or isinstance(value, NullObject):
        return "null"
    if isinstance(value, (bool, BooleanObject)):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(int(value))
    if isinstance(value, float):
        if value != value or value in (float("inf"), float("-inf")):
            raise ValueError("PDF has no such number")
        return f"{value:.6f}".rstrip("0").rstrip(".") or "0"
    if isinstance(value, NameObject):
        return "/" + _escape(value)
    if isinstance(value, TextStringObject):
        return f"<{value.original_bytes.hex()}>"
    if isinstance(value, str):
        return f"<{_text_bytes(value).hex()}>"
    if isinstance(value, (bytes, bytearray)):
        return f"<{bytes(value).hex()}>"
    if doc is None:
        if isinstance(value, (IndirectObject, StreamObject)):
            raise TypeError("content cannot hold a reference or a stream")
    elif isinstance(value, IndirectObject):
        return _reference(value._doc, value.idnum, doc)
    elif isinstance(value, _Container):
        if value._doc is not None and value._path == "" and value._num > 0:
            return _reference(value._doc, value._num, doc)
        if isinstance(value, StreamObject):
            num = int(doc.call("add", _dict_syntax(value, doc)))
            doc.call("set_data", num, value._bytes)
            value._attach(doc, num, "")
            return f"{num} 0 R"
    if isinstance(value, Mapping):
        return _dict_syntax(value, doc)
    if isinstance(value, Iterable):
        items = value._raw_values() if isinstance(value, ArrayObject) else value
        return "[" + " ".join(to_pdf(v, doc) for v in items) + "]"
    raise TypeError(f"{type(value).__name__} cannot be stored in a PDF")


def _dict_syntax(value: Mapping[Any, Any], doc: Document | None) -> str:
    items = value._raw_items() if isinstance(value, DictionaryObject) else value.items()
    return "<<" + " ".join(f"/{_escape(k)} {to_pdf(v, doc)}" for k, v in items) + ">>"


def _reference(home: Document | None, num: int, doc: Document) -> str:
    if home is None:
        return "null"
    if home is not doc:
        num = int(doc.call_with("import", home, (), (num,)))
    return f"{num} 0 R"


class _Container(PdfObject):
    """What live and free containers share."""

    _doc: Document | None = None
    _num: int = 0
    _path: str = ""

    @classmethod
    def _live(cls, doc: Document, num: int, path: str) -> Any:
        self = cls.__new__(cls)
        self._attach(doc, num, path)
        return self

    def _attach(self, doc: Document, num: int, path: str) -> None:
        self._doc, self._num, self._path = doc, num, path

    def _at(self, key: str) -> str:
        return f"{self._path}/{key}" if self._path else key

    def _store(self, key: str, value: Any) -> None:
        assert self._doc is not None
        path = self._at(key)
        self._doc.call("set", self._num, path, to_pdf(value, self._doc))
        # A free container keeps meaning the same thing after it was assigned.
        if isinstance(value, _Container) and value._doc is None:
            value._attach(self._doc, self._num, path)

    @property
    def indirect_reference(self) -> IndirectObject | None:
        """The reference to this object, when it is one of its own."""
        if self._doc is None or self._path or not self._num:
            return None
        return IndirectObject(self._num, 0, self._doc)

    def __eq__(self, other: object) -> bool:
        if self is other:
            return True
        if isinstance(other, _Container) and self._doc and (self._doc, self._num, self._path) == (other._doc, other._num, other._path):
            return True
        if isinstance(self, DictionaryObject) and isinstance(other, Mapping):
            return dict(self) == dict(other)
        if isinstance(self, ArrayObject) and isinstance(other, (list, tuple, ArrayObject)):
            return list(self) == list(other)
        return NotImplemented

    __hash__ = None  # type: ignore[assignment]


class DictionaryObject(_Container, MutableMapping):  # type: ignore[type-arg]
    """A PDF dictionary. Keys are names with their slash. Reading an item follows references."""

    def __init__(self, value: Any = None) -> None:
        self._data: dict[str, Any] = {}
        if value is not None:
            self.update(value)

    def _listing(self) -> list[Any]:
        assert self._doc is not None
        got = self._doc.json("get", self._num, self._path, 1)
        if not isinstance(got, dict) or not ("d" in got or "x" in got):
            raise errors.PdfReadError("this dictionary is no longer in the document")
        return got["d"] if "d" in got else got["x"]  # type: ignore[no-any-return]

    def raw_get(self, key: str) -> Any:
        """The value without following a reference."""
        if self._doc is None:
            return self._data[key]
        raw = self._doc.call("get", self._num, self._at(_escape(key)), 0)
        if not raw:
            raise KeyError(key)
        return _load(self._doc, self._num, self._at(_escape(key)), follow=False)

    def __getitem__(self, key: str) -> Any:
        if self._doc is None:
            v = self._data[key]
            return v.get_object() if isinstance(v, PdfObject) else v
        import json

        raw = self._doc.call("get", self._num, self._at(_escape(key)), 1)
        if not raw:
            raise KeyError(key)
        return _wrap(self._doc, json.loads(raw))

    def __setitem__(self, key: str, value: Any) -> None:
        if not isinstance(key, str) or not key.startswith("/"):
            raise ValueError(f"a PDF key starts with a slash: {key!r}")
        if self._doc is None:
            self._data[key] = value
        else:
            self._store(_escape(key), value)

    def __delitem__(self, key: str) -> None:
        if self._doc is None:
            del self._data[key]
            return
        if key not in self:
            raise KeyError(key)
        self._doc.call("remove", self._num, self._at(_escape(key)))

    def __contains__(self, key: object) -> bool:
        if not isinstance(key, str):
            return False
        if self._doc is None:
            return key in self._data
        return bool(self._doc.call("get", self._num, self._at(_escape(key)), 0))

    def __iter__(self) -> Iterator[str]:
        if self._doc is None:
            return iter(list(self._data))
        return iter([_unescape(k) for k, _ in self._listing()])

    def __len__(self) -> int:
        return len(self._data) if self._doc is None else len(self._listing())

    def _raw_items(self) -> list[tuple[str, Any]]:
        return [(k, self.raw_get(k)) for k in self]

    def __repr__(self) -> str:
        parts = (f"{k!r}: {_brief(v)}" for k, v in self._raw_items())
        return "{" + ", ".join(parts) + "}"


def _brief(v: Any) -> str:
    return repr(v)


class ArrayObject(_Container, MutableSequence):  # type: ignore[type-arg]
    """A PDF array. Reading an item follows references."""

    def __init__(self, value: Iterable[Any] = ()) -> None:
        self._data: list[Any] = list(value)

    def _raw_values(self) -> list[Any]:
        if self._doc is None:
            return list(self._data)
        return [self.raw_get(i) for i in range(len(self))]

    def raw_get(self, index: int) -> Any:
        if self._doc is None:
            return self._data[index]
        return _load(self._doc, self._num, self._at(str(self._index(index))), follow=False)

    def _index(self, i: int) -> int:
        n = len(self)
        at = i + n if i < 0 else i
        if not 0 <= at < n:
            raise IndexError(i)
        return at

    def __len__(self) -> int:
        if self._doc is None:
            return len(self._data)
        got = self._doc.json("get", self._num, self._path, 1)
        if not isinstance(got, dict) or "a" not in got:
            raise errors.PdfReadError("this array is no longer in the document")
        return len(got["a"])

    def __getitem__(self, index: Any) -> Any:
        if isinstance(index, slice):
            return [self[i] for i in range(*index.indices(len(self)))]
        if self._doc is None:
            v = self._data[index]
            return v.get_object() if isinstance(v, PdfObject) else v
        return _load(self._doc, self._num, self._at(str(self._index(index))))

    def __iter__(self) -> Iterator[Any]:
        # One look at the length, not one per item.
        for i in range(len(self)):
            yield self[i] if self._doc is None else _load(self._doc, self._num, self._at(str(i)))

    def __setitem__(self, index: Any, value: Any) -> None:
        if isinstance(index, slice):
            values = self._raw_values()
            values[index] = value
            self._replace(values)
        elif self._doc is None:
            self._data[index] = value
        else:
            self._store(str(self._index(index)), value)

    def __delitem__(self, index: Any) -> None:
        if isinstance(index, slice):
            values = self._raw_values()
            del values[index]
            self._replace(values)
        elif self._doc is None:
            del self._data[index]
        else:
            self._doc.call("remove", self._num, self._at(str(self._index(index))))

    def insert(self, index: int, value: Any) -> None:
        if self._doc is None:
            self._data.insert(index, value)
            return
        n = len(self)
        if index >= n:
            self._store(str(n), value)
            return
        values = self._raw_values()
        values.insert(index, value)
        self._replace(values)

    def _replace(self, values: list[Any]) -> None:
        if self._doc is None:
            self._data = values
        else:
            self._doc.call("set", self._num, self._path, to_pdf(values, self._doc))

    def __repr__(self) -> str:
        return "[" + ", ".join(_brief(v) for v in self._raw_values()) + "]"


class StreamObject(DictionaryObject):
    """A dictionary with data."""

    def __init__(self, value: Any = None, data: bytes = b"") -> None:
        super().__init__(value)
        self._bytes = data

    def get_data(self) -> bytes:
        """The data with its filters undone. An image stays in its own format, such as JPEG."""
        if self._doc is None:
            return self._bytes
        return self._doc.call("data", self._num, 1)

    def get_raw_data(self) -> bytes:
        """The data as stored in the file, decrypted."""
        return self._bytes if self._doc is None else self._doc.call("data", self._num, 0)

    def set_data(self, data: bytes) -> None:
        if self._doc is None:
            self._bytes = data
        else:
            self._doc.call("set_data", self._num, data)


DecodedStreamObject = EncodedStreamObject = StreamObject


class ContentStream(StreamObject):
    """Drawing commands. `operations` lists them as `(operands, operator)` and can be changed.

    `stream` is a stream, or an array of streams to join. Changes reach a document when the content
    is assigned to a page. With `forced_encoding="bytes"` strings stay as they are in the file: what
    they say depends on the font.
    """

    def __init__(self, stream: Any = None, pdf: Any = None, forced_encoding: Any = None) -> None:
        source = stream.get_object() if isinstance(stream, PdfObject) else stream
        parts = [v.get_object() for v in source] if isinstance(source, (list, ArrayObject)) else [source]
        self._operations: list[tuple[Any, bytes]] | None = None
        self._as_bytes = forced_encoding == "bytes"
        super().__init__(
            data=b"\n".join(p if isinstance(p, bytes) else p.get_data() for p in parts if isinstance(p, (bytes, StreamObject)))
        )

    @property
    def _bytes(self) -> bytes:
        if self._operations is not None:
            self._data_bytes = _operations_syntax(self._operations)
        return self._data_bytes

    @_bytes.setter
    def _bytes(self, data: bytes) -> None:
        self._operations, self._data_bytes = None, data

    def _attach(self, doc: Document, num: int, path: str) -> None:
        super()._attach(doc, num, path)
        self._operations = None

    @property
    def operations(self) -> list[tuple[Any, bytes]]:
        if self._operations is None:
            self._operations = _read_operations(self.get_data(), self._as_bytes)
        return self._operations

    @operations.setter
    def operations(self, value: Iterable[tuple[Any, bytes]]) -> None:
        self._operations = list(value)
        if self._doc is not None:
            super().set_data(_operations_syntax(self._operations))

    def set_data(self, data: bytes) -> None:
        super().set_data(data)
        self._operations = None

    def isolate_graphics_state(self) -> None:
        """Puts the content between `q` and `Q`, so what it sets does not reach what follows."""
        self.set_data(b"q\n" + self.get_data() + b"\nQ\n")


def _free(v: Any, as_bytes: bool) -> Any:
    """A value from content: the engine's JSON with everything inside it."""
    if isinstance(v, dict):
        if "a" in v:
            return ArrayObject([_free(x, as_bytes) for x in v["a"]])
        if "d" in v:
            return DictionaryObject({_unescape(k): _free(x, as_bytes) for k, x in v["d"]})
        if as_bytes and "s" in v:
            return ByteStringObject(bytes.fromhex(v["s"]))
    return _wrap(None, v)


def _read_operations(data: bytes, as_bytes: bool) -> list[tuple[Any, bytes]]:
    from ._engine import Document

    doc = Document.blank()
    try:
        raw = doc.json("operations", data)
    finally:
        doc.close()
    out: list[tuple[Any, bytes]] = []
    for name, args in raw:
        out.append((_free_operands(args, as_bytes), name.encode("utf-8", "replace")))
    return out


def _free_operands(raw: Any, as_bytes: bool) -> Any:
    if isinstance(raw, dict):
        return {"settings": _free(raw["settings"], as_bytes), "data": bytes.fromhex(raw["data"])}
    return [_free(v, as_bytes) for v in raw]


def _operations_syntax(operations: Iterable[tuple[Any, bytes]]) -> bytes:
    lines = []
    for operands, operator in operations:
        if operator == b"INLINE IMAGE":
            settings = " ".join(f"/{_escape(k)} {to_pdf(v, None)}" for k, v in operands["settings"].items())
            lines.append(b"BI " + settings.encode("ascii") + b"\nID " + operands["data"] + b"\nEI")
        else:
            name = operator.encode("ascii") if isinstance(operator, str) else operator
            lines.append(" ".join([to_pdf(v, None) for v in operands]).encode("ascii") + b" " + name if operands else name)
    return b"\n".join(lines)


class TreeObject(DictionaryObject):
    """A node of a tree whose children are linked by `/First`, `/Next`, `/Prev` and `/Last`, as bookmarks are."""

    def _node(self, key: str) -> TreeObject | None:
        ref = self.raw_get(key) if key in self else None
        if not isinstance(ref, IndirectObject) or ref._doc is None or not isinstance(ref.get_object(), DictionaryObject):
            return None
        return TreeObject._live(ref._doc, ref.idnum, "")  # type: ignore[no-any-return]

    def has_children(self) -> bool:
        return "/First" in self

    def children(self) -> Iterator[TreeObject]:
        child, seen = self._node("/First"), set()
        while child is not None and child._num not in seen:
            seen.add(child._num)
            yield child
            child = child._node("/Next")

    def add_child(self, child: Any, pdf: Any = None) -> IndirectObject:
        """Adds an object of this document as the last child."""
        return self.insert_child(child, None, pdf)

    def insert_child(self, child: Any, before: Any, pdf: Any = None, inc_parent_counter: Any = None) -> IndirectObject:
        """Adds an object of this document in front of another child, or at the end."""
        ref = child.indirect_reference
        if self._doc is None or ref is None or ref._doc is not self._doc:
            raise ValueError("the child is not an object of this document")
        kids = [k._num for k in self.children()]
        if ref.idnum in kids or ref.idnum == self._num:
            raise ValueError("the child is in the tree already")
        at = before.indirect_reference.idnum if before is not None else None
        kids.insert(kids.index(at) if at in kids else len(kids), ref.idnum)
        self._link(kids)
        return ref  # type: ignore[no-any-return]

    def remove_child(self, child: Any) -> None:
        ref = child.indirect_reference
        kids = [k._num for k in self.children()]
        if ref is None or ref.idnum not in kids:
            raise ValueError("this is not a child of the node")
        kids.remove(ref.idnum)
        for key in ("/Parent", "/Prev", "/Next"):
            ref.get_object().pop(key, None)
        self._link(kids)

    def remove_from_tree(self) -> None:
        parent = self._node("/Parent")
        if parent is None:
            raise ValueError("the node has no parent")
        parent.remove_child(self)

    def empty_tree(self) -> None:
        """Removes all children."""
        for child in list(self.children()):
            self.remove_child(child)

    def _link(self, kids: list[int]) -> None:
        refs = [IndirectObject(n, 0, self._doc) for n in kids]
        for i, ref in enumerate(refs):
            node = ref.get_object()
            node["/Parent"] = self.indirect_reference
            for key, other in (("/Prev", i - 1), ("/Next", i + 1)):
                if 0 <= other < len(refs):
                    node[key] = refs[other]
                else:
                    node.pop(key, None)
        for key, end in (("/First", 0), ("/Last", -1)):
            if refs:
                self[key] = refs[end]
            else:
                self.pop(key, None)
        # `/Count` is how many items show below a node, and negative while the node is closed.
        at: TreeObject | None = self
        seen = set()
        while at is not None and at._num not in seen:
            seen.add(at._num)
            total = sum(1 + max(int(k.get("/Count", 0)), 0) for k in at.children())
            if total:
                at["/Count"] = -total if int(at.get("/Count", 0)) < 0 else total
            else:
                at.pop("/Count", None)
            at = at._node("/Parent")


def create_string_object(string: str | bytes, forced_encoding: Any = None) -> TextStringObject | ByteStringObject:
    """A text for a PDF. Bytes are read as PDF text, or by an encoding, a list or a dictionary of characters."""
    if isinstance(string, str):
        return TextStringObject(string)
    if not isinstance(string, bytes):
        raise TypeError("a string is text or bytes")
    if forced_encoding == "bytes":
        return ByteStringObject(string)
    if isinstance(forced_encoding, str):
        out = TextStringObject(string.decode(forced_encoding))
    elif isinstance(forced_encoding, (list, dict)):
        table = forced_encoding if isinstance(forced_encoding, dict) else dict(enumerate(forced_encoding))
        out = TextStringObject("".join(table.get(b, chr(b)) for b in string))
    else:
        from ._engine import Document

        doc = Document.blank()
        try:
            out = _load(doc, int(doc.call("add", f"<{string.hex()}>")), "")
        finally:
            doc.close()
    out._raw = string
    return out


# ---- Rectangles, fits, destinations --------------------------------------------------------------


class RectangleObject(ArrayObject):
    """`[left, bottom, right, top]` in points. A page's box writes changes back to the page."""

    def __init__(self, value: Iterable[float] = (0.0, 0.0, 0.0, 0.0)) -> None:
        super().__init__([_num(v) for v in value])
        if len(self._data) != 4:
            raise ValueError("a rectangle has four numbers")
        self._owner: tuple[DictionaryObject, str] | None = None

    def _corner(self, i: int, v: float) -> None:
        self._data[i] = _num(v)
        if self._owner:
            page, key = self._owner
            page[key] = ArrayObject(self._data)

    def __setitem__(self, index: Any, value: Any) -> None:
        self._corner(range(4)[index], value)

    left = property(lambda s: s._data[0], lambda s, v: s._corner(0, v))
    bottom = property(lambda s: s._data[1], lambda s, v: s._corner(1, v))
    right = property(lambda s: s._data[2], lambda s, v: s._corner(2, v))
    top = property(lambda s: s._data[3], lambda s, v: s._corner(3, v))

    @property
    def width(self) -> float:
        return self.right - self.left  # type: ignore[no-any-return]

    @property
    def height(self) -> float:
        return self.top - self.bottom  # type: ignore[no-any-return]

    def _pair(x: int, y: int) -> Any:  # type: ignore[misc]
        def get(self: RectangleObject) -> tuple[float, float]:
            return self._data[x], self._data[y]

        def put(self: RectangleObject, value: Iterable[float]) -> None:
            a, b = value
            self._data[x] = _num(a)
            self._corner(y, b)

        return property(get, put)

    lower_left = _pair(0, 1)
    lower_right = _pair(2, 1)
    upper_left = _pair(0, 3)
    upper_right = _pair(2, 3)
    del _pair

    def scale(self, sx: float, sy: float) -> RectangleObject:
        return RectangleObject((self.left * sx, self.bottom * sy, self.right * sx, self.top * sy))

    def __repr__(self) -> str:
        return f"RectangleObject({[float(v) for v in self._data]})"


def _num(v: Any) -> Any:
    if isinstance(v, int):
        return NumberObject(v)
    f = float(v)
    return NumberObject(int(f)) if f.is_integer() and abs(f) < 1e15 else FloatObject(f)


class Fit:
    """How a viewer shows the target of a link: `Fit.xyz(top=700)`, `Fit.fit_horizontally()`, ..."""

    def __init__(self, fit_type: str, fit_args: Iterable[Any] = ()) -> None:
        self.fit_type = NameObject(fit_type if fit_type.startswith("/") else "/" + fit_type)
        self.fit_args = [None if a is None else _num(a) for a in fit_args]

    @classmethod
    def xyz(cls, left: float | None = None, top: float | None = None, zoom: float | None = None) -> Fit:
        return cls("/XYZ", (left, top, zoom))

    @classmethod
    def fit(cls) -> Fit:
        return cls("/Fit")

    @classmethod
    def fit_horizontally(cls, top: float | None = None) -> Fit:
        return cls("/FitH", (top,))

    @classmethod
    def fit_vertically(cls, left: float | None = None) -> Fit:
        return cls("/FitV", (left,))

    @classmethod
    def fit_rectangle(cls, left: float = 0, bottom: float = 0, right: float = 0, top: float = 0) -> Fit:
        return cls("/FitR", (left, bottom, right, top))

    @classmethod
    def fit_box(cls) -> Fit:
        return cls("/FitB")

    @classmethod
    def fit_box_horizontally(cls, top: float | None = None) -> Fit:
        return cls("/FitBH", (top,))

    @classmethod
    def fit_box_vertically(cls, left: float | None = None) -> Fit:
        return cls("/FitBV", (left,))

    def _tail(self) -> list[Any]:
        return [self.fit_type, *self.fit_args]

    def _array(self, page: IndirectObject) -> ArrayObject:
        return ArrayObject([page, *self._tail()])

    def __repr__(self) -> str:
        return f"Fit({self.fit_type!r}, {self.fit_args})"


_FIT_NAMES: dict[str, tuple[str, ...]] = {
    "/XYZ": ("left", "top", "zoom"),
    "/FitH": ("top",),
    "/FitV": ("left",),
    "/FitR": ("left", "bottom", "right", "top"),
    "/FitBH": ("top",),
    "/FitBV": ("left",),
}


class Destination(dict[str, Any], PdfObject):
    """A bookmark or named destination.

    `page` is a reference to the page, `page_number` its index from zero; both are `None` when the
    target is missing.
    """

    def __init__(self, title: str, page: IndirectObject | None, page_number: int | None, typ: str, args: Iterable[Any]) -> None:
        super().__init__({"/Title": title, "/Page": page, "/Type": typ})
        self.page_number = page_number
        self.left = self.top = self.right = self.bottom = self.zoom = None
        for key, value in zip(_FIT_NAMES.get(typ, ()), args):
            setattr(self, key, value)
            self["/" + key.capitalize()] = value
        self.uri: str | None = None
        self.color: tuple[float, ...] = (0.0, 0.0, 0.0)
        self.bold = self.italic = False
        self.is_open = True
        self.indirect_reference: IndirectObject | None = None

    title = property(lambda s: s["/Title"])
    page = property(lambda s: s["/Page"])
    typ = property(lambda s: s["/Type"])

    def __repr__(self) -> str:
        return f"<Destination {self.title!r} page={self.page_number}>"


OutlineItem = Destination
