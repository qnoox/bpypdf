"""Pages as Markdown. Each page is made here, so the exact result is known."""

from __future__ import annotations

import re

import pytest

from bpypdf import PdfReader, PdfWriter, errors
from bpypdf.__main__ import main
from conftest import CORPUS
from samples import obj, pages, shown
from samples import pdf as build

FONTS = "/Resources<</Font<<" + "".join(
    f"/{key}<</Type/Font/Subtype/Type1/BaseFont/{name}/Encoding/WinAnsiEncoding>>"
    for key, name in {
        "F": "Helvetica",
        "B": "Helvetica-Bold",
        "I": "Helvetica-Oblique",
        "X": "Helvetica-BoldOblique",
        "C": "Courier",
    }.items()
)
FONTS += ">>>>"
WIDE = "the lazy dog sleeps while a quick brown fox jumps over the old wooden fence"


def at(x: float, y: float, *parts: tuple[str, str] | str, size: float = 11) -> str:
    """A line of text. A part is a font and its words, or words in Helvetica."""
    out = f"BT {x} {y} Td "
    for p in parts:
        font, text = ("F", p) if isinstance(p, str) else p
        escaped = re.sub(r"([()\\])", r"\\\1", text)
        out += f"/{font} {size} Tf ({escaped}) Tj "
    return out + "ET\n"


def lines(*texts: str, x: float = 72, y: float = 700, step: float = 13, size: float = 11) -> str:
    return "".join(at(x, y - i * step, t, size=size) for i, t in enumerate(texts))


def read(*contents: str, **options) -> PdfReader:
    return PdfReader(pages(*contents, page=FONTS + options.pop("page", ""), **options))


def md(*contents: str, headers: bool = True, **options) -> str:
    return read(*contents, **options).to_markdown(headers=headers)


# ---- Paragraphs ------------------------------------------------------------------------------


def test_lines_of_a_paragraph_are_joined():
    assert md(lines(f"First {WIDE}", f"and {WIDE}", "until it ends.")) == f"First {WIDE} and {WIDE} until it ends."


def test_a_larger_distance_begins_a_paragraph():
    first = lines(f"One {WIDE}", f"one {WIDE}", "one ends.")
    second = lines(f"Two {WIDE}", f"two {WIDE}", "two ends.", y=652)
    assert md(first + second) == f"One {WIDE} one {WIDE} one ends.\n\nTwo {WIDE} two {WIDE} two ends."


def test_an_indent_begins_a_paragraph():
    first = at(84, 700, f"One {WIDE}") + lines(f"one {WIDE} more", "one ends.", y=687)
    second = at(84, 661, f"Two {WIDE}") + lines(f"two {WIDE} more", "two ends.", y=648)
    assert md(first + second) == f"One {WIDE} one {WIDE} more one ends.\n\nTwo {WIDE} two {WIDE} more two ends."


def test_short_lines_keep_their_breaks():
    address = lines("Ada Lovelace", "12 St James's Square", "London")
    assert md(address) == "Ada Lovelace  \n12 St James's Square  \nLondon"


def test_centred_and_right_aligned_lines():
    centred = at(260, 700, "A short poem") + at(240, 687, "with centred lines in it") + at(270, 674, "ends here")
    assert md(centred).count("  \n") == 2


def test_text_beside_a_picture_is_one_paragraph():
    # Equally long lines in the middle of a page whose text is twice as wide.
    wide = lines(*[f"{k} {WIDE} {WIDE}" for k in ("One", "two", "three", "four", "five", "six")], size=6, step=8)
    slim = lines(*["nnnn mmmm oooo pppp"] * 5, y=640, size=6, step=8)
    assert " ".join(["nnnn mmmm oooo pppp"] * 5) in md(wide + slim)


@pytest.mark.parametrize(
    ("end", "begin", "extra", "result"),
    [
        ("exam-", "ple of it", "", "example of it"),
        ("a well-", "known one", "well-known", "a well-known one"),
        ("a well-", "known one", "", "a wellknown one"),
        ("post-", "treatment of it", "treatment", "post-treatment of it"),
        ("the treat-", "ment of it", "treatment", "the treatment of it"),
        ("state-of-the-", "art thing", "", "state-of-the-art thing"),
        ("Smith-", "Jones said", "", "Smith-Jones said"),
        ("COVID-", "19 is", "", "COVID-19 is"),
        ("pre-", "and postwar", "", "pre- and postwar"),
        ("a dash -", "like this", "", "a dash - like this"),
        ("soft\xad", "ened it", "", "softened it"),
    ],
)
def test_words_split_at_the_end_of_a_line(end, begin, extra, result):
    text = md(lines(f"{WIDE} {end}", f"{begin} {WIDE}", f"and {extra} so on."))
    assert f"{WIDE} {result} {WIDE}" in text


