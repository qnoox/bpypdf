"""Compares bpypdf with pypdf on pypdf's own sample files. Get them with tools/get_corpus.py."""

from __future__ import annotations

import difflib
import io
import logging
import re
import unicodedata
import warnings
from collections import Counter
from functools import lru_cache
from pathlib import Path

import pypdfium2
import pytest
from PIL import ImageOps

import bpypdf
from conftest import CORPUS
from samples import shown

pypdf = pytest.importorskip("pypdf")
FILES = sorted(p.relative_to(CORPUS).as_posix() for p in CORPUS.rglob("*.pdf"))
PASSWORDS = {
    "crazyones-encrypted-256.pdf": "password", "encrypted-file.pdf": "test", "libreoffice-writer-password.pdf": "openpassword",
    "encryption/r6-both-passwords.pdf": "foo", "encryption/r6-cleartext-metadata.pdf": "foo", "encryption/rc4-len48.pdf": "pw",
}  # fmt: skip

#: One process does all tests of a file, so pypdf reads it only once.
EACH = pytest.mark.parametrize("name", [pytest.param(f, marks=pytest.mark.xdist_group(f)) for f in FILES])

if not FILES:
    pytest.skip("no sample files; run tools/get_corpus.py", allow_module_level=True)


def near(a, b):
    return all(abs(x - y) <= 1e-3 * max(1, abs(x)) for x, y in zip(a, b))


@pytest.fixture(autouse=True)
def quiet():
    logging.disable(logging.CRITICAL)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        yield
    logging.disable(logging.NOTSET)


@lru_cache(maxsize=1)
def both(name: str):
    """The file in both libraries, and pypdf's text, which is slow to get."""
    data = (CORPUS / name).read_bytes()
    ours, theirs = bpypdf.PdfReader(data), pypdf.PdfReader(io.BytesIO(data))
    assert ours.is_encrypted == theirs.is_encrypted
    if ours.is_encrypted:
        for password in (PASSWORDS.get(name, ""), "asdfzxcv"):
            if ours.decrypt(password):
                assert theirs.decrypt(password)
                break
        else:
            pytest.fail("no known password opens this file")
    return ours, theirs, [p.extract_text() for p in theirs.pages]


def titles(outline) -> list:
    return [titles(i) if isinstance(i, list) else str(i.title) for i in outline]


@EACH
def test_same_structure(name):
    ours, theirs, _ = both(name)
    assert len(ours.pages) == len(theirs.pages)
    for a, b in zip(ours.pages, theirs.pages):
        assert a.rotation == b.rotation
        for box in ("mediabox", "cropbox"):
            assert [float(v) for v in getattr(a, box)] == pytest.approx([float(v) for v in getattr(b, box)], abs=0.01)
    assert {k: str(v) for k, v in (ours.metadata or {}).items()} == {k: str(v) for k, v in (theirs.metadata or {}).items()}
    assert ours.page_labels == theirs.page_labels
    assert titles(ours.outline) == titles(theirs.outline)
    assert set(ours.named_destinations) == set(theirs.named_destinations)
    for key, dest in ours.named_destinations.items():
        if dest.page is not None:
            assert dest.page_number == theirs.get_destination_page_number(theirs.named_destinations[key])
    # pypdf leaves out files attached to an annotation.
    assert set(theirs.attachments) <= set(ours.attachments)


@EACH
def test_same_form_fields(name):
    ours, theirs, _ = both(name)
    a, b = ours.get_fields(), theirs.get_fields()
    assert (a is None) == (b is None)
    if a is not None:
        # pypdf also lists the groups that fields are in; those have no type.
        assert {k: (f.field_type, str(f.value or "")) for k, f in a.items()} == {
            k: (f.field_type, str(f.value or "")) for k, f in b.items() if f.field_type
        }


def characters(text: str) -> Counter:
    return Counter(c for c in text if not c.isspace() and c.isprintable())


#: Files where bpypdf differs on purpose, with the share of characters that is still the same.
BETTER = {
    "multilang.pdf": 0.97,  # Flags come out as emoji.
    "issue-4591.pdf": 0.75,  # test_accents_without_an_encoding
}


def gaps(text: str) -> tuple[str, list[bool]]:
    """The letters of a text, and for each whether there is white space before it."""
    letters, spaced, space = [], [], True
    for c in unicodedata.normalize("NFKC", text):
        if c.isspace() or c in "\0\xad\u200b\ufffe":
            space = space or c != "\xad"
        else:
            letters.append(c)
            spaced.append(space)
            space = False
    return "".join(letters), spaced


