# Changes

Numbers like #10 are [issues](https://github.com/qnoox/bpypdf/issues).

## 0.2.0

**New**

- **Markdown.** `page.to_markdown()`, `reader.to_markdown()` and `bpypdf markdown` give headings, paragraphs, lists, code, tables,
  emphasis and links, and read columns in order. `headers=False` leaves out headers, footers and page numbers that repeat (#9).
- **Redaction.** `writer.redact("name")`, `page.redact(areas)` and `bpypdf redact` take out characters, shapes, annotations and the pixels
  of pictures, and then check that nothing is left. What cannot be checked raises `RedactionError` (#10).
- **Tables.** `page.find_tables()` gives the cells of tables with their places (#11).
- **Packages for Linux on ARM, macOS 15 or newer on Apple silicon and Intel, and 64-bit Windows**, next to the one for 64-bit Linux (#6).
- From pypdf: visitor functions, `xmp_metadata` with all its fields, `image.replace()`, and smaller names that were missing (#5).

**Better**

- `extract_text()` supports pypdf's `orientations`, `space_width` and `layout_mode_*` options. An option nobody knows gives a warning
  instead of silence (#2).
- `get_data()` on a fax image gives a TIFF that programs can open (#3).
- `/Encrypt` can be read while a file is locked (#4).
- Opening files is about 10% faster, and AES 11%.

**Fixed**

- Letters with accents came out wrong from TrueType fonts that do not say what their codes mean: `dØcembre` instead of `décembre`.
- Saving a file whose page tree is missing.

## 0.1.0

The first release: reading, merging, text, search, forms, images, encryption, `audit()`, `sanitize()` and the command line tool, for
64-bit Linux.