def test_a_text_that_never_splits_words_keeps_its_hyphens():
    got = md(lines(f"{WIDE} high-", f"grade {WIDE}", f"and low-risk {WIDE} low-", f"risk {WIDE}", "ends."))
    assert "high-grade" in got
    assert got.count("low-risk") == 2


def test_columns_are_read_one_after_the_other():
    left = lines(*[f"left {i} has some words in it" for i in range(8)])
    right = lines(*[f"right {i} has some words in it" for i in range(8)], x=320)
    title = at(160, 740, ("B", "A title over both of the columns"), size=18)
    words = md(title + left + right).split()
    assert [w for w in words if w in ("title", "left", "right")] == ["title"] + ["left"] * 8 + ["right"] * 8
    # The same when the file draws both columns line by line.
    mixed = "".join(
        lines(f"left {i} has some words in it", y=700 - 13 * i) + lines(f"right {i} has some words in it", x=320, y=700 - 13 * i)
        for i in range(8)
    )
    assert [w for w in md(mixed).split() if w in ("left", "right")] == ["left"] * 8 + ["right"] * 8


def test_labels_and_values_stay_together():
    pairs = "".join(
        at(72, 700 - 13 * i, k) + at(300, 700 - 13 * i, v)
        for i, (k, v) in enumerate({"Name": "Ada", "Born": "1815", "Died": "1852", "Place": "London"}.items())
    )
    assert md(pairs) == "Name Ada  \nBorn 1815  \nDied 1852  \nPlace London"


def test_order_of_drawing_does_not_matter():
    rows = [at(72, 700, f"First {WIDE}"), at(72, 687, f"second {WIDE}"), at(72, 674, "third.")]
    assert md("".join(rows)) == md("".join(reversed(rows)))


# ---- Headings --------------------------------------------------------------------------------


def body(y: float) -> str:
    return lines(f"Body {WIDE}", f"and {WIDE}", "ends.", y=y)


BODY = f"Body {WIDE} and {WIDE} ends."


def test_headings_by_size():
    text = (
        at(72, 740, ("B", "The title"), size=24)
        + body(700)
        + at(72, 640, "A section", size=16)
        + body(610)
        + at(72, 560, "A section more", size=16)
        + body(530)
    )
    assert md(text) == f"# The title\n\n{BODY}\n\n## A section\n\n{BODY}\n\n## A section more\n\n{BODY}"


def test_a_heading_over_two_lines():
    assert (
        md(lines("A rather long title that", "needs two lines", y=740, size=20, step=24) + body(680))
        == f"# A rather long title that needs two lines\n\n{BODY}"
    )


def test_larger_running_text_is_no_heading():
    lead = lines(*[f"{WIDE}"] * 5, size=13, step=16)
    assert "#" not in md(lead + "".join(body(600 - 50 * i) for i in range(8)))


OUTLINE = {
    "catalog": "/Outlines 50 0 R",
    "more": {
        50: "<</First 51 0 R/Last 51 0 R>>",
        51: "<</Title(Rivers)/Parent 50 0 R/Dest[10 0 R/Fit]/First 52 0 R/Last 53 0 R>>",
        52: "<</Title(Their source)/Parent 51 0 R/Dest[10 0 R/Fit]/Next 53 0 R>>",
        53: "<</Title(2.1 Where they end)/Parent 51 0 R/Dest[10 0 R/Fit]/Prev 52 0 R>>",
    },
}


def test_headings_by_bookmarks():
    # All in the size of the text, so only the bookmarks tell.
    text = (
        at(72, 740, ("B", "1. Rivers"))
        + body(715)
        + at(72, 660, ("B", "THEIR SOURCE"))
        + body(635)
        + at(72, 580, "Where they")
        + at(72, 567, "end")
        + body(540)
    )
    r = read(text, **OUTLINE)
    expect = f"# 1. Rivers\n\n{BODY}\n\n## THEIR SOURCE\n\n{BODY}\n\n## Where they end\n\n{BODY}"
    assert r.to_markdown() == r.pages[0].to_markdown() == expect


