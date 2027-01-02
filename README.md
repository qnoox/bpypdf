<h1><img alt="bpypdf" src="https://raw.githubusercontent.com/qnoox/bpypdf/main/docs/banner.png"></h1>

**Read, change, search and clean PDF files from Python.** The API you know from
[pypdf](https://github.com/py-pdf/pypdf), on an engine written from scratch in
[Blood](https://github.com/anomalyco/blood).

```diff
- from pypdf import PdfReader, PdfWriter
+ from bpypdf import PdfReader, PdfWriter
```

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/qnoox/bpypdf/main/docs/speed-dark.svg">
  <img alt="Bar chart of how many times faster bpypdf is than pypdf. The numbers are in the table under Speed." src="https://raw.githubusercontent.com/qnoox/bpypdf/main/docs/speed-light.svg" width="720">
</picture>

- **Faster.** Text comes out tens of times faster, and threads help because the engine runs without the GIL.
- **More useful.** Markdown, tables, redaction, word positions, search, `audit()`, `sanitize()`, form filling by name and a command line tool.
- **Cleaner.** No runtime dependencies. One small binary for every Python version, fully typed.
- **Safer.** The parser has no way to open a file, use the network or start a process: the compiler refuses to build
  it if it tries.

> [!WARNING]
> This is version 0.2, and Blood itself is pre-alpha. Read [Security](#security) before you rely on it.

## Install

```sh
pip install bpypdf
```

It needs Python 3.10 or newer, and nothing else. There are ready-built packages for

- **Linux** on Intel, AMD and ARM, with glibc 2.34 or newer, which Ubuntu 22.04, Debian 12 and RHEL 9 have,
- **macOS** 15 or newer, on Apple silicon and Intel,
- **Windows** 10 or 11, 64-bit.

<details>
<summary><b>Build it yourself</b>, for the newest code or another system</summary>

<br>

This needs [Blood](https://github.com/anomalyco/blood) 0.0.30, the compiler, and takes about a minute:

```sh
curl -fsSLO https://raw.githubusercontent.com/anomalyco/blood/v0.0.30/tools/install/install.sh
sh install.sh --version 0.0.30

pip install git+https://github.com/qnoox/bpypdf
```

Blood runs on Linux and on Macs with Apple silicon. Its support for Windows is experimental, and needs LLVM and Visual Studio's C++ tools.

</details>

## Use it

### Get text

```python
from bpypdf import PdfReader

reader = PdfReader("report.pdf")
print(len(reader.pages), reader.metadata.title)
print(reader.pages[0].extract_text())

# Every page at once, on all cores
pages = reader.extract_text()

# Columns stay where they are on the page
print(reader.pages[0].extract_text(extraction_mode="layout"))
```

### Get Markdown and tables

```python
import csv

from bpypdf import PdfReader

reader = PdfReader("report.pdf")
with open("report.md", "w", encoding="utf-8") as f:
    f.write(reader.to_markdown(headers=False))  # without repeated headers, footers and page numbers

for page in reader.pages:
    for table in page.find_tables():
        with open("table.csv", "w", newline="") as f:
            csv.writer(f).writerows(table.rows)
```

Headings, paragraphs, lists, tables, code, bold, italic and links are kept, and columns are read one after the other. It works from how the
page looks, so check the result when it matters. Scanned pages have no text to read. Tables are found by the lines drawn around them;
`find_tables(lines=False)` guesses those without.

### Find words and where they are

```python
from bpypdf import PdfReader, PdfWriter
from bpypdf.annotations import Highlight

reader = PdfReader("report.pdf")
for word in reader.pages[0].extract_words():
    print(word.text, word.rect, word.size, word.font)

# Search ignores case and works across line breaks
writer = PdfWriter(clone_from=reader)
for hit in reader.search("total revenue"):
    for x0, y0, x1, y1 in hit.rects:
        corners = [x0, y1, x1, y1, x0, y0, x1, y0]
        writer.add_annotation(hit.page_number, Highlight(rect=(x0, y0, x1, y1), quad_points=corners))
writer.write("highlighted.pdf")
```

### Accept files from strangers

```python
from bpypdf import PdfReader, PdfWriter

for finding in PdfReader("upload.pdf").audit():
    print(finding.severity, finding.kind, finding.detail)  # high javascript app.alert(1)

writer = PdfWriter(clone_from="upload.pdf")
removed = writer.sanitize()  # scripts, launch actions, risky links, attachments, multimedia
writer.write("clean.pdf")
```

Ordinary web links stay, and links such as `javascript:`, `file:` or `\\server\share` go. `sanitize(links=True, metadata=True)` takes out
web links and metadata too.

### Redact

```python
from bpypdf import PdfWriter

writer = PdfWriter(clone_from="letter.pdf")
writer.redact("Ada Lovelace")  # everywhere in the file
writer.pages[0].redact([(72, 700, 200, 715)])  # an area of a page
writer.write("redacted.pdf")
```

The characters are taken out of the file, not just covered. The words also go from annotations, form fields, bookmarks, metadata and the
pixels of a scan under them. After that, bpypdf searches the whole document again. If it cannot be sure, because of an attachment or text it
cannot read, it raises `RedactionError` and changes nothing.

Pictures are not read, so a word that is only in a photo stays. So does a word that runs over a page break. The box shows how wide the word was.

### Merge, split, stamp

```python
from bpypdf import PdfReader, PdfWriter, Transformation

writer = PdfWriter()
writer.append("cover.pdf", outline_item="Cover")
writer.append("report.pdf", pages="1:")  # everything after the first page

stamp = PdfReader("stamp.pdf").pages[0]
for page in writer.pages:
    page.merge_transformed_page(stamp, Transformation().scale(0.5).translate(300, 40))

writer.add_metadata({"/Title": "Annual report"})
writer.compress_identical_objects()
writer.write("book.pdf", compact=True)
```

### Fill in forms

```python
from bpypdf import PdfReader, PdfWriter

print(PdfReader("form.pdf").get_form_text_fields())

writer = PdfWriter(clone_from="form.pdf")
writer.fill({"name": "Ada Lovelace", "agree": True}, flatten=True)  # flatten: nobody can change it
writer.write("filled.pdf")
```

### Encrypt

```python
from bpypdf import PdfReader, PdfWriter

writer = PdfWriter(clone_from="report.pdf")
writer.encrypt("open sesame")  # AES-256
writer.write("locked.pdf")

reader = PdfReader("locked.pdf", password="open sesame")
```

### Save images

```python
from pathlib import Path

from bpypdf import PdfReader

for page in PdfReader("report.pdf").pages:
    for image in page.images:  # JPEG as it is, pixels as PNG; the names are safe to use
        Path(f"{page.page_number}-{image.name}").write_bytes(image.data)
```

### In the shell

```sh
bpypdf info report.pdf
bpypdf text report.pdf --pages 1-3,last --layout
bpypdf markdown report.pdf --no-headers
bpypdf search report.pdf "total revenue"
bpypdf merge cover.pdf "report.pdf[2-]" -o book.pdf --bookmarks
bpypdf split report.pdf -o parts --every 2
bpypdf encrypt report.pdf -o locked.pdf --user-password secret
bpypdf decrypt locked.pdf -o open.pdf --password secret
bpypdf sanitize upload.pdf -o clean.pdf
bpypdf audit clean.pdf
bpypdf redact letter.pdf "Ada Lovelace" -o redacted.pdf
bpypdf images report.pdf -o pictures
```

`audit` exits with 1 when it finds something, so it can guard a script. Pages count from 1 here, as people do. Write `-` instead of a
password to be asked for it: what you type in a command can end up in your shell history.

## Speed

<!-- bench -->
| Task | pypdf | bpypdf | Faster by |
|---|--:|--:|--:|
| Open 53 files and count pages | 159.8 ms | 36.5 ms | **4x** |
| Text of 53 files | 5,607.4 ms | 121.0 ms | **46x** |
| Text of a 19-page manual | 360.1 ms | 5.8 ms | **62x** |
| Text of the manual, in parallel | 363.5 ms | 3.4 ms | **106x** |
| Merge 10 documents and save | 93.7 ms | 5.3 ms | **18x** |
| Stamp 19 pages and save | 166.6 ms | 4.9 ms | **34x** |
| Encrypt with AES-256 and reopen | 92.3 ms | 27.5 ms | **3x** |
<!-- /bench -->

Measured on an Intel Xeon at 2.8 GHz with 4 cores, Python 3.13 and pypdf 7.4.2, on pypdf's own sample files. Lower is better
in the two middle columns. Run it yourself:

```sh
python tools/get_corpus.py
python bench/bench.py
```

Opening is not faster for every file. bpypdf reads all objects at once, where pypdf reads them when they are needed. For one sample,
`fontsampler.pdf` with 3 MB of fonts, opening takes 4.5 ms instead of 0.5 ms.

## Coming from pypdf

| | pypdf 7.4 | bpypdf |
|---|:-:|:-:|
| Read damaged files, merge, split, rotate, scale, stamp | ✓ | ✓ |
| Outlines, page labels, destinations, attachments, annotations | ✓ | ✓ |
| Fill in and flatten forms | ✓ | ✓ |
| Raw objects, such as `page["/Resources"]["/Font"]` | ✓ | ✓ |
| Visitor functions, parsed XMP, replacing images | ✓ | ✓ |
| Word positions and search | | ✓ |
| `audit()` and `sanitize()` | | ✓ |
| Redaction of words and areas | | ✓ |
| Markdown, and tables with their cells | | ✓ |
| Text of all pages in parallel | | ✓ |
| Images without Pillow | | ✓ |
| Command line tool | | ✓ |
| AES without another package | | ✓ |
| Incremental writing (`incremental=True`) | ✓ | |
| Decoding JBIG2 images | ✓ | |
| Runs wherever Python runs | ✓ | |

**What behaves differently**

- `encrypt()` uses AES-256. Writing RC4 is refused, because it is broken. Reading it works.
- Extracted text has one space between words and no blank lines, where pypdf often has several. Compare `text.split()` instead of whole
  texts: on 255 pages of pypdf's samples, 99.3% of the words are the same.
- `reader.xmp` gives the XMP packet as bytes, for the XML parser of your choice.
- Files with extreme sizes raise `LimitReachedError`. One stream can decode to 256 MB at most.

pypdf is mature, runs anywhere and has years of real files behind it. If you need any of that more than speed, use pypdf.

## Security

```
 your code
    │
 bpypdf/*.py     opens files, gets random bytes from the system, parses nothing
    │ ctypes
 cabi/           may start threads, nothing else
    │
 core/           caps: []   no files, no network, no processes, no clock
```

- **Bounds are checked.** An error in the engine becomes a `BloodTrapError` for that document, not a crash of your program.
- **Everything has a limit.** Decompression bombs, reference cycles, deep nesting and false sizes end in an error or a warning.
- **Handles are tokens, not pointers.** Using a closed document raises an error.
- **What a PDF says is not trusted.** It cannot send control codes to your terminal through the command line tool, or put a path in an
  image name.
- **It is tested against damage.** `tools/fuzz.py` breaks files at random and accepts only documented errors.

What this does not give you:

- Blood is pre-alpha, and its ownership checker has known gaps. bpypdf lowers the risk of parsing hostile files. **It is not a sandbox.**
  For files from strangers, use a separate process with limits too.
- `sanitize()` removes the active content it knows. A font or image that attacks a bug in someone's PDF viewer stays in the file.
- Attachment names come from the PDF as they are. Do not use them as paths.
- The AES, RC4, MD5 and SHA-2 code passes published test vectors, but nobody has audited it. AES uses lookup tables, so it is not
  constant-time: do not use it where others can measure your timing.
- Redaction finds text. Look at the result yourself before you send it, above all when the file has photos or scans.

Found a hole? Please report it [in private](https://github.com/qnoox/bpypdf/blob/main/SECURITY.md).

## Develop

```sh
pip install -e ".[dev]"        # also builds the engine
python tools/get_corpus.py     # pypdf's sample files, checked against known digests

blood check && blood test core                  # the engine
python -m pytest -n auto --dist loadgroup       # everything else
python tools/fuzz.py 60                         # a minute of damaged files
ruff check . && ruff format --check . && mypy
```

After changing Blood code, run `python tools/build.py`. [CHANGELOG.md](https://github.com/qnoox/bpypdf/blob/main/CHANGELOG.md) says what
is new, [docs/RELEASE.md](https://github.com/qnoox/bpypdf/blob/main/docs/RELEASE.md) how a release works, and
[docs/PRD.md](https://github.com/qnoox/bpypdf/blob/main/docs/PRD.md) has the requirements, the design decisions and the test plan.

Bug reports and pull requests are welcome. A PDF that shows the problem helps most, but everyone can see it: leave out anything private.

| Folder | |
|---|---|
| `core/` | The engine: parsing, repair, filters, cryptography, fonts, text, forms, writing |
| `cabi/` | The C functions that Python calls |
| `python/bpypdf/` | The Python package |
| `tests/` | API tests, comparison with pypdf, rendering with PDFium, hostile input |

## Licence

[BSD 3-Clause](https://github.com/qnoox/bpypdf/blob/main/LICENSE), like pypdf. [THIRD_PARTY.md](https://github.com/qnoox/bpypdf/blob/main/THIRD_PARTY.md) lists what comes from others. bpypdf is a separate project and is not
endorsed by the pypdf authors.
