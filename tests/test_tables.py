"""Tables with known cells, and those of the sample files compared with pdfplumber."""

from __future__ import annotations

import logging
import re

import pytest

import bpypdf
from bpypdf import PdfReader, Table
from conftest import CORPUS
from samples import line, pages


def grid(xs: list[float], ys: list[float]) -> str:
    """Lines all the way through, at these places."""
    return "".join(f"{x} {ys[0]} m {x} {ys[-1]} l S " for x in xs) + "".join(f"{xs[0]} {y} m {xs[-1]} {y} l S " for y in ys)


def find(content: str, lines: bool = True, **options) -> list[Table]:
    return PdfReader(pages(content, **options)).pages[0].find_tables(lines=lines)


XS, YS = [72, 172, 272, 372], [700, 680, 660, 640]
TEXTS = [["Name", "Year", ""], ["Ada", "1815", "first"], ["Alan", "1912", "second"]]


def fill(texts: list[list[str]] = TEXTS) -> str:
    return "".join(line(t, XS[c] + 4, YS[r] - 14, 10) for r, row in enumerate(texts) for c, t in enumerate(row) if t)


def boxes(draw: str) -> str:
    """Each cell drawn on its own."""
    return "".join(draw.format(x=x, y=y) for x in XS[:3] for y in YS[1:])


DRAWN = {
    "lines": grid(XS, YS),
    "thin boxes": "".join(f"{x} 640 .5 60 re f " for x in XS) + "".join(f"72 {y} 300 .5 re f " for y in YS),
    "cells as boxes": boxes("{x} {y} 100 20 re S "),
    "filled cells": boxes(".9 g {x} {y} 100 20 re f 0 g "),
    "filled and stroked": boxes(".9 g {x} {y} 100 20 re B 0 g "),
    "cells as paths": boxes("{x} {y} m {x} {y} l {x} {y} 100 20 re s "),
    "broken lines": "".join(f"{x + k * 20} {y} m {x + k * 20 + 20} {y} l S " for y in YS for x in XS[:3] for k in range(5))
    + "".join(f"{x} {y} m {x} {y + 20} l S " for x in XS for y in YS[1:]),
    "scaled": "q 100 0 0 20 72 640 cm .01 w " + grid([0, 1, 2, 3], [3, 2, 1, 0]) + "Q ",
    "not quite meeting": "".join(f"{x} 641.5 m {x} 698.5 l S " for x in XS) + "".join(f"73.5 {y} m 370.5 {y} l S " for y in YS),
}


@pytest.mark.parametrize("how", DRAWN)
def test_ways_to_draw_a_table(how):
    (table,) = find(DRAWN[how] + fill())
    assert table.rows == TEXTS
    assert table.bbox == pytest.approx((72, 640, 372, 700), abs=2)
    assert len(table.cells) == 9
    assert table.to_markdown() == "| Name | Year | |\n| --- | --- | --- |\n| Ada | 1815 | first |\n| Alan | 1912 | second |"


def test_cells_know_their_place():
    (table,) = find(grid(XS, YS) + fill())
    cell = table.cells[4]
    assert (cell.text, cell.row, cell.column, cell.rows, cell.columns, cell.bbox) == ("1815", 1, 1, 1, 1, (172, 660, 272, 680))


def test_merged_cells():
    # The first row is one cell, and the first column of the rest is one too.
    draw = "72 640 300 60 re S 72 680 m 372 680 l S 172 640 m 172 680 l S 272 640 m 272 680 l S 172 660 m 372 660 l S "
    (table,) = find(draw + line("Title", 76, 686) + line("Both", 76, 655) + line("a", 176, 666) + line("b", 276, 666) + line("c", 176, 646))
    assert table.rows == [["Title", "", ""], ["Both", "a", "b"], ["", "c", ""]]
    assert [(c.text, c.row, c.column, c.rows, c.columns) for c in table.cells] == [
        ("Title", 0, 0, 1, 3), ("Both", 1, 0, 2, 1), ("a", 1, 1, 1, 1), ("b", 1, 2, 1, 1), ("c", 2, 1, 1, 1), ("", 2, 2, 1, 1),
    ]  # fmt: skip
    assert table.to_markdown() == "| Title | | |\n| --- | --- | --- |\n| Both | a | b |\n| | c | |"


def test_cells_with_several_lines():
    (table,) = find(
        grid([72, 272, 372], [700, 660, 640])
        + line("first line", 76, 686, 10)
        + line("and the next", 76, 674, 10)
        + line("x", 276, 686, 10)
    )
    assert table.rows == [["first line\nand the next", "x"], ["", ""]]
    assert table.to_markdown().startswith("| first line and the next | x |\n")