def test_bookmarks_prefer_the_larger_line():
    text = at(72, 770, "Rivers", size=9) + at(72, 740, "Rivers", size=14) + body(715)
    assert md(text, **OUTLINE).startswith("Rivers\n\n# Rivers\n\n")


# ---- Lists -----------------------------------------------------------------------------------


@pytest.mark.parametrize("bullet", ["\x95", "-", "\x96", "\xb7"])
def test_bullets(bullet):
    text = at(72, 700, "These:")
    for i, item in enumerate([WIDE, "two", "three"]):
        text += at(72, 680 - 26 * i, bullet) + at(84, 680 - 26 * i, item)
    text += at(84, 667, "goes on here")
    assert md(text) == f"These:\n\n- {WIDE} goes on here\n- two\n- three"


def test_numbers_and_levels():
    text = "".join(
        at(x, 700 - 13 * i, mark) + at(x + 16, 700 - 13 * i, item)
        for i, (x, mark, item) in enumerate(
            [(72, "1.", "one"), (90, "\x95", "inner"), (90, "\x95", "other"), (72, "2.", "two"), (90, "a)", "no list"), (72, "3.", "three")]
        )
    )
    got = md(text)
    assert got.startswith("1. one\n   - inner\n   - other\n2. two")
    assert got.endswith("3. three")


def test_numbers_out_of_order_stay_what_they_are():
    got = md(lines("1. one", "3. three", "7. seven"))
    assert got.startswith("1. one\n\n3\\. three")
    assert shown(got).split() == ["1.", "one", "3.", "three", "7.", "seven"]


def test_a_number_in_a_sentence_is_no_list():
    assert md(lines(f"{WIDE} together in", f"12. That was {WIDE}", "ends.")) == f"{WIDE} together in 12. That was {WIDE} ends."


def test_one_star_is_a_footnote():
    assert md(at(72, 700, "* Member of the board")) == "\\* Member of the board"
    assert md(lines("* one", "* two", "* three")) == "- one\n- two\n- three"


# ---- Emphasis, links, code -------------------------------------------------------------------


def test_bold_and_italic():
    text = at(72, 700, "A ", ("B", "bold part "), "and ", ("I", "italic"), " and ", ("X", "both"), " in one line of text.")
    assert md(text) == "A **bold part** and *italic* and ***both*** in one line of text."


def test_emphasis_goes_on_over_lines():
    text = at(72, 700, f"{WIDE} ", ("B", "very")) + at(72, 687, ("B", "bold"), f" {WIDE}")
    assert md(text) == f"{WIDE} **very bold** {WIDE}"


def test_bold_everywhere_means_nothing():
    assert md(at(72, 700, ("B", f"All of it {WIDE}")) + at(72, 687, ("B", "is bold."))) == f"All of it {WIDE} is bold."


def link(rect: str, uri: str) -> str:
    return f"<</Type/Annot/Subtype/Link/Rect[{rect}]/A<</S/URI/URI({uri})>>>>"


def test_links():
    found = md(
        at(72, 700, "See the home page of it, or not."),
        page="/Annots[" + link("92 695 170 712", "https://example.com/a b_(c)") + link("185 695 220 712", "javascript:alert\\(1\\)") + "]",
    )
    assert found == "See [the home page](https://example.com/a%20b_%28c%29) of it, or not."


def test_a_link_over_two_lines_is_one():
    spots = "/Annots[" + link("400 695 500 712", "http://a.example/") + link("72 682 88 698", "http://a.example/") + "]"
    text = at(72, 700, WIDE, size=10) + at(72, 687, f"end {WIDE}", size=10)
    got = md(text, page=spots)
    assert got.count("](http://a.example/)") == 1
    assert re.search(r"fence end\]", got)


def test_code():
    code = ["def area(x, y):", "    if x < 0:", "        return None", "", "    return x * y  # `done`"]
    text = body(700) + "".join(
        at(72 + 6 * (len(c) - len(c.lstrip())), 640 - 12 * i, ("C", c.lstrip()), size=10) for i, c in enumerate(code) if c
    )
    assert md(text + body(570)) == f"{BODY}\n\n```\n" + "\n".join(code).replace("  #", "  #") + f"\n```\n\n{BODY}"


