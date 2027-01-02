"""The `bpypdf` command."""

from __future__ import annotations

import argparse
import getpass
import json
import os
import re
import stat
import sys
import tempfile
from pathlib import Path
from typing import Any

from . import PdfReader, PdfWriter, __version__, errors


def _password(args: argparse.Namespace, name: str = "password") -> str | None:
    """From the option, or a prompt when it was given as `-`, so it stays out of the shell history."""
    value: str | None = getattr(args, name)
    return getpass.getpass(f"{name.replace('_', ' ')}: ") if value == "-" else value


def _open(path: str, args: argparse.Namespace) -> PdfReader:
    data: Any = sys.stdin.buffer if path == "-" else path
    reader = PdfReader(data, password=_password(args))
    if reader.is_encrypted and args.password is None and not reader.decrypt(""):
        raise errors.FileNotDecryptedError(f"{path} needs a password: use --password")
    return reader


def _pages(reader: PdfReader, spec: str | None) -> list[int]:
    """Indices for pages as people write them: `1-3,7,last`, `5-` or `last-1` for all in reverse."""
    count = len(reader.pages)
    if spec is None:
        return list(range(count))
    out: list[int] = []
    for part in spec.split(","):
        m = re.fullmatch(r"\s*(\d+|last)\s*(?:(-)\s*(\d+|last)?\s*)?", part)
        if not m:
            raise ValueError(f"not a page range: {part.strip()!r}; write 3, 2-4, 5- or last")
        first = count if m[1] == "last" else int(m[1])
        end = first if not m[2] else count if m[3] in (None, "last") else int(m[3])
        if not (1 <= first <= count and 1 <= end <= count):
            raise ValueError(f"there is no page range {part.strip()!r}; the document has {count} pages")
        out += range(first - 1, end) if first <= end else range(first - 1, end - 2, -1)
    return out


def _save(writer: PdfWriter, target: str, compact: bool = True) -> None:
    data = writer.to_bytes(compact=compact)
    path = Path(target)
    if target == "-":
        sys.stdout.buffer.write(data)
    elif path.is_symlink() or (path.exists() and not path.is_file()):
        # Links, pipes and devices are written to, not replaced.
        path.write_bytes(data)
    else:
        _replace(path, data)