def test_two_tables_from_top_to_bottom():
    low = grid([72, 172, 272], [400, 380, 360]) + line("low", 76, 386)
    high = grid([72, 172, 272], [700, 680, 660]) + line("high", 76, 686)
    beside = grid([320, 420, 520], [700, 680, 660]) + line("beside", 324, 686)
    assert [t.rows[0][0] for t in find(low + beside + high)] in (["high", "beside", "low"], ["beside", "high", "low"])


def test_a_frame_around_a_table_is_no_cell():
    (table,) = find("30 600 500 150 re S " + grid(XS, YS) + fill())
    assert table.rows == TEXTS


def test_coloured_words_in_a_cell_are_no_cells():
    (table,) = find(grid(XS, YS) + "1 1 0 rg 180 664 20 10 re f 0 g " + fill())
    assert table.rows == TEXTS


@pytest.mark.parametrize("turn", [90, 180, 270])
def test_turned_tables(turn):
    matrix = {90: "0 1 -1 0 700 0", 180: "-1 0 0 -1 600 800", 270: "0 -1 1 0 -100 600"}[turn]
    (table,) = find(f"{matrix} cm " + grid(XS, YS) + fill())
    assert table.rows == TEXTS
    x0, y0, x1, y1 = table.bbox
    assert (round(x1 - x0), round(y1 - y0)) == ((300, 60) if turn == 180 else (60, 300))
    a, b, c, d, e, f = map(float, matrix.split())
    corners = [(a * x + c * y + e, b * x + d * y + f) for x, y in ((72, 640), (372, 700))]
    assert table.bbox == pytest.approx((*map(min, *corners), *map(max, *corners)), abs=0.01)
    first = table.cells[0].bbox
    corners = [(a * x + c * y + e, b * x + d * y + f) for x, y in ((72, 680), (172, 700))]
    assert first == pytest.approx((*map(min, *corners), *map(max, *corners)), abs=0.01)


@pytest.mark.parametrize(
    "content",
    [
        "",
        line("Just text"),
        "72 600 200 100 re S",
        "72 600 m 300 600 l S",
        "72 600 m 300 650 l S 80 600 m 90 700 l S",
        "0 0 m 50 50 100 50 100 100 c b",
    ],
)
def test_pages_without_tables(content):
    assert find(content) == find(content, lines=False) == []


def test_lines_that_are_not_drawn_do_not_count():
    assert find(grid(XS, YS).replace(" S ", " n ") + fill()) == []


def test_without_lines():
    page = line("Some text before the table that goes over all of it.", 72, 740) + fill() + line("And after it.", 72, 600)
    assert find(page) == []
    (table,) = find(page, lines=False)
    assert table.rows == [["Name", "Year", ""], *TEXTS[1:]]
    assert table.to_markdown().startswith("| Name | Year | |\n")


def test_columns_of_text_are_no_table():
    words = "every line of this column has words"
    text = "".join(line(words, x, 700 - 12 * i, 10) for x in (72, 320) for i in range(20))
    assert find(text, lines=False) == []


def test_tables_are_values():
    a, b = (find(grid(XS, YS) + fill())[0] for _ in range(2))
    assert a == b
    assert repr(a).startswith("Table(bbox=(72.0, 640.0, 372.0, 700.0), rows=[['Name', 'Year', ''],")
    assert bpypdf.Table is type(a)
    assert bpypdf.TableCell is type(a.cells[0])


@pytest.mark.parametrize(
    ("name", "page"),
    [("GeoBase_NHNC1_Data_Model_UML_EN.pdf", 2), ("SF424_page2.pdf", 0), ("example.pdf", 0), ("issue-914-xmp-data.pdf", 0), ("libreoffice-form.pdf", 0), ("Sample_Td-matrix.pdf", 0)],
)  # fmt: skip
def test_the_same_cells_as_pdfplumber(name, page):
    pdfplumber = pytest.importorskip("pdfplumber")
    logging.getLogger("pdfminer").setLevel(logging.ERROR)
    ours = [c for t in PdfReader(CORPUS / name).pages[page].find_tables() for c in t.cells]
    with pdfplumber.open(CORPUS / name) as pdf:
        p = pdf.pages[page]
        theirs = {}
        for table in p.find_tables():
            if len(table.cells) > 1:
                for x0, top, x1, bottom in table.cells:
                    theirs[x0, p.height - bottom, x1, p.height - top] = p.crop((x0, top, x1, bottom)).extract_text()
    found = same = 0
    for box, text in theirs.items():
        mine = [c for c in ours if c.bbox == pytest.approx(box, abs=3)]
        found += len(mine) == 1
        same += bool(mine) and sorted(re.sub(r"\s", "", mine[0].text)) == sorted(re.sub(r"\s", "", text))
    # pdfplumber cannot read flags, and takes one word of SF424 for a cell.
    assert found >= len(theirs) - 1
    assert same >= len(theirs) * 0.8
    assert len(ours) <= len(theirs) + 1