def test_code_words_in_a_sentence_are_text():
    assert (
        md(at(72, 700, "Call ", ("C", "main()"), " first, and then all of the others in turn."))
        == "Call main() first, and then all of the others in turn."
    )


def test_code_with_a_fence_in_it():
    assert md(body(700) + at(72, 640, ("C", "```"), size=10) + at(72, 628, ("C", "x"), size=10)).endswith("````\n```\nx\n````")


def test_typewriter_text_is_text():
    text = "".join(at(72, 700 - 13 * i, ("C", t)) for i, t in enumerate([WIDE, "goes on."]))
    assert md(text) == f"{WIDE} goes on."


# ---- Tables ----------------------------------------------------------------------------------


def test_tables():
    grid = "".join(f"72 {y} m 372 {y} l S " for y in (700, 680, 660, 634)) + "".join(f"{x} 634 m {x} 700 l S " for x in (72, 172, 372))
    cells = (
        at(76, 686, ("B", "Name"))
        + at(176, 686, ("B", "Note"))
        + at(76, 666, "a|b")
        + at(76, 648, "Ada")
        + at(176, 648, "first line")
        + at(176, 637, "and *more*")
    )
    table = "| **Name** | **Note** |\n| --- | --- |\n| a\\|b | |\n| Ada | first line and \\*more\\* |"
    before, after = body(760), body(600)
    assert md(before + grid + cells + after) == f"{BODY}\n\n{table}\n\n{BODY}"


# ---- Headers, footers, pages -----------------------------------------------------------------


def numbered(n: int, number=str) -> list[str]:
    return [at(72, 760, "Annual Report") + at(480, 760, f"Page {number(i + 1)}") + body(640) + at(300, 30, number(i + 1)) for i in range(n)]


@pytest.mark.parametrize("n", [2, 3, 8])
def test_headers_and_footers(n):
    assert md(*numbered(n), headers=False) == "\n\n".join([BODY] * n)
    assert md(*numbered(n)).count("Annual Report") == n


def test_roman_page_numbers():
    roman = ["", "i", "ii", "iii", "iv", "v", "vi"]
    assert md(*numbered(6, lambda i: roman[i]), headers=False) == "\n\n".join([BODY] * 6)


def test_one_page_has_no_repeated_header():
    assert md(*numbered(1), headers=False) == md(*numbered(1))


def test_numbers_that_do_not_count_with_the_pages_stay():
    docs = [body(700) + at(72, 40, f"Total {v}") for v in (17, 4, 230, 11, 58)]
    got = md(*docs, headers=False)
    assert all(f"Total {v}" in got for v in (17, 4, 230, 11, 58))


def test_lines_that_repeat_in_the_middle_of_the_page_stay():
    assert md(*[body(700) + at(72, 400, "Sign here")] * 5, headers=False).count("Sign here") == 5


def test_sentences_go_on_over_the_page_end():
    first = lines(f"First {WIDE}", f"and {WIDE} that")
    assert md(first, lines("goes on here.")) == f"First {WIDE} and {WIDE} that goes on here."
    assert md(first, lines("New one.")) == f"First {WIDE} and {WIDE} that\n\nNew one."


def test_rotated_pages_and_notes():
    turned = f"0 1 -1 0 300 100 cm {lines(f'First {WIDE}', 'ends.', x=0, y=0)}"
    assert md(turned) == f"First {WIDE} ends."
    assert md(body(700) + f"q 0 1 -1 0 30 300 cm {at(0, 0, 'In the margin')} Q") == f"{BODY}\n\nIn the margin"


# ---- Escaping --------------------------------------------------------------------------------

SPECIAL = [
    "# no heading", "#", "###### six", "C #", "+ plus", "- minus", "-", "--- ---", "===", "> quote", "1. one", "1)", "12) twelve", "* star", "a * b * c",
    "*em* **strong**", "_under_ __score__", "snake_case_name _x", "`code` ``x``", "[link](http://a.b)", "[ref]: http://a.b", "![image](x)", "<b>bold</b>", "<!-- x -->",
    "a < b > c", "&amp; &#65; &copy", "back\\slash \\* end\\", "~~gone~~ ~x~", "| a | b |", "| --- | --- |", ":--- | ---:", "http://a.b/c_d_e", "3 * 4 = 12", "    four", "a\\", "<http://a.b>",
    "$x_1$ $$y$$", "[x] done", "[^1]: note", "***", "* * *", "```", "~~~",
]  # fmt: skip


