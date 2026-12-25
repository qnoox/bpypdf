"""Times bpypdf against pypdf on the same files and checks that both do the same work.

    python tools/get_corpus.py
    python bench/bench.py [--write]

Each number is the fastest of several runs. Files are read into memory first, so disks do not count.
`--write` puts the results in the README and draws the chart in docs/.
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


def best(run: Callable[[], object], seconds: float = 0.4) -> tuple[float, object]:
    """The fastest run in `seconds`, and what it returned."""
    fastest, end, result = float("inf"), time.perf_counter() + seconds, None
    while True:
        start = time.perf_counter()
        result = run()
        now = time.perf_counter()
        fastest = min(fastest, now - start)
        if now >= end:
            return fastest, result


def table(rows: list[tuple[str, float, float]]) -> str:
    lines = [f"| {name} | {a * 1000:,.1f} ms | {b * 1000:,.1f} ms | **{a / b:.0f}x** |" for name, a, b in rows]
    return "\n".join(["| Task | pypdf | bpypdf | Faster by |", "|---|--:|--:|--:|", *lines])


def chart(rows: list[tuple[str, float, float]], ink: str, soft: str, bar: str) -> str:
    """Horizontal bars of how many times faster each task is."""
    rows = sorted(rows, key=lambda r: r[2] / r[1])
    left, right, step, top = 300, 740, 34, 56
    scale = (right - left) / max(a / b for _, a, b in rows)
    bottom = top + step * len(rows)
    one = left + scale
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 800 {bottom + 34}" role="img" '
        f'font-family="system-ui, -apple-system, Segoe UI, sans-serif" font-size="14" fill="{ink}">',
        "<title>How many times faster bpypdf is than pypdf</title>",
        '<text x="20" y="26" font-size="17" font-weight="600">How many times faster than pypdf</text>',
    ]
    for i, (name, a, b) in enumerate(rows):
        y, end = top + step * i, left + scale * a / b
        out.append(f'<text x="{left - 12}" y="{y + 15}" text-anchor="end">{name.replace("`", "")}</text>')
        out.append(f'<path d="M{left} {y}H{end - 4:.1f}a4 4 0 0 1 4 4v12a4 4 0 0 1 -4 4H{left}z" fill="{bar}"/>')
        out.append(f'<text x="{end + 8:.1f}" y="{y + 15}" font-weight="600">{a / b:.0f}x</text>')
    out.append(f'<path d="M{one:.1f} {top - 6}V{bottom - 6}" stroke="{soft}" stroke-width="1.5" stroke-dasharray="6 4"/>')
    out.append(f'<text x="{one:.1f}" y="{bottom + 12}" text-anchor="middle" fill="{soft}">pypdf, 1x</text>')
    return "\n".join([*out, "</svg>\n"])


def publish(rows: list[tuple[str, float, float]]) -> None:
    (ROOT / "docs" / "speed-light.svg").write_text(chart(rows, "#191919", "#666666", "#b80d20"))
    (ROOT / "docs" / "speed-dark.svg").write_text(chart(rows, "#efefef", "#9c9c9c", "#e5384a"))
    readme = ROOT / "README.md"
    before, rest = readme.read_text().split("<!-- bench -->\n")
    after = rest.split("<!-- /bench -->", 1)[1]
    readme.write_text(f"{before}<!-- bench -->\n{table(rows)}\n<!-- /bench -->{after}")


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
        ("Text of the manual, in parallel", lambda: old_text(manual), lambda: new_text_parallel(manual)),
        ("Merge 10 documents and save", old_merge, new_merge),
        ("Stamp 19 pages and save", old_stamp, new_stamp),
        ("Encrypt with AES-256 and reopen", old_encrypt, new_encrypt),
    ]
    # Three rounds, so that a moment in which the machine is busy does not spoil a result.
    times = {name: (float("inf"), float("inf")) for name, _, _ in cases}
    for _ in range(3):
        for name, old, new in cases:
            (a, x), (b, y) = best(old), best(new)
            if x != y:
                raise SystemExit(f"{name}: the results differ, {x} and {y}")
            times[name] = min(a, times[name][0]), min(b, times[name][1])
    rows = [(name, a, b) for name, (a, b) in times.items()]
    for name, a, b in rows:
        print(f"{name:45}{a * 1000:>10,.1f} ms{b * 1000:>10,.1f} ms{a / b:>6.0f}x")
    if "--write" in sys.argv:
        publish(rows)


if __name__ == "__main__":
    main()
