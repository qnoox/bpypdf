# bpypdf 0.2: requirements

**Status:** decided, being built as 0.2.0 · **Builds on:** [PRD.md](PRD.md) · **Issues:** #2 to #12

## 1. Goal

bpypdf should be the package people reach for first when they work with PDFs in Python. Three things decide that:

1. **It installs.** On PyPI, on Linux, Mac and Windows.
2. **It fits.** Code written for pypdf runs after changing the import, or says clearly why not.
3. **It does more.** Markdown, redaction and tables are what people ask for most, and pypdf has none of them.

## 2. Scope

| # | Requirement | Issue | Done when |
|---|---|:-:|---|
| N1 | Blood 0.0.30 | | All suites pass; text of the sample files is unchanged; not slower |
| N2 | `extract_text()` supports pypdf's options | #2 | `orientations`, `space_width` and the `layout_mode_*` options have the effect they have in pypdf; a name nobody knows gives a warning |
| N3 | `get_data()` on fax images gives a TIFF | #3 | Pillow opens every CCITT image in the samples |
| N4 | `/Encrypt` is readable on a locked file | #4 | Same dictionary as pypdf |
| N5 | The small missing pypdf names | #5 | Each is compared with pypdf in a test |
| N6 | Visitor functions, replacing images, `xmp_metadata` | #5 | Each is compared with pypdf on the samples |
| N7 | Packages for Linux ARM, Mac and Windows | #6 | The full test suite passes on each, on GitHub's machines |
| N8 | Release by itself, after approval | | A new version number on `main` builds, tests, waits for a yes, then publishes |
| N9 | Faster | | `bench/bench.py` is better on opening files and on AES, and nowhere worse |
| N10 | Markdown | #9 | Section 3 |
| N11 | Redaction | #10 | Section 4 |
| N12 | Tables | #11 | Section 5 |

**Not now:** signatures (#12), rendering, OCR, JBIG2, incremental writing, conda-forge (#7, after PyPI).

## 3. Markdown

```python
page.to_markdown()
reader.to_markdown()  # all pages
reader.to_markdown(headers=False)  # without headers, footers and page numbers that repeat
```
```sh
bpypdf markdown report.pdf
```

- **Headings** come from the bookmarks when they match, otherwise from the font size compared with the body text.
- **Paragraphs** are joined over line breaks, and a word split by a hyphen at the end of a line is put together again.
- **Lists, bold, italic and links** are kept. Characters that mean something in Markdown are escaped.
- **Columns** are read one after the other.
- **Short lines** that are meant to be short, as in an address, keep their line breaks.
- **Code:** whole lines in a fixed-width font become a code block with their indentation.
- **Tables** with drawn lines become Markdown tables. Lines within a cell are joined with a space. Other tables are plain lines.
- **Page ends** leave no mark. A sentence that runs over one is joined when nothing stands in between.
- **Images** are left out. `page.images` gives them.

**Tests.** PDFs made in the test from known text, compared exactly. The sample files: every word of `extract_text()` is in the
Markdown, in the same number. A Markdown parser reads the result back, so nothing in the text turns into formatting.

**Not promised:** scanned pages (there is no text to read) and formulas.

## 4. Redaction

```python
writer = PdfWriter(clone_from="letter.pdf")
writer.redact("Ada Lovelace")  # everywhere in the file
writer.pages[0].redact([(72, 700, 200, 715)])  # areas of a page
```

A mistake here leaks secrets, so this has the strictest rules:

- **The characters are removed** from the page's content. The rest of the line stays where it was. A box is drawn over the place.
- **Everything else that can hold the words** is covered: reused page parts, form fields, annotations, bookmarks, metadata, page labels.
- **No old versions.** bpypdf always writes a new file, so earlier revisions inside the PDF are gone.
- **It checks itself.** After redacting, it searches the whole result for the words again.
- **It fails when it is not sure.** Text in a font that cannot be decoded, or an attachment, cannot be searched, so it raises `RedactionError`
  and names the reason. The document stays as it was. `unreadable="keep"` goes on without checking such text.
- **It says what it cannot do.** It does not read pictures, and does not find words that run over a page break. The box shows how wide the word
  was, so a guess is possible. Redacting an area does not change bookmarks or metadata.
- **On the command line:** `bpypdf redact letter.pdf "Ada Lovelace" -o redacted.pdf`. It exits with 1 when nothing was found.

**Tests.** After each redaction: bpypdf, pypdf and PDFium all fail to find the words; they are not in any decoded stream or string of the
file; outside the box, the page looks the same in PDFium, apart from rounding. Text split over several commands, kerned, rotated, in reused parts and in
each kind of font. Then a fuzz run that redacts random words in the sample files.

## 5. Tables

```python
for table in page.find_tables():
    table.rows  # list of lists of text
    table.bbox
    table.to_markdown()
```

1. **Drawn tables:** lines and filled boxes on the page form a grid. Merged cells are supported.
2. **Tables without lines:** found by how the words line up. This is guesswork, so it is off unless asked for: `find_tables(lines=False)`.

**Tests.** Tables made in the test with known cells, compared exactly. Against pdfplumber on the sample files that have ruled tables.

## 6. Rules for all of it

- Parsing stays in Blood, in `core`, without any rights to files or network. Every walk has a limit.
- Nothing that works today changes, except the bugs above. The whole suite runs for every step, and the text of the sample files is compared with the release before.
- Every new part is fuzzed before it ships, and has an example in the README that the tests run.

## 7. Decisions

| # | Question | Decided |
|---|---|---|
| D1 | One big release or several? | One: 0.2.0 |
| D2 | Markdown: headers, footers and page numbers that repeat? | The caller chooses. They are kept unless `headers=False` |
| D3 | Redaction: an image under the area? | Black out that part of the picture. If it cannot be decoded, raise an error |
| D4 | Redaction: files attached to the PDF? | Raise an error unless the caller passes `attachments="remove"` or `"keep"` |
| D5 | Redaction: what is left in place of the words? | A black box, with an option for another colour or none |
| D6 | Tables: what does a cell without text give? | An empty string |
| D7 | Options of `extract_text()` that are not supported? | Support them |
| D8 | Spaces and line breaks that differ from pypdf (#8)? | Change them only where pypdf is closer to what the page shows |
| D9 | Markdown: what shows where a page ends? | Nothing |
| D10 | Markdown: lines that are short on purpose? | Keep the line breaks |
| D11 | Markdown: a table cell with several lines? | Join them with a space |
| D12 | Markdown: text in a fixed-width font? | Whole lines become a code block |
