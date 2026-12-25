"""Times bpypdf against pypdf on the same files and checks that both do the same work.

    python tools/get_corpus.py
    python bench/bench.py [--markdown]

Each number is the fastest of several runs. Files are read into memory first, so disks do not count.
"""

from __future__ import annotations

import io
import logging
import sys
import time
import warnings
from collections.abc import Callable
from pathlib import Path

import pypdf

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "python"))

import bpypdf  # noqa: E402

CORPUS = ROOT / "tests" / "corpus"
logging.disable(logging.CRITICAL)
warnings.simplefilter("ignore")


def best(run: Callable[[], object], seconds: float = 1.0) -> tuple[float, object]:
    """The fastest run in `seconds`, at least three and at most fifty."""
    fastest, end, n, result = float("inf"), time.perf_counter() + seconds, 0, None
    while n < 3 or (n < 50 and time.perf_counter() < end):
        start = time.perf_counter()
        result = run()
        fastest = min(fastest, time.perf_counter() - start)
        n += 1
    return fastest, result


def written(writer: pypdf.PdfWriter) -> int:
    f = io.BytesIO()
    writer.write(f)
    return len(pypdf.PdfReader(f).pages)


def main() -> None:
    files = {p.name: p.read_bytes() for p in sorted(CORPUS.glob("*.pdf"))}
    if not files:
        raise SystemExit("run tools/get_corpus.py first")
    plain = [d for d in files.values() if not pypdf.PdfReader(io.BytesIO(d)).is_encrypted]
    manual, book = files["GeoBase_NHNC1_Data_Model_UML_EN.pdf"], files["pdflatex-outline.pdf"]

    def old_text(data: bytes) -> int:
        return sum(bool(p.extract_text().strip()) for p in pypdf.PdfReader(io.BytesIO(data)).pages)

    def new_text(data: bytes) -> int:
        with bpypdf.PdfReader(data) as r:
            return sum(bool(p.extract_text().strip()) for p in r.pages)

    def new_text_parallel(data: bytes) -> int:
        with bpypdf.PdfReader(data) as r:
            return sum(bool(t.strip()) for t in r.extract_text())

    def old_merge() -> int:
        w = pypdf.PdfWriter()
        for _ in range(10):
            w.append(io.BytesIO(book))
        return written(w)

    def new_merge() -> int:
        w = bpypdf.PdfWriter()
        for _ in range(10):
            w.append(book)
        return len(bpypdf.PdfReader(w.to_bytes()).pages)

    def old_stamp() -> int:
        w = pypdf.PdfWriter(clone_from=io.BytesIO(manual))
        stamp = pypdf.PdfReader(io.BytesIO(files["crazyones.pdf"])).pages[0]
        for p in w.pages:
            p.merge_page(stamp)
        return written(w)

    def new_stamp() -> int:
        w = bpypdf.PdfWriter(clone_from=manual)
        stamp = bpypdf.PdfReader(files["crazyones.pdf"]).pages[0]
        for p in w.pages:
            p.merge_page(stamp)
        return len(bpypdf.PdfReader(w.to_bytes()).pages)

    def old_encrypt() -> int:
        w = pypdf.PdfWriter(clone_from=io.BytesIO(manual))
        w.encrypt("user", "owner", algorithm="AES-256")
        f = io.BytesIO()
        w.write(f)
        return len(pypdf.PdfReader(f, password="user").pages)

    def new_encrypt() -> int:
        w = bpypdf.PdfWriter(clone_from=manual)
        w.encrypt("user", "owner")
        return len(bpypdf.PdfReader(w.to_bytes(), password="user").pages)

    cases: list[tuple[str, Callable[[], object], Callable[[], object]]] = [
        (
            f"Open {len(plain)} files and count pages",
            lambda: sum(len(pypdf.PdfReader(io.BytesIO(d)).pages) for d in plain),
            lambda: sum(len(bpypdf.PdfReader(d).pages) for d in plain),
        ),
        (f"Text of {len(plain)} files", lambda: sum(map(old_text, plain)), lambda: sum(map(new_text, plain))),
        ("Text of a 19-page manual", lambda: old_text(manual), lambda: new_text(manual)),
        ("The same with `reader.extract_text()`", lambda: old_text(manual), lambda: new_text_parallel(manual)),
        ("Merge 10 documents and save", old_merge, new_merge),
        ("Stamp every page of the manual and save", old_stamp, new_stamp),
        ("Encrypt with AES-256, save and open", old_encrypt, new_encrypt),
    ]
    if "--markdown" in sys.argv:
        print("| Task | pypdf | bpypdf | Faster by |\n|---|--:|--:|--:|")
    for name, old, new in cases:
        (a, x), (b, y) = best(old), best(new)
        if x != y:
            raise SystemExit(f"{name}: the results differ, {x} and {y}")
        cells = name, f"{a * 1000:,.1f} ms", f"{b * 1000:,.1f} ms", f"{a / b:.0f}x"
        print("| " + " | ".join(cells) + " |" if "--markdown" in sys.argv else f"{cells[0]:45}{cells[1]:>12}{cells[2]:>12}{cells[3]:>7}")


if __name__ == "__main__":
    main()
