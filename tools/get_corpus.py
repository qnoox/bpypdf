"""Downloads pypdf's sample PDFs for tests/test_corpus.py and bench/bench.py into tests/corpus.

They come from one fixed commit and are checked against a digest. They are not part of this
repository because their licences vary.
"""

from __future__ import annotations

import hashlib
import io
import tarfile
import urllib.request
from pathlib import Path

COMMIT = "4b6ca7cbc4ff90ddd5280053afe364cba9db25d9"
URL = f"https://codeload.github.com/py-pdf/pypdf/tar.gz/{COMMIT}"
TARGET = Path(__file__).resolve().parent.parent / "tests" / "corpus"
#: SHA-256 over the names and contents of the PDFs, sorted by name.
DIGEST = "27cb547a41bae09e47211270cc067650c242fd756b36ce16161e25218886bec5"


def digest(files: dict[str, bytes]) -> str:
    h = hashlib.sha256()
    for name in sorted(files):
        h.update(f"{name}\0{len(files[name])}\0".encode() + files[name])
    return h.hexdigest()


def main() -> None:
    with urllib.request.urlopen(URL, timeout=120) as response:
        packed = io.BytesIO(response.read())
    files = {}
    with tarfile.open(fileobj=packed) as archive:
        for member in archive:
            _, _, path = member.name.partition("/")
            source = archive.extractfile(member)
            if source and path.startswith("resources/") and path.endswith(".pdf"):
                files[path.removeprefix("resources/")] = source.read()
    if digest(files) != DIGEST:
        raise SystemExit("the download is not what was expected; nothing was written")
    for name, data in files.items():
        out = (TARGET / name).resolve()
        if TARGET.resolve() not in out.parents:
            raise SystemExit(f"unsafe path {name!r}")
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(data)
    print(f"{len(files)} files in {TARGET}")


if __name__ == "__main__":
    main()
