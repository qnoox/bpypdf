from __future__ import annotations

import io
import os
from pathlib import Path

import pytest

import bpypdf
from samples import line, pages

CORPUS = Path(os.environ.get("BPYPDF_CORPUS", Path(__file__).parent / "corpus"))


@pytest.fixture
def three() -> bytes:
    return pages(line("First page"), line("Second page"), line("Third page"))


@pytest.fixture
def reader(three: bytes) -> bpypdf.PdfReader:
    return bpypdf.PdfReader(three)


@pytest.fixture
def writer(three: bytes) -> bpypdf.PdfWriter:
    return bpypdf.PdfWriter(clone_from=three)


@pytest.fixture
def check():
    """Saves a writer both ways and opens the results in strict pypdf, an independent reader."""
    import pypdf

    def run(w: bpypdf.PdfWriter, password: str | None = None) -> pypdf.PdfReader:
        found = []
        for compact in (True, False):
            data = w.to_bytes(compact=compact)
            assert not bpypdf.PdfReader(data, strict=True, password=password).warnings
            found.append(pypdf.PdfReader(io.BytesIO(data), strict=True, password=password))
        packed, plain = found
        assert [p.extract_text() for p in packed.pages] == [p.extract_text() for p in plain.pages]
        return plain

    return run
