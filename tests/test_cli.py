from __future__ import annotations

import io
import json
import os
import stat
import subprocess
import sys

import pytest

import bpypdf
from bpypdf import PdfReader, PdfWriter
from bpypdf.__main__ import main
from samples import hostile, line, obj, pages


@pytest.fixture
def folder(tmp_path, three, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "a.pdf").write_bytes(three)
    (tmp_path / "bad.pdf").write_bytes(hostile())
    return tmp_path


def test_info(folder, capsys):
    assert main(["info", "bad.pdf"]) == 0
    out = capsys.readouterr().out
    assert "Pages: 1" in out and "Title: Invoice" in out and "Attachments: x.exe" in out
    assert main(["info", "a.pdf", "--json"]) == 0
    got = json.loads(capsys.readouterr().out)
    assert got["pages"] == 3 and got["page_size"] == [612, 792] and got["encryption"] is None


def test_text(folder, capsys):
    main(["text", "a.pdf"])
    assert capsys.readouterr().out == "First page\fSecond page\fThird page\n"
    main(["text", "a.pdf", "-p", "last,1", "--layout"])
    assert [x.strip() for x in capsys.readouterr().out.split("\f")] == ["Third page", "First page"]


@pytest.mark.parametrize(("spec", "expect"), [
    ("2", "S"), ("1-2", "FS"), ("2-", "ST"), ("last-1", "TSF"), ("3,1-1", "TF"), (" 1 - last ", "FST"),
])  # fmt: skip
def test_page_ranges(folder, capsys, spec, expect):
    main(["text", "a.pdf", "-p", spec])
    assert "".join(x[0] for x in capsys.readouterr().out.split("\f")) == expect


@pytest.mark.parametrize("spec", ["0", "4", "2-9", "x", "", "1:2", "1,,2"])
def test_wrong_page_ranges(folder, capsys, spec):
    assert main(["text", "a.pdf", "-p", spec]) == 2


def test_search_exit_codes(folder, capsys):
    assert main(["search", "a.pdf", "second"]) == 0
    assert capsys.readouterr().out.startswith("page 2 at 72,")
    assert main(["search", "a.pdf", "second", "--case-sensitive"]) == 1
    capsys.readouterr()
    main(["search", "a.pdf", "page", "--json"])
    assert [h["page"] for h in json.loads(capsys.readouterr().out)] == [1, 2, 3]


def test_merge(folder):
    assert main(["merge", "a.pdf[2-]", "a.pdf", "bad.pdf", "-o", "out.pdf", "--bookmarks", "--dedupe"]) == 0
    r = PdfReader("out.pdf", strict=True)
    assert r.extract_text() == ["Second page", "Third page", "First page", "Second page", "Third page", "Looks harmless"]
    assert [(o.title, o.page_number) for o in r.outline] == [("a", 0), ("a", 2), ("bad", 5)]


def test_split(folder, capsys):
    main(["split", "a.pdf", "-o", "parts"])
    names = sorted(p.name for p in (folder / "parts").iterdir())
    assert names == ["a-1.pdf", "a-2.pdf", "a-3.pdf"]
    assert PdfReader(folder / "parts" / "a-2.pdf").extract_text() == ["Second page"]
    main(["split", "a.pdf", "-o", "pairs", "--every", "2"])
    assert [len(PdfReader(p).pages) for p in sorted((folder / "pairs").iterdir())] == [2, 1]
    with pytest.raises(SystemExit):
        main(["split", "a.pdf", "-o", "x", "--every", "0"])


def test_encrypt_and_decrypt(folder, monkeypatch, capsys):
    monkeypatch.setattr("getpass.getpass", lambda _: "typed")
    assert main(["encrypt", "a.pdf", "-o", "locked.pdf"]) == 0
    assert main(["text", "locked.pdf"]) == 2
    assert "--password" in capsys.readouterr().err
    assert main(["text", "locked.pdf", "--password", "wrong"]) == 2
    assert main(["decrypt", "locked.pdf", "-o", "open.pdf", "--password", "-"]) == 0
    assert not PdfReader("open.pdf").is_encrypted


