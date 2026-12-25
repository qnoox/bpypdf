"""Damages PDFs at random and runs everything on them, on every core.

    python tools/fuzz.py [seconds] [first seed]

Only documented errors may come out. Files that cause anything else are kept in build/fuzz.
"""

from __future__ import annotations

import hashlib
import logging
import os
import random
import re
import sys
import time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "python"), str(ROOT / "tests")]

from bpypdf import errors  # noqa: E402
from test_robust import TOKENS, seeds, use  # noqa: E402

NUMBERS = [b"0", b"1", b"-1", b"2", b"65535", b"4294967295", b"9223372036854775807", b"99999999999999999999"]


def damage(rnd: random.Random, data: bytearray) -> bytes:
    for _ in range(rnd.choice((1, 1, 2, 4, 16, 60))):
        i = rnd.randrange(len(data))
        kind = rnd.randrange(6)
        if kind == 0:
            data[i] = rnd.randrange(256)
        elif kind == 1:
            data[i : i + rnd.randrange(1, 8)] = rnd.choice(TOKENS)
        elif kind == 2:
            del data[i : i + rnd.randrange(1, 60)]
        elif kind == 3:
            j = rnd.randrange(len(data))
            data[i:i] = data[j : j + rnd.randrange(1, 60)]
        elif kind == 4:
            data[i] ^= 1 << rnd.randrange(8)
        elif found := list(re.finditer(rb"\d+", bytes(data[i : i + 3000]))):
            m = rnd.choice(found)
            data[i + m.start() : i + m.end()] = rnd.choice(NUMBERS)
    return bytes(data)


def run(seed: int, seconds: float) -> tuple[Counter[str], dict[str, bytes]]:
    logging.disable(logging.CRITICAL)
    rnd = random.Random(seed)
    base = seeds() + [p.read_bytes() for p in sorted((ROOT / "tests" / "corpus").rglob("*.pdf")) if p.stat().st_size < 60_000]
    seen: Counter[str] = Counter()
    bad: dict[str, bytes] = {}
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        data = damage(rnd, bytearray(rnd.choice(base)))
        start = time.monotonic()
        result, wrong = "ok", False
        try:
            use(data)
        except errors.BloodTrapError as e:
            result, wrong = f"TRAP {e}", True
        except errors.PyPdfError as e:
            result = type(e).__name__
        except Exception as e:
            result, wrong = f"{type(e).__name__}: {e}"[:200], True
        if time.monotonic() - start > 5:
            result, wrong = "slow", True
        seen[result] += 1
        if wrong:
            bad.setdefault(result, data)
    return seen, bad


def main() -> int:
    seconds = float(sys.argv[1]) if len(sys.argv) > 1 else 60
    first = int(sys.argv[2]) if len(sys.argv) > 2 else time.time_ns() % 1_000_000_000
    workers = os.cpu_count() or 1
    total: Counter[str] = Counter()
    failures: dict[str, bytes] = {}
    with ProcessPoolExecutor(workers) as pool:
        for seen, bad in pool.map(run, range(first, first + workers), [seconds] * workers):
            total += seen
            failures.update(bad)
    print(f"{total.total()} files, seeds {first} to {first + workers - 1}")
    for result, count in total.most_common():
        print(f"{count:8} {result}")
    folder = ROOT / "build" / "fuzz"
    for data in failures.values():
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{hashlib.sha256(data).hexdigest()[:12]}.pdf"
        path.write_bytes(data)
        print("kept", path)
    return int(bool(failures))


if __name__ == "__main__":
    sys.exit(main())