@EACH
def test_words_end_where_others_see_it(name):
    """Where pypdf and PDFium agree that two letters belong together, or do not, bpypdf says the same."""
    ours, _, expect = both(name)
    pdfium = pypdfium2.PdfDocument(CORPUS / name, password=PASSWORDS.get(name, "asdfzxcv" if "user-password" in name else None))
    for i, page in enumerate(ours.pages[:12]):
        mine, here = gaps(page.extract_text())
        votes = Counter()
        for text in (expect[i], pdfium[i].get_textpage().get_text_bounded()):
            theirs, there = gaps(text)
            for a, b, size in difflib.SequenceMatcher(None, mine, theirs, autojunk=False).get_matching_blocks():
                for k in range(1, size):
                    votes[a + k] += here[a + k] != there[b + k]
        wrong = [mine[max(0, k - 9) : k] + "|" + mine[k : k + 9] for k, n in votes.items() if n == 2]
        assert not wrong, f"page {i}: {wrong}"


@EACH
def test_same_text(name):
    """The same characters on every page, up to spacing and order, which are a matter of taste."""
    ours, _, expect = both(name)
    for i, (got, want) in enumerate(zip(ours.extract_text(), expect)):
        a, b = characters(got), characters(want)
        shared, total = (a & b).total(), max(a.total(), b.total())
        assert total == 0 or shared / total >= BETTER.get(name, 0.985), f"page {i}: {(a - b)} only here, {(b - a)} missing"


def test_word_agreement_over_all_files():
    """Words come out whole: over the corpus, nearly all of pypdf's words are found."""
    same = total = 0
    for name in FILES:
        ours, _, expect = both(name)
        for got, want in zip(ours.extract_text(), expect):
            a, b = (Counter(re.findall(r"\w+", t)) for t in (got, want))
            same += (a & b).total()
            total += b.total()
    assert total > 20_000 and same / total > 0.97


@EACH
def test_same_images(name):
    ours, theirs, _ = both(name)
    for a, b in zip(ours.pages, theirs.pages):
        assert len(a.images) == len(b.images)
        for x, y in zip(a.images, b.images):
            assert (x.image.width, x.image.height) == (x.width, x.height)
            try:
                theirs_image = y.image
            except pypdf.errors.DependencyError:
                continue  # pypdf needs an extra program for JBIG2.
            if theirs_image is None or x.image.size != theirs_image.size:
                continue
            p, q = x.image.convert("RGB").resize((24, 24)), theirs_image.convert("RGB").resize((24, 24))
            if name == "issue-301.pdf":
                q = ImageOps.invert(q)  # The palette is white, black: pypdf has it the wrong way round.
            off = sum(abs(i - j) for i, j in zip(p.tobytes(), q.tobytes())) / (24 * 24 * 3)
            assert off < 6, f"{x} looks different"


@EACH
def test_saving_keeps_everything(name):
    ours, _, expect = both(name)
    text = ours.extract_text()
    clone, joined = bpypdf.PdfWriter(clone_from=ours), bpypdf.PdfWriter()
    joined.append(ours)
    for w, compact in ((clone, False), (clone, True), (joined, True)):
        data = w.to_bytes(compact=compact)
        again = bpypdf.PdfReader(data, strict=True)
        assert again.extract_text() == text and titles(again.outline) == titles(ours.outline)
    # Another reader finds the same text in our output as in the original.
    other = pypdf.PdfReader(io.BytesIO(data), strict=True)
    assert [p.extract_text() for p in other.pages] == expect


@EACH
def test_sanitizing_leaves_text_and_no_findings(name):
    ours, _, _ = both(name)
    w = bpypdf.PdfWriter(clone_from=ours)
    w.sanitize(links=True, metadata=True)
    again = bpypdf.PdfReader(w.to_bytes(), strict=True)
    assert again.audit() == [] and again.extract_text() == ours.extract_text()


def test_the_corpus_is_complete():
    assert len(FILES) == 76 and Path(CORPUS, "crazyones.pdf").exists()


# Files where redaction stops because it cannot be sure.
UNSURE = {
    "Seige_of_Vicksburg_Sample_OCR.pdf": "JBIG2",
    "issue-4591.pdf": "without readable characters",
}


