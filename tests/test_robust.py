"""Hostile and damaged input: an error or a result, in bounded time and memory, never a crash."""

from __future__ import annotations

import gc
import random
import sys
import threading
import time
import zlib

import pytest

from bpypdf import PdfReader, PdfWriter, errors
from samples import FORM, deflate, form, hostile, line, obj, pages, pdf


def tolerate(act) -> None:
    """For parts that may fail on their own, with an error meant for the caller."""
    try:
        act()
    except errors.BloodTrapError:
        raise
    except (errors.PyPdfError, ValueError):
        pass


def hide(r: PdfReader) -> None:
    """Redacts a word and an area. It may refuse, but never find the word itself when it is done."""
    words = [x for p in r.pages[:5] for x in p.extract_words() if len(x.text) > 3]
    for call in (
        lambda w: w.redact(words[len(words) // 2].text, attachments="remove", unreadable="keep"),
        lambda w: w.pages[0].redact([words[0].rect, (100, 100, 300, 300)], attachments="keep", unreadable="keep"),
    ):
        w = PdfWriter(clone_from=r)
        refused = ""
        try:
            call(w)
        except IndexError:
            return
        except errors.RedactionError as e:
            refused = str(e)
        except ValueError as e:
            # A damaged file can put a word anywhere, and areas have a limit.
            assert "below a billion" in str(e)  # noqa: PT017
        assert "still be found" not in refused and "could not be removed" not in refused
        w.to_bytes()


def use(data: bytes) -> None:
    """Runs everything a reader and writer can do. Only documented errors may come out."""
    r = PdfReader(data)
    if r.is_encrypted and not r.decrypt(""):
        return
    r.extract_text()
    r.extract_text("layout")
    r.search("a")
    r.to_markdown(headers=False)
    for p in r.pages[:5]:
        p.extract_words()
        p.to_markdown()
        p.find_tables()
        p.find_tables(lines=False)
        seen: list[str] = []
        text = p.extract_text(
            visitor_text=lambda t, *_: seen.append(t),  # noqa: B023
            visitor_operand_before=lambda *_: None,
        )
        assert "".join(seen) == text == p.extract_text()
        p.extract_text(orientations=(90, 180), space_width=300)
        tolerate(lambda p=p: p.replace_contents(p.get_contents()))
        for image in p.images:
            tolerate(lambda image=image: image.data)
    tolerate(lambda: r.xmp_metadata and r.xmp_metadata.dc_title)
    _ = r.xfa, r.threads, r.open_destination, [r.get_pages_showing_field(f) for f in (r.get_fields() or {}).values()]
    _ = r.metadata, r.outline, r.named_destinations, r.page_labels, r.get_fields(), r.attachments, r.audit()
    w = PdfWriter()
    w.append(r)
    w.reattach_fields()
    w.add_form_topname("top")
    w.get_outline_root().empty_tree()
    w.flatten()
    w.sanitize()
    w.compress_identical_objects()
    hide(r)
    w.remove_images()
    w.remove_text()
    for compact in (False, True):
        assert len(PdfReader(w.to_bytes(compact=compact)).pages) == len(r.pages)


def survives(data: bytes) -> None:
    try:
        use(data)
    except errors.BloodTrapError:
        raise
    except (errors.PyPdfError, ValueError):
        pass


# ---- Bombs


def test_a_decompression_bomb_is_stopped():
    bomb = zlib.compress(bytes(300 << 20), 9)
    data = pages("", more={11: obj(bomb, Filter="/FlateDecode")})
    start = time.perf_counter()
    with pytest.raises(errors.LimitReachedError):
        PdfReader(data).pages[0].get_contents()
    assert time.perf_counter() - start < 5


def test_nested_bombs_are_stopped():
    inner = zlib.compress(zlib.compress(bytes(300 << 20), 9), 9)
    data = pages("", more={11: obj(inner, Filter="[/FlateDecode/FlateDecode]")})
    with pytest.raises(errors.LimitReachedError):
        PdfReader(data).pages[0].get_contents()


def test_many_filters_are_refused():
    data = pages("", more={11: obj(b"00>", Filter="[" + "/ASCIIHexDecode" * 500 + "]")})
    survives(data)


def test_forms_that_multiply():
    """Ten forms, each drawing the next ten times: 10^10 drawings if followed blindly."""
    more: dict = {}
    for i in range(10):
        res = f"<</XObject<</N {51 + i} 0 R>>/Font<</F1 3 0 R>>>>"
        more[50 + i] = obj(b"/N Do " * 10, Subtype="/Form", BBox="[0 0 9 9]", Resources=res)
    more[60] = obj(line("boom").encode(), Subtype="/Form", BBox="[0 0 9 9]")
    data = pages("/X Do", page="/Resources<</Font<</F1 3 0 R>>/XObject<</X 50 0 R>>>>", more=more)
    start = time.perf_counter()
    survives(data)
    assert time.perf_counter() - start < 20


# ---- Structure


def test_cycles_everywhere():
    survives(pdf({1: "<</Type/Catalog/Pages 2 0 R>>", 2: "<</Type/Pages/Count 1/Kids[2 0 R 2 0 R]>>"}))
    survives(pages("", catalog="/Outlines 50 0 R", more={
        50: "<</First 51 0 R/Last 51 0 R>>", 51: "<</Title(x)/Next 51 0 R/First 50 0 R/Parent 51 0 R>>",
    }))  # fmt: skip
    survives(pages("", catalog="/Names<</Dests 50 0 R/EmbeddedFiles 50 0 R>>/PageLabels 50 0 R", more={50: "<</Kids[50 0 R 50 0 R]>>"}))
    survives(pages("", catalog="/AcroForm<</Fields[50 0 R]>>", more={50: "<</T(a)/Kids[50 0 R]/Parent 50 0 R>>"}))
    survives(
        pages(
            "/X Do",
            page="/Resources<</XObject<</X 50 0 R>>>>",
            more={50: obj(b"/X Do", Subtype="/Form", Resources="<</XObject<</X 50 0 R>>>>")},
        )
    )
    survives(pages("", more={11: "11 0 R", 3: "3 0 R"}))
    survives(pages("", more={50: "51 0 R", 51: "50 0 R"}, catalog="/Metadata 50 0 R"))


def test_xref_chain_loop(three):
    start = three.rindex(b"xref\n0")
    looped = three.replace(b"/Root 1 0 R", b"/Prev %d/Root 1 0 R" % start)
    assert len(PdfReader(looped).pages) == 3


@pytest.mark.parametrize("deep", [b"[" * 200_000, b"<<" * 0 + b"<</A" * 100_000, b"(" * 200_000])
def test_deep_nesting(three, deep):
    survives(three.replace(b"/Type/Catalog", b"/Type/Catalog/X " + deep))
    survives(pages(deep + b" Tj"))


def test_a_deep_page_tree():
    n = 3000
    tree: dict = {i: f"<</Type/Pages/Count 1/Parent {i - 1} 0 R/Kids[{i + 1} 0 R]>>" for i in range(3, n)}
    survives(
        pdf({1: "<</Type/Catalog/Pages 2 0 R>>", 2: "<</Type/Pages/Count 1/Kids[3 0 R]>>", **tree, n: f"<</Type/Page/Parent {n - 1} 0 R>>"})
    )


def test_lies_about_sizes(three):
    survives(three.replace(b"/Count 3", b"/Count 2147483647"))
    survives(three.replace(b"/Size 16", b"/Size 99999999999"))
    survives(three.replace(b"xref\n0 16", b"xref\n0 999999999"))
    survives(three.replace(b"/Length ", b"/Length 9999999"))
    survives(three.replace(b"/Length ", b"/Length -"))
    survives(pages("", page="/MediaBox[0 0 1e308 -1e308]/Rotate 1e30"))
    survives(pages("", page="/MediaBox[(a)/b null 7]/Annots 5/Contents[1 2 3]"))


def test_wrong_types_everywhere():
    """Swaps each value of the catalog and page for every kind of object."""
    odd = ["null", "true", "-1", "1e99", "(s)", "/N", "[]", "<<>>", "99 0 R", "11 0 R", "1 0 R"]
    for key in ("Outlines", "AcroForm", "Names", "Dests", "PageLabels", "OpenAction", "Metadata", "Pages"):
        for v in odd:
            survives(pages(line("x"), catalog=f"/{key} {v}"))
    for key in ("Resources", "Contents", "Annots", "MediaBox", "Rotate", "Parent", "Type"):
        for v in odd:
            survives(pages(line("x"), page=f"/{key} {v}"))
    for key in ("Encoding", "ToUnicode", "Widths", "FirstChar", "DescendantFonts", "Subtype", "FontDescriptor"):
        for v in odd:
            survives(pages(line("x"), more={3: f"<</Type/Font/Subtype/Type0/{key} {v}>>"}))
    for num in range(50, 59):
        for v in odd:
            survives(pages(line("x"), **{**FORM, "more": {**FORM["more"], num: v}}))


# ---- Fuzzing


def seeds() -> list[bytes]:
    w = PdfWriter(clone_from=form())
    w.add_outline_item("One", 0)
    w.add_attachment("a.txt", b"data")
    w.set_page_label(0, 0, "/r")
    locked = PdfWriter(clone_from=form())
    locked.encrypt("", "o")
    return [
        form(),
        hostile(),
        w.to_bytes(),
        w.to_bytes(compact=True),
        locked.to_bytes(),
        pages("", more={11: deflate(line("z").encode() * 50)}),
    ]


TOKENS = [b"0", b"-1", b"4294967296", b"1 0 R", b"<<", b">>", b"[", b"]", b"(", b")", b"null", b"/Kids", b"/Length", b"/Filter",
          b"stream", b"endstream", b"endobj", b"%", b"\x00", b"\xff" * 4, b"/Parent", b"1e38", b"obj", b"trailer", b"xref"]  # fmt: skip


@pytest.mark.parametrize("seed", range(8))
def test_mutated_files(seed):
    rnd = random.Random(seed)
    base = seeds()
    for _ in range(150):
        data = bytearray(rnd.choice(base))
        for _ in range(rnd.choice((1, 1, 2, 4, 16))):
            i = rnd.randrange(len(data))
            match rnd.randrange(5):
                case 0:
                    data[i] = rnd.randrange(256)
                case 1:
                    data[i : i + rnd.randrange(1, 8)] = rnd.choice(TOKENS)
                case 2:
                    del data[i : i + rnd.randrange(1, 60)]
                case 3:
                    j = rnd.randrange(len(data))
                    data[i:i] = data[j : j + rnd.randrange(1, 60)]
                case 4:
                    data[i] ^= 1 << rnd.randrange(8)
        try:
            survives(bytes(data))
        except errors.BloodTrapError as e:  # pragma: no cover
            pytest.fail(f"seed {seed}: {e}\n{bytes(data)!r}"[:3000])


def test_every_truncation():
    data = seeds()[2]
    for n in range(0, len(data), max(1, len(data) // 400)):
        survives(data[:n])


# ---- Handles, memory, threads


def test_objects_outlive_their_reader(three):
    page = PdfReader(three).pages[0]
    gc.collect()
    assert page.extract_text() == "First page"


def test_everything_fails_cleanly_after_close(three):
    r = PdfReader(three)
    page, root = r.pages[0], r.root_object
    r.close()
    for act in (
        lambda: len(r.pages),
        page.extract_text,
        lambda: root["/Pages"],
        lambda: PdfWriter().append(r),
        lambda: PdfWriter(clone_from=r),
        r.audit,
    ):
        with pytest.raises(errors.ClosedError):
            act()


def test_stale_objects(writer):
    writer.root_object["/A"] = [[1]]
    inner = writer.root_object["/A"][0]
    del writer.root_object["/A"]
    with pytest.raises(errors.PdfReadError):
        len(inner)
    page = writer.pages[1]
    writer.remove_page(1)
    assert page.page_number is None and isinstance(page.extract_text(), str)


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="reads /proc")
def test_memory_is_returned():
    def used() -> int:
        with open("/proc/self/statm") as f:
            return int(f.read().split()[1]) * 4096

    data = pages(*[line(f"Page {i}") + "% " + "x" * 20000 for i in range(20)])

    def work(n: int) -> None:
        for _ in range(n):
            w = PdfWriter(clone_from=data)
            w.append(data)
            PdfReader(w.to_bytes()).extract_text()

    work(30)
    before = used()
    work(150)
    # Each round handles over 1.6 MB, so a leak of a twentieth of it would show.
    assert used() - before < 12_000_000


def test_threads():
    r = PdfReader(pages(*[line(f"Page {i}") for i in range(40)]))
    expect = r.extract_text()
    wrong = []

    def work(k: int) -> None:
        mine = PdfWriter(clone_from=r)
        for i in range(40):
            if r.pages[i].extract_text() != expect[i]:
                wrong.append(i)
        mine.append(r)
        other = PdfWriter()
        other.append(mine)
        mine.append(other)
        if len(mine.pages) != 160 or len(r.extract_text()) != 40:
            wrong.append(-k)

    threads = [threading.Thread(target=work, args=(k,)) for k in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(60)
    assert not wrong and not any(t.is_alive() for t in threads)
