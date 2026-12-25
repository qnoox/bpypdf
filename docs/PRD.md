# bpypdf: product requirements

**Status:** v0.1 · **Reference:** [pypdf](https://github.com/py-pdf/pypdf) 7.4 · **Engine:** [Blood](https://github.com/anomalyco/blood) 0.0.22

## 1. Problem

pypdf is the default pure-Python PDF library. Its API is good. Three things hold it back:

1. **Speed.** Every byte is tokenised in Python, and the GIL stops threads from helping.
2. **Exposure.** It parses hostile input in the same interpreter that holds your secrets, sockets and files.
3. **Gaps.** No word positions, no search, no sanitising, and Pillow is needed for many images.

## 2. Product

A Python package, `bpypdf`, with pypdf's API shape and an engine written in Blood.

```python
from bpypdf import PdfReader, PdfWriter  # was: from pypdf import ...
```

### Goals

| Goal | What it means | How it is checked |
|---|---|---|
| **Faster** | Faster than pypdf on open, text, merge and write | `bench/bench.py`, results published as measured |
| **More useful** | Things pypdf cannot do: word boxes, search, sanitise, audit, parallel text, CLI, images without Pillow | Python tests for each |
| **Cleaner** | One small API, one engine, no runtime dependencies | No entries in `dependencies`; parsing lives only in Blood |
| **Secure** | Hostile files cannot crash, hang, or reach the host | Capability manifest, limits, fuzz tests |

### Non-goals for v0.1

Rendering pages to pixels · signing or verifying signatures · OCR · PDF/A validation ·
incremental (append-only) saving · certificate-based encryption · decoding JBIG2, CCITT and
JPEG 2000 pixels (the image is still returned, in a file other programs open) · a byte-for-byte copy of pypdf's text whitespace ·
pypdf's private modules.

## 3. Users and jobs

- **Backend developer:** "Merge, split, stamp and encrypt PDFs in a request without burning a CPU second."
- **Data / LLM engineer:** "Get clean text, with positions, out of 100,000 PDFs."
- **Security engineer:** "Accept PDFs from strangers and strip anything active."
- **Existing pypdf user:** "Change the import, keep my code."

## 4. Requirements

P0 blocks the release. P1 ships if it is solid. Anything not done is listed in the README.

| # | Requirement | Pri |
|---|---|---|
| R1 | Read PDF 1.0–2.0: classic, stream and hybrid xref, `/Prev` chains, object streams | P0 |
| R2 | Repair: rebuild a missing or wrong xref by scanning; tolerate junk before the header and wrong `/Length` | P0 |
| R3 | Filters: Flate, LZW, ASCII85, ASCIIHex, RunLength; PNG and TIFF predictors | P0 |
| R4 | Decrypt RC4 40–128, AES-128, AES-256 (R5, R6), user and owner password | P0 |
| R5 | Encrypt with AES-256 (default) or AES-128. **RC4 is refused for writing** | P0 |
| R6 | Pages: count, index, slice, boxes, rotation, inherited attributes | P0 |
| R7 | Text: `/ToUnicode`, simple encodings with `/Differences`, Type0 fonts, form XObjects | P0 |
| R8 | Write: add, insert, append, merge, blank page, remove, rotate, scale, transform, overlay | P0 |
| R9 | Metadata, outline (read and add), page labels, named destinations | P0 |
| R10 | Forms: read fields, fill text, checkbox, radio and choice fields | P0 |
| R11 | Attachments: read and add | P0 |
| R12 | Raw object access: `page["/Resources"]["/Font"]`, read and write | P0 |
| R13 | Word boxes and search with coordinates | P0 |
| R14 | `audit()` and `sanitize()` for JavaScript, launch actions, embedded files and similar | P0 |
| R15 | Images: JPEG and JPEG 2000 as-is, raw pixels as PNG, without Pillow | P1 |
| R16 | Smaller output: object streams, duplicate removal, unused object removal | P1 |
| R17 | Text from many pages in parallel | P1 |
| R18 | CLI: `info`, `text`, `merge`, `split`, `encrypt`, `decrypt`, `sanitize`, `audit`, `search`, `images` | P1 |
| R19 | Layout-preserving text mode | P1 |

## 5. Architecture

```
 Python            bpypdf/*.py      API shape, file I/O, os.urandom       (no parsing)
   │ ctypes        releases the GIL
 C ABI             cabi/            handles, status codes, buffers        (caps: [.Scheduler])
   │
 Engine            core/            lexer → objects → xref → crypto → filters
                                    → fonts → text → pages → writer       (caps: [])
```

**Decisions**

1. **ctypes, not a CPython extension.** One binary for every Python version, no compiler for users, and
   the GIL is released during each call. A call costs about 0.6 µs, so the ABI is coarse: one call per page of
   text, not one per glyph.
2. **Two Blood packages.** `core` declares `caps: []` and no `ffi`. The Blood compiler then refuses any
   file, network, process, clock or random access in the parser. `cabi` forwards to it, and may start threads for R17. Nothing else.
3. **Own object model instead of depending on `pkg/pdf`.** Blood's own PDF package rejects encrypted files, has
   no xref repair, no `/ToUnicode` and only some filters.
4. **Load objects when the file is opened, decode streams when they are used.** After opening, reads
   need no locks or hidden mutation. A broken object becomes `null` instead of failing the file.
5. **Handles, not pointers.** Python holds a 64-bit token with a generation tag. A stale, forged or
   concurrently used token is refused without being dereferenced.
6. **Python supplies randomness.** Encryption takes its random bytes from `os.urandom`, so `core` needs no capability.

## 6. Security model

**Attacker controls** the file bytes. **Attacker wants** code execution, memory disclosure, a hang or
memory exhaustion.

| Threat | Control |
|---|---|
| Memory corruption | Blood bounds and overflow checks. A trap becomes `BloodTrapError`, and the handle is closed for good |
| Reaching files or network | `core` has `caps: []`, enforced when it is compiled |
| Decompression bomb | Limit per stream and per document |
| Deep nesting, reference cycles | Depth limit and visited sets everywhere the object graph is walked |
| Huge declared sizes | Allocation follows the actual input size, never a number in the file |
| Weak encryption by default | AES-256 is the default; RC4 cannot be written |
| Active content | `audit()` reports it, `sanitize()` removes it. Links pass only when their scheme is known to be harmless |
| Hostile names and text | Image names are safe as file names; the command line tool filters control codes and never replaces links or devices |

**Residual risk, stated plainly.** Blood is pre-alpha, its ownership checker has known gaps and its
cryptography is unaudited. bpypdf reduces risk. It is not a sandbox. For hostile files, also run it in a
separate, resource-limited process.

## 7. Test plan

| Layer | What | Where |
|---|---|---|
| Unit (Blood) | Lexer, filters, documents; published test vectors for the cryptography | `core/*_tests.blood` |
| Property (Blood) | encode → decode round trips on generated input | `core/*_tests.blood` |
| API (Python) | Every public feature, on PDFs built inside the test | `tests/test_*.py` |
| Differential | The same operation in bpypdf and pypdf on pypdf's own sample files | `tests/test_corpus.py` |
| Interop | pypdf must be able to read everything bpypdf writes, and the other way round | `tests/test_corpus.py`, `tests/test_security.py` |
| Visual | Pages must look the same in PDFium before and after they are saved | `tests/test_render.py` |
| Security | Encryption, `audit()`, `sanitize()` | `tests/test_security.py` |
| Robustness | Bombs, cycles, nesting, truncation, misused handles, threads, leaks, a short seeded fuzz | `tests/test_robust.py` |
| Fuzzing | Damaged files for as long as you like, on every core | `tools/fuzz.py` |
| Documentation | Every Python example in the README runs | `tests/test_readme.py` |

**Release gate:** all suites pass; no unexpected crash or trap over the fuzz corpus; benchmark
numbers in the README come from the committed script.

## 8. Risks

| Risk | Mitigation |
|---|---|
| Blood changes without backward compatibility before 1.0 | Pin `toolchain: "0.0.22"`; users get a prebuilt wheel |
| Blood bugs | Differential and fuzz tests; traps are contained |
| Text differs from pypdf | Compare words, not whitespace; document it |
| Prebuilt wheels cover few platforms at first | Linux x86-64 first. macOS arm64 and Linux arm64 are supported by Blood but untested here |
