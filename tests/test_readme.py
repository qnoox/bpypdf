"""Runs the examples in the README."""

from __future__ import annotations

import os
import re
import shlex
import subprocess
import sys
from pathlib import Path

import pytest
from PIL import Image

import bpypdf
from bpypdf import PdfReader, PdfWriter
from samples import form, line, pages

README = (Path(__file__).resolve().parent.parent / "README.md").read_text(encoding="utf-8")
EXAMPLES = re.findall(r"^### (.+?)\n(.*?)(?=^##)", README, re.S | re.M)
PYTHON = [pytest.param(code, id=title) for title, body in EXAMPLES for code in re.findall(r"```python\n(.*?)```", body, re.S)]
SHELL = [c for title, body in EXAMPLES if title == "In the shell" for c in re.findall(r"^bpypdf .+$", body, re.M)]


@pytest.fixture
def folder(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    Image.new("RGB", (8, 8), "red").save("red.pdf")
    w = PdfWriter(clone_from=pages(line("Annual report"), line("The total") + line("revenue grew", y=685), line("End")))
    w.append("red.pdf")
    w.add_metadata({"/Title": "Report"})
    w.write("report.pdf")
    w = PdfWriter(clone_from=pages(line("Hello")))
    w.add_js("app.alert(1)")
    w.write("upload.pdf")
    Path("letter.pdf").write_bytes(pages(line("Dear Ada Lovelace,") + line("Regards", y=600)))
    Path("cover.pdf").write_bytes(pages(line("Cover")))
    Path("stamp.pdf").write_bytes(pages(line("DRAFT")))
    Path("form.pdf").write_bytes(form())
    return tmp_path


def test_the_examples_were_found():
    assert len(PYTHON) == 8
    assert len(SHELL) == 11


@pytest.mark.parametrize("code", PYTHON)
def test_python(folder, code, capsys):
    exec(compile(code, "README.md", "exec"), {"__name__": "readme"})
    shown = capsys.readouterr().out
    if "highlighted.pdf" in code:
        assert "Annual (72.0, " in shown
        found = [a["/Subtype"] for p in PdfReader("highlighted.pdf").pages for a in p.annotations or []]
        assert found == ["/Highlight"] * 2
    elif "clean.pdf" in code:
        assert "high javascript app.alert(1)" in shown
        assert PdfReader("clean.pdf").audit() == []
    elif "redacted.pdf" in code:
        assert PdfReader("redacted.pdf").pages[0].extract_text() == "Regards"
    elif "book.pdf" in code:
        text = PdfReader("book.pdf").extract_text()
        assert len(text) == 4
        assert "Cover" in text[0] and "revenue" in text[1]
        assert all("DRAFT" in t for t in text)
    elif "filled.pdf" in code:
        r = PdfReader("filled.pdf")
        assert "Ada Lovelace" in r.pages[0].extract_text() and not r.get_fields()
    elif "locked.pdf" in code:
        assert PdfReader("locked.pdf").encryption_method == "AES-256"
    elif "image.data" in code:
        assert [p.name[0] for p in folder.glob("[0-9]-*")] == ["3"]
    else:
        assert "4 Report\nAnnual report\n" in shown


def test_shell(folder):
    env = dict(os.environ, PYTHONPATH=str(Path(bpypdf.__file__).parent.parent))
    out = {}
    for command in SHELL:
        args = shlex.split(command)[1:]
        done = subprocess.run([sys.executable, "-m", "bpypdf", *args], env=env, capture_output=True, text=True)
        assert done.returncode == 0, f"{command}\n{done.stderr}"
        out[args[0]] = done.stdout
    assert "Annual report" in out["text"]
    assert "revenue" in out["search"]
    assert "Ada" not in PdfReader("redacted.pdf").pages[0].extract_text()
    assert len(PdfReader("book.pdf").pages) == 4
    assert len(list(Path("parts").iterdir())) == 2
    assert not PdfReader("open.pdf").is_encrypted
    assert len(list(Path("pictures").iterdir())) == 1


def test_links_to_files():
    # PyPI shows this file too, so links into the repository have to be complete.
    root = Path(__file__).resolve().parent.parent
    inside = re.findall(r"https://(?:raw\.githubusercontent\.com/qnoox/bpypdf/main|github\.com/qnoox/bpypdf/blob/main)/([^)\"#]+)", README)
    assert len(inside) >= 6
    for target in inside:
        assert (root / target).exists(), target
    for target in re.findall(r'(?:\]\(|src="|srcset=")([^)"]+)', README):
        assert target.startswith(("https://", "#")), target