def _replace(path: Path, data: bytes) -> None:
    """Writes beside the file and moves it over: a failed write never leaves half a file."""
    if path.exists():
        mode = stat.S_IMODE(path.stat().st_mode)  # A private file stays private.
    else:
        mask = os.umask(0)
        os.umask(mask)
        mode = 0o666 & ~mask
    # The name cannot be guessed and nobody else can open the file, so it is safe in shared folders.
    fd, temporary = tempfile.mkstemp(prefix=".bpypdf-", dir=path.parent)
    try:
        with open(fd, "wb") as f:
            f.write(data)
        Path(temporary).chmod(mode)
        Path(temporary).replace(path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def _show(value: Any, lines: bool = False) -> str:
    """Text from a PDF without the codes that control a terminal, or fake a line of our own output."""
    return re.sub(r"[\x00-\x08\x0e-\x1f\x7f-\x9f]" if lines else r"[\x00-\x1f\x7f-\x9f\u2028\u2029]", "\ufffd", str(value))


def _json(value: Any, indent: int | None = None) -> None:
    text = json.dumps(value, indent=indent, ensure_ascii=False)
    # JSON escapes the control codes below 32 itself, but not these.
    print(re.sub(r"[\x7f-\x9f]", lambda m: f"\\u{ord(m[0]):04x}", text))


def info(args: argparse.Namespace) -> None:
    r = _open(args.file, args)
    box = r.pages[0].mediabox if len(r.pages) else None
    out: dict[str, Any] = {
        "pages": len(r.pages),
        "version": r.pdf_header.removeprefix("%PDF-"),
        "encryption": r.encryption_method,
        "page_size": [round(float(box.width), 2), round(float(box.height), 2)] if box else None,
        "metadata": {k.removeprefix("/"): str(v) for k, v in (r.metadata or {}).items()},
        "bookmarks": len(r._doc.json("outline")),
        "form_fields": len(r.get_fields() or {}),
        "attachments": [a.name for a in r.attachment_list],
        "warnings": r.warnings,
    }
    if args.json:
        _json(out, 2)
        return
    for key, value in out.items():
        if isinstance(value, dict):
            for k, v in value.items():
                print(f"{_show(k)}: {_show(v)}")
        elif value or key == "pages":
            text = " x ".join(map(str, value)) if key == "page_size" else ", ".join(value) if isinstance(value, list) else value
            print(f"{key.replace('_', ' ').capitalize()}: {_show(text)}")


def text(args: argparse.Namespace) -> None:
    r = _open(args.file, args)
    pages = r.extract_text("layout" if args.layout else "plain")
    print("\f".join(_show(pages[i], lines=True) for i in _pages(r, args.pages)))


def markdown(args: argparse.Namespace) -> None:
    r = _open(args.file, args)
    print(_show(r._markdown(_pages(r, args.pages), not args.no_headers), lines=True))


def search(args: argparse.Namespace) -> int:
    hits = _open(args.file, args).search(args.query, case_sensitive=args.case_sensitive)
    if args.json:
        _json([{"page": h.page_number + 1, "text": h.text, "rects": h.rects} for h in hits])
    else:
        for h in hits:
            x0, y0, *_ = h.rects[0] if h.rects else (0, 0)
            print(f"page {h.page_number + 1} at {x0:.0f},{y0:.0f}: {_show(h.text)}")
    return 0 if hits else 1


def merge(args: argparse.Namespace) -> None:
    w = PdfWriter()
    for item in args.inputs:
        # `file.pdf[1-3]` picks pages. Brackets do not clash with Windows drive letters.
        m = None if Path(item).exists() else re.match(r"(.+)\[([^\[\]]+)\]$", item)
        path, spec = (m[1], m[2]) if m else (item, None)
        r = _open(path, args)
        w.append(r, outline_item=Path(path).stem if args.bookmarks else None, pages=_pages(r, spec))
    if args.dedupe:
        w.compress_identical_objects()
    _save(w, args.output)


def split(args: argparse.Namespace) -> None:
    r = _open(args.file, args)
    folder = Path(args.output)
    folder.mkdir(parents=True, exist_ok=True)
    chosen = _pages(r, args.pages)
    width = len(str(len(r.pages)))
    for i in range(0, len(chosen), args.every):
        w = PdfWriter()
        w.append(r, pages=chosen[i : i + args.every])
        _save(w, str(folder / f"{Path(args.file).stem}-{chosen[i] + 1:0{width}}.pdf"))


def encrypt(args: argparse.Namespace) -> None:
    w = PdfWriter(clone_from=_open(args.file, args))
    user = _password(args, "user_password")
    w.encrypt(user or "", _password(args, "owner_password"), algorithm=args.algorithm)
    _save(w, args.output)


def decrypt(args: argparse.Namespace) -> None:
    _save(PdfWriter(clone_from=_open(args.file, args)), args.output)


def audit(args: argparse.Namespace) -> int:
    found = _open(args.file, args).audit()
    if args.json:
        _json([vars(f) for f in found], 2)
    for f in [] if args.json else found:
        where = f" (object {f.object_number})" if f.object_number else ""
        print(f"{f.severity:6} {f.kind}{where}{': ' if f.detail else ''}{_show(f.detail)}")
    return int(any(f.severity != "info" for f in found))


def sanitize(args: argparse.Namespace) -> None:
    w = PdfWriter(clone_from=_open(args.file, args))
    removed = w.sanitize(links=args.links, metadata=args.metadata)
    _save(w, args.output)
    for kind, count in removed.items():
        print(f"removed {kind}: {count}", file=sys.stderr)


def redact(args: argparse.Namespace) -> int:
    w = PdfWriter(clone_from=_open(args.file, args))
    count = w.redact(
        args.text,
        case_sensitive=args.case_sensitive,
        attachments=args.attachments,
        unreadable="keep" if args.keep_unreadable else "error",
    )
    _save(w, args.output)
    print(f"redacted {count} {'place' if count == 1 else 'places'}", file=sys.stderr)
    return 0 if count else 1


def images(args: argparse.Namespace) -> None:
    r = _open(args.file, args)
    folder = Path(args.output)
    folder.mkdir(parents=True, exist_ok=True)
    seen: set[int] = set()
    for i in _pages(r, args.pages):
        for n, image in enumerate(r.pages[i].images, 1):
            if image._num in seen:
                continue
            seen.update({image._num} - {0})
            # The name is ours: names from the PDF are not trusted as paths.
            path = folder / f"page{i + 1}-{n}.{image.extension}"
            path.write_bytes(image.data)
            print(path)


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="bpypdf", description="Read, change and check PDF files.")
    p.add_argument("--version", action="version", version=__version__)
    sub = p.add_subparsers(required=True, metavar="command")

    def command(run: Any, help: str, *, file: bool = True, output: str | None = None, pages: bool = False) -> argparse.ArgumentParser:
        c = sub.add_parser(run.__name__, help=help, description=help)
        c.set_defaults(run=run)
        if file:
            c.add_argument("file", help="a PDF, or - for standard input")
        if output:
            c.add_argument("-o", "--output", required=True, help=output)
        if pages:
            c.add_argument("-p", "--pages", help="such as 1-3,7,last or 5-")
        c.add_argument("--password", help="opens an encrypted file; - asks for it")
        return c

    command(info, "Show what a PDF is.").add_argument("--json", action="store_true")
    command(text, "Print the text.", pages=True).add_argument("--layout", action="store_true", help="keep columns in place")
    command(markdown, "Print the text as Markdown.", pages=True).add_argument(
        "--no-headers", action="store_true", help="leave out headers, footers and page numbers that repeat"
    )
    c = command(search, "Find text and where it is.")
    c.add_argument("query")
    c.add_argument("--case-sensitive", action="store_true")
    c.add_argument("--json", action="store_true")
    c = command(merge, "Join PDFs; file.pdf[1-3] picks pages.", file=False, output="the PDF to write")
    c.add_argument("inputs", nargs="+", metavar="file")
    c.add_argument("--bookmarks", action="store_true", help="add a bookmark for each file")
    c.add_argument("--dedupe", action="store_true", help="store identical images and fonts once")
    c = command(split, "Write each page to a file of its own.", output="the folder to write to", pages=True)
    c.add_argument("--every", type=_positive, default=1, metavar="N", help="pages in each file")
    c = command(encrypt, "Set a password.", output="the PDF to write")
    c.add_argument("--user-password", default="-", help="needed to open the file; asks for it by default")
    c.add_argument("--owner-password", help="needed to change it; random by default")
    c.add_argument("--algorithm", choices=("AES-256", "AES-128"), default="AES-256")
    command(decrypt, "Remove the password.", output="the PDF to write")
    command(audit, "List scripts, launch actions, attached files and more. Exits with 1 if there are any.").add_argument(
        "--json", action="store_true"
    )
    c = command(sanitize, "Remove scripts, actions, attached files and multimedia.", output="the PDF to write")
    c.add_argument("--links", action="store_true", help="remove web links too")
    c.add_argument("--metadata", action="store_true", help="remove metadata too")
    c = command(redact, "Take text out of a PDF for good. Exits with 1 if it was not found.", output="the PDF to write")
    c.add_argument("text", nargs="+", help="what to remove; quote a phrase")
    c.add_argument("--case-sensitive", action="store_true")
    c.add_argument("--attachments", choices=("error", "remove", "keep"), default="error", help="what to do with attached files")
    c.add_argument("--keep-unreadable", action="store_true", help="go on when some text cannot be read")
    command(images, "Save the images.", output="the folder to write to", pages=True)
    return p


def _positive(text: str) -> int:
    n = int(text)
    if n < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return n


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        return args.run(args) or 0
    except BrokenPipeError:
        # The reader went away, as in `bpypdf text x.pdf | head`.
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return 0
    except (errors.PyPdfError, OSError, ValueError, IndexError) as e:
        print(f"bpypdf: {_show(e)}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