@pytest.mark.parametrize("text", SPECIAL)
def test_nothing_in_the_text_turns_into_formatting(text):
    for content in (at(72, 700, text), lines("before", text, "after"), body(700) + at(72, 630, text, size=20) + body(600)):
        got = md(content)
        bullet = text[:2] in ("- ", "* ")
        plain = shown(got)
        if bullet:
            plain = re.sub(r"(?m)^[-*](?= )", text[0], plain)
        for part in text.split():
            assert part in plain.split(), (got, plain)


# ---- The rest --------------------------------------------------------------------------------


def test_empty_documents():
    assert md("") == PdfWriter().to_markdown() == read("").pages[0].to_markdown() == ""


def test_reader_writer_and_page_agree():
    r = read(body(700))
    assert r.to_markdown() == r.pages[0].to_markdown() == PdfWriter(clone_from=r).to_markdown() == BODY


def test_changes_show():
    w = PdfWriter(clone_from=read(at(72, 740, "Rivers"), body(700), **OUTLINE))
    assert w.pages[0].to_markdown() == "# Rivers"
    w.get_outline_root().empty_tree()
    assert w.pages[0].to_markdown() == "Rivers"


def test_locked_files():
    w = PdfWriter(clone_from=read(body(700)))
    w.encrypt("secret")
    r = PdfReader(w.to_bytes())
    with pytest.raises(errors.FileNotDecryptedError):
        r.to_markdown()
    r.decrypt("secret")
    assert r.to_markdown() == BODY


@pytest.mark.parametrize("big", ["1e300", "-1e38", "99999999999999999999", "0.0000001"])
def test_numbers_beyond_any_page(big):
    text = f"BT /F {big} Tf 1 0 0 1 {big} {big} Tm (far) Tj ET {big} 0 m {big} {big} l S 0 0 {big} {big} re f " + body(700)
    data = pages(text, page=FONTS + f"/Annots[{link(f'0 0 {big} {big}', 'http://a.b')}]")
    p = PdfReader(data).pages[0]
    assert "Body" in p.to_markdown()
    p.find_tables()
    p.find_tables(lines=False)


def test_command_line(tmp_path, capsys):
    path = tmp_path / "a.pdf"
    path.write_bytes(pages(*numbered(3), page=FONTS))
    assert main(["markdown", str(path)]) == 0
    assert capsys.readouterr().out.count("Annual Report") == 3
    assert main(["markdown", str(path), "--no-headers", "-p", "1-2"]) == 0
    assert capsys.readouterr().out == f"{BODY}\n\n{BODY}\n"


def test_a_form_drawn_twice_is_there_twice():
    form = obj(
        at(0, 0, "Twice").encode(), Type="/XObject", Subtype="/Form", BBox="[0 0 100 20]", Resources=FONTS.removeprefix("/Resources")
    )
    objects = {
        1: "<</Type/Catalog/Pages 2 0 R>>", 2: "<</Type/Pages/Count 1/Kids[3 0 R]/MediaBox[0 0 612 792]>>",
        3: "<</Type/Page/Parent 2 0 R/Contents 4 0 R/Resources<</XObject<</X 5 0 R>>>>>>",
        4: obj(b"q 1 0 0 1 72 700 cm /X Do Q q 1 0 0 1 72 600 cm /X Do Q"), 5: form,
    }  # fmt: skip
    assert PdfReader(build(objects)).to_markdown().split() == ["Twice", "Twice"]


def test_a_real_report():
    got = PdfReader(CORPUS / "GeoBase_NHNC1_Data_Model_UML_EN.pdf").to_markdown(headers=False)
    assert got.startswith("# National Hydro Network, Canada, Level 1 Data Model\n\n# Edition 1.0\n")
    assert "\n| **Date** | **Version** | **Description** |\n| --- | --- | --- |\n| September 2002 | Draft 01 | First draft" in got
    assert "\n### 1 Overview\n\nThe data model can (and must) extend beyond the smallest common denominator" in got
    assert "[geoginfo@RNCan.gc.ca](mailto:geoginfo@RNCan.gc.ca)" in got
    assert not re.search(r"(?m)^GeoBase® [ivx\d]+$", got)