def test_audit_and_sanitize(folder, capsys):
    assert main(["audit", "a.pdf"]) == 0
    assert main(["audit", "bad.pdf"]) == 1
    assert "high   javascript" in capsys.readouterr().out
    assert main(["sanitize", "bad.pdf", "-o", "good.pdf", "--links", "--metadata"]) == 0
    assert "removed javascript" in capsys.readouterr().err
    assert main(["audit", "good.pdf", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == []


def test_images(folder, capsys):
    image = "q BI /W 1 /H 1 /CS /G /BPC 8 ID x EI Q"
    (folder / "i.pdf").write_bytes(pages(image, image))
    main(["images", "i.pdf", "-o", "img", "-p", "2"])
    assert os.listdir("img") == ["page2-1.png"]


def test_errors_are_short(folder, capsys):
    assert main(["info", "nope.pdf"]) == 2
    (folder / "x.pdf").write_text("not a pdf")
    assert main(["info", "x.pdf"]) == 2
    assert main(["text", "a.pdf", "-p", "9"]) == 2
    err = capsys.readouterr().err
    assert err.count("bpypdf:") == 3 and "Traceback" not in err


def test_a_failed_write_leaves_the_old_file(folder, monkeypatch):
    before = (folder / "a.pdf").read_bytes()

    def full(fd, _mode):
        os.close(fd)
        raise OSError("disk full")

    monkeypatch.setattr("bpypdf.__main__.open", full, raising=False)
    assert main(["merge", "bad.pdf", "-o", "a.pdf"]) == 2
    monkeypatch.undo()
    assert (folder / "a.pdf").read_bytes() == before and len(os.listdir(folder)) == 2


def test_control_codes_do_not_reach_the_terminal(folder, capsys):
    w = PdfWriter(clone_from=pages(line("x")))
    w.add_metadata({"/Title": "\x1b]0;owned\x07"})
    w.write("e.pdf")
    main(["info", "e.pdf"])
    out = capsys.readouterr().out
    assert "\x1b" not in out and "owned" in out


def test_as_a_program_with_pipes(three):
    env = dict(os.environ, PYTHONPATH=os.path.dirname(os.path.dirname(bpypdf.__file__)))
    run = lambda *a, data=b"": subprocess.run([sys.executable, "-m", "bpypdf", *a], input=data, capture_output=True, env=env, timeout=60)  # noqa: E731
    out = run("merge", "-", "-o", "-", data=three)
    assert out.returncode == 0 and len(PdfReader(io.BytesIO(out.stdout)).pages) == 3
    assert run("--version").stdout.decode().strip() == bpypdf.__version__


def test_a_pdf_cannot_control_the_terminal(folder, capsys):
    cmap = obj(b"1 begincodespacerange <00> <ff> endcodespacerange 2 beginbfchar <41> <001b> <42> <009b> endbfchar")
    font = "<</Type/Font/Subtype/Type1/BaseFont/Helvetica/ToUnicode 50 0 R>>"
    w = PdfWriter(clone_from=pages(line("A]0;owned B2J"), more={3: font, 50: cmap}))
    w.add_js("a\nhigh   launch: not true \x1b[2J")
    w.add_attachment("a\x9b2J\nb", b"x")
    w.add_metadata({"/Title": "a\x1b[2J\x9b\nPages: 9"})
    w.write("esc.pdf")
    for args in (["text"], ["text", "--layout"], ["search", "owned"], ["info"], ["audit"], ["info", "--json"], ["audit", "--json"]):
        main([args[0], "esc.pdf", *args[1:]])
        out = capsys.readouterr().out
        assert out and not set(out) & {"\x1b", "\x9b", "\r"}, args
        if args == ["audit"]:
            assert len(out.splitlines()) == 2
        if "--json" in args:
            got = json.loads(out)
            assert "\x9b" in (got["metadata"]["Title"] if args[0] == "info" else got[1]["detail"])


@pytest.mark.skipif(sys.platform == "win32", reason="modes, links and pipes")
def test_output_respects_what_is_there(folder):
    private = folder / "private.pdf"
    private.write_bytes(b"old")
    private.chmod(0o600)
    assert main(["decrypt", "a.pdf", "-o", "private.pdf"]) == 0
    assert stat.S_IMODE(private.stat().st_mode) == 0o600 and len(PdfReader("private.pdf").pages) == 3

    mask = os.umask(0o027)
    try:
        main(["decrypt", "a.pdf", "-o", "new.pdf"])
    finally:
        os.umask(mask)
    assert stat.S_IMODE((folder / "new.pdf").stat().st_mode) == 0o640

    (folder / "link.pdf").symlink_to("new.pdf")
    main(["encrypt", "a.pdf", "-o", "link.pdf", "--user-password", "x"])
    assert (folder / "link.pdf").is_symlink() and PdfReader("new.pdf").is_encrypted

    os.mkfifo("pipe")
    with subprocess.Popen(["cat", "pipe"], stdout=subprocess.PIPE) as cat:
        main(["decrypt", "a.pdf", "-o", "pipe"])
        assert len(PdfReader(cat.communicate(timeout=20)[0]).pages) == 3
    assert stat.S_ISFIFO((folder / "pipe").stat().st_mode)

    assert main(["decrypt", "a.pdf", "-o", "missing/x.pdf"]) == 2
    assert main(["decrypt", "a.pdf", "-o", "."]) == 2
    assert not list(folder.glob(".bpypdf-*"))
