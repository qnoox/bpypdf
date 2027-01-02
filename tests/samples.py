"""PDFs written by hand, so the tests do not depend on the writer they test."""

from __future__ import annotations

import zlib


def obj(data: bytes, **entries: str) -> bytes:
    """A stream object's body."""
    extra = "".join(f"/{k} {v}" for k, v in entries.items())
    return f"<</Length {len(data)}{extra}>>\nstream\n".encode() + data + b"\nendstream"


def pdf(objects: dict[int, bytes | str], trailer: str = "/Root 1 0 R") -> bytes:
    """A classic PDF 1.7 file with a cross-reference table."""
    out = bytearray(b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n")
    at: dict[int, int] = {}
    for num, body in objects.items():
        at[num] = len(out)
        out += b"%d 0 obj\n" % num + (body.encode("latin-1") if isinstance(body, str) else body) + b"\nendobj\n"
    start, size = len(out), max(objects) + 1
    out += b"xref\n0 %d\n0000000000 65535 f \n" % size
    for num in range(1, size):
        out += b"%010d 00000 n \n" % at[num] if num in at else b"0000000000 65535 f \n"
    return bytes(out + f"trailer\n<</Size {size}{trailer}>>\nstartxref\n{start}\n%%EOF\n".encode())


FONT = "<</Type/Font/Subtype/Type1/BaseFont/Helvetica/Encoding/WinAnsiEncoding>>"


def pages(
    *contents: str | bytes, catalog: str = "", page: str = "", more: dict[int, bytes | str] | None = None, trailer: str = ""
) -> bytes:
    """A document with one page per content stream. Free object numbers start at 50."""
    kids = " ".join(f"{10 + 2 * i} 0 R" for i in range(len(contents)))
    objects: dict[int, bytes | str] = {
        1: f"<</Type/Catalog/Pages 2 0 R{catalog}>>",
        2: f"<</Type/Pages/Count {len(contents)}/Kids[{kids}]/MediaBox[0 0 612 792]/Resources<</Font<</F1 3 0 R>>>>>>",
        3: FONT,
    }
    for i, c in enumerate(contents):
        objects[10 + 2 * i] = f"<</Type/Page/Parent 2 0 R/Contents {11 + 2 * i} 0 R{page}>>"
        objects[11 + 2 * i] = obj(c.encode("latin-1") if isinstance(c, str) else c)
    objects.update(more or {})
    return pdf(objects, "/Root 1 0 R" + trailer)


def line(text: str, x: float = 72, y: float = 700, size: float = 12) -> str:
    return f"BT /F1 {size} Tf {x} {y} Td ({text}) Tj ET\n"


def deflate(data: bytes) -> bytes:
    return obj(zlib.compress(data), Filter="/FlateDecode")


FORM = {
    "catalog": "/AcroForm 50 0 R",
    "page": "/Annots[51 0 R 52 0 R 54 0 R 55 0 R 56 0 R]",
    "more": {
        50: "<</Fields[51 0 R 52 0 R 53 0 R 56 0 R]/DR<</Font<</Helv 3 0 R>>>>/DA(/Helv 12 Tf 0 g)>>",
        51: "<</Type/Annot/Subtype/Widget/FT/Tx/T(name)/TU(Your name)/V(old)/Rect[72 600 272 620]>>",
        52: "<</Type/Annot/Subtype/Widget/FT/Btn/T(agree)/V/Off/AS/Off/Rect[72 560 84 572]/AP<</N<</Yes 57 0 R/Off 58 0 R>>>>>>",
        53: "<</T(address)/FT/Tx/Kids[54 0 R 55 0 R]>>",
        54: "<</Type/Annot/Subtype/Widget/Parent 53 0 R/T(city)/Rect[72 520 272 540]/MaxLen 20>>",
        55: "<</Type/Annot/Subtype/Widget/Parent 53 0 R/T(zip)/Rect[72 480 272 500]/Ff 16777216/MaxLen 5>>",
        56: "<</Type/Annot/Subtype/Widget/FT/Ch/T(colour)/Ff 131072/Opt[(red)[(g)(green)](blue)]/V(red)/Rect[72 440 272 460]>>",
        57: obj(b"0 0 12 12 re f", Type="/XObject", Subtype="/Form", BBox="[0 0 12 12]"),
        58: obj(b"", Type="/XObject", Subtype="/Form", BBox="[0 0 12 12]"),
    },
}


def form() -> bytes:
    return pages(line("A form"), **FORM)  # type: ignore[arg-type]


HOSTILE = {
    "catalog": "/OpenAction 50 0 R/AA<</WC 51 0 R>>/Names<</JavaScript<</Names[(boot) 52 0 R]>>/EmbeddedFiles<</Names[(x.exe) 53 0 R]>>>>"
    "/AcroForm<</Fields[]/XFA(xml)>>/Metadata 60 0 R",
    "page": "/Annots[55 0 R 56 0 R 57 0 R 58 0 R 59 0 R]/AA<</O<</S/JavaScript/JS(page\\(\\))>>>>",
    "more": {
        50: "<</S/JavaScript/JS(app.alert\\(1\\))>>",
        51: "<</S/JavaScript/JS 61 0 R>>",
        52: "<</S/JavaScript/JS(boot\\(\\))>>",
        53: "<</Type/Filespec/F(x.exe)/EF<</F 54 0 R>>>>",
        54: obj(b"MZ payload", Type="/EmbeddedFile"),
        55: "<</Type/Annot/Subtype/Link/Rect[0 0 9 9]/A<</S/Launch/F(cmd.exe)>>>>",
        56: "<</Type/Annot/Subtype/Link/Rect[0 0 9 9]/A<</S/URI/URI(https://example.com/a)>>>>",
        57: "<</Type/Annot/Subtype/Link/Rect[0 0 9 9]/A<</S/SubmitForm/F(https://example.com/s)>>>>",
        58: "<</Type/Annot/Subtype/RichMedia/Rect[0 0 9 9]>>",
        59: "<</Type/Annot/Subtype/Link/Rect[0 0 9 9]/A<</S/URI/URI(https://example.com/b)/Next<</S/JavaScript/JS(next\\(\\))>>>>>>",
        60: obj(b"<x:xmpmeta/>", Type="/Metadata", Subtype="/XML"),
        61: obj(b"closing()"),
    },
    "trailer": "/Info<</Title(Invoice)>>",
}


def hostile() -> bytes:
    return pages(line("Looks harmless"), **HOSTILE)  # type: ignore[arg-type]


def shown(text: str) -> str:
    """What a reader of the Markdown sees, with list markers as they were written."""
    from markdown_it import MarkdownIt

    out = []
    for t in MarkdownIt("commonmark").enable(["table", "strikethrough"]).parse(text):
        if t.type == "inline":
            for c in t.children:
                assert c.type not in ("html_inline", "image"), c
                out.append("\n" if c.type in ("softbreak", "hardbreak") else c.content if c.type in ("text", "code_inline") else "")
        elif t.type in ("fence", "code_block"):
            out.append(t.content)
        elif t.type == "list_item_open":
            out.append(f"{t.info}{t.markup} " if t.info else "- ")
        assert t.type not in ("html_block", "hr", "blockquote_open"), t
        if (t.nesting <= 0 and t.type not in ("inline",)) or t.type == "inline":
            out.append("\n")
    return "".join(out)