@EACH
def test_redaction(name):
    """A word from the file is gone afterwards, for pypdf too, and the other words are still there."""
    ours, _, _ = both(name)
    if len(ours.pages) > 50:
        pytest.skip("many pages")
    texts = [p.extract_text() for p in ours.pages]
    words = sorted({x for t in texts for x in re.findall(r"[^\W\d_]{4,}", t)})
    if not words:
        pytest.skip("no words")
    word = words[len(words) // 2]
    w = bpypdf.PdfWriter(clone_from=ours)
    if name in UNSURE:
        with pytest.raises(bpypdf.errors.RedactionError, match=UNSURE[name]):
            w.redact(word, attachments="remove")
        return
    assert w.redact(word, attachments="remove") > 0
    data = w.to_bytes()
    left = [p.extract_text() for p in bpypdf.PdfReader(data).pages]
    for text in (*left, *(p.extract_text() for p in pypdf.PdfReader(io.BytesIO(data)).pages)):
        assert word.lower() not in re.sub(r"\s+", " ", text).lower()

    def rest(all_texts):
        return Counter(re.sub(re.escape(word), " ", " ".join(all_texts), flags=re.IGNORECASE).split())

    assert sum((rest(texts) - rest(left)).values()) <= 0.01 * sum(rest(texts).values()) + 2


@EACH
def test_visitors(name):
    """The same commands in the same order with the same matrices, and the text in one piece."""
    ours, theirs, _ = both(name)
    for i in range(min(len(ours.pages), 8)):
        runs = []
        for page in (theirs.pages[i], ours.pages[i]):
            steps, texts = [], []
            try:
                whole = page.extract_text(
                    visitor_operand_before=lambda op, _, cm, tm: steps.append((op, [*cm, *tm])),  # noqa: B023
                    visitor_text=lambda text, *_: texts.append(text),  # noqa: B023
                )
            except Exception:
                if page is ours.pages[i]:
                    raise
                pytest.skip("pypdf cannot read this page")
            runs.append(steps)
        assert "".join(texts) == whole == ours.pages[i].extract_text()
        if name == "example.pdf":
            continue  # pypdf stops in the middle of a form there
        assert [op for op, _ in runs[1]] == [op for op, _ in runs[0]]
        # Inside reused parts pypdf starts again with new matrices, which says nothing about the page.
        if not any(x.get("/Subtype") == "/Form" for x in ours.pages[i].get("/Resources", {}).get("/XObject", {}).values()):
            assert all(near(x[1], y[1]) for x, y in zip(*runs))


@EACH
def test_xmp(name):
    ours, theirs, _ = both(name)
    if theirs.xmp_metadata is None:
        assert ours.xmp_metadata is None
        return
    for key in dir(type(theirs.xmp_metadata)):
        if key.startswith(("dc_", "pdf_", "pdfaid_", "xmp_", "xmpmm_", "custom_")):
            assert getattr(ours.xmp_metadata, key) == getattr(theirs.xmp_metadata, key), key


#: A scan whose letters stand so far apart that what makes a word depends on the order.
SCAN = "issue-301.pdf"
BULLET = re.compile("[•◦▪▫●○■□‣⁃∙·\uf000-\uf0ffo*–-]")


@EACH
def test_markdown_has_the_same_words(name):
    """Every word once, also after a Markdown parser has read the result."""
    ours, _, _ = both(name)

    def words(text: str) -> Counter[str]:
        return Counter("-" if BULLET.fullmatch(w) else w for w in text.replace("\0", "").split())

    for page in ours.pages:
        plain, seen = words(page.extract_text()), words(shown(page.to_markdown()))
        lost, new = plain - seen, seen - plain
        # Halves of a word that a line break split are one word now, with or without the hyphen.
        for w in new:
            assert name == SCAN or any(a.endswith(("-", "\xad")) and w in (a + b, a[:-1] + b) for a in lost for b in lost), w
        assert name == SCAN or sum(new.values()) * 2 == sum(lost.values())
    # All pages together have the same letters as each on its own.
    letters = [re.sub(r"[\W_]", "", text) for text in (shown(ours.to_markdown()), "".join(shown(p.to_markdown()) for p in ours.pages))]
    assert Counter(letters[0]) == Counter(letters[1])


@EACH
def test_tables_hold_text_of_the_page(name):
    ours, _, _ = both(name)
    for page in ours.pages:
        letters = Counter(re.sub(r"\s", "", page.extract_text()))
        for lines in (True, False):
            for t in page.find_tables(lines=lines):
                assert {len(row) for row in t.rows} == {len(t.rows[0])}
                assert not Counter(re.sub(r"\s", "", "".join(c.text for c in t.cells))) - letters
                places = [(r, c) for x in t.cells for r in range(x.row, x.row + x.rows) for c in range(x.column, x.column + x.columns)]
                assert len(places) == len(set(places))
                assert all(0 <= r < len(t.rows) and 0 <= c < len(t.rows[0]) for r, c in places)


def test_accents_without_an_encoding():
    """pypdf and PDFium read `dØcembre` and `dÈcembre` here. The page shows what the font's own names say."""
    page = bpypdf.PdfReader(CORPUS / "issue-4591.pdf").pages[0]
    assert page.extract_text() == "“décembre, crème, l'eau\nÀ côté : Être, ça, où, Noël”"
