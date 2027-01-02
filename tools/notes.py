"""Prints what CHANGELOG.md says about one version. It fails when there is nothing, so no release goes out undescribed.

python tools/notes.py 0.2.0
"""

from __future__ import annotations

import sys
from pathlib import Path


def notes(version: str) -> str:
    text = Path(__file__).resolve().parent.parent.joinpath("CHANGELOG.md").read_text(encoding="utf-8")
    for part in text.split("\n## ")[1:]:
        title, _, body = part.partition("\n")
        if title.split(" ")[0] == version and body.strip():
            return body.strip()
    raise SystemExit(f"CHANGELOG.md says nothing about {version}")


if __name__ == "__main__":
    print(notes(sys.argv[1]))
