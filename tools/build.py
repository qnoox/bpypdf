"""Builds the native library into python/bpypdf. Needs Blood 0.0.22 on the path or in ~/.blood/bin.

    python tools/build.py [--portable]

`--portable` targets the baseline CPU of the platform instead of recent ones (AVX2 on x86-64).
Wheels are built this way.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SUFFIX = {"win32": "dll", "darwin": "dylib"}.get(sys.platform, "so")


def build(portable: bool = False) -> Path:
    home = Path.home() / ".blood" / "bin" / "blood"
    blood = shutil.which("blood") or (str(home) if home.exists() else None)
    if not blood:
        raise SystemExit("Blood 0.0.22 is needed to build bpypdf: https://github.com/anomalyco/blood")
    out = ROOT / "python" / "bpypdf" / f"libbpypdf.{SUFFIX}"
    # Built next to the target and moved over it, so a running process keeps its open library.
    temporary = out.with_name(f"new-{os.getpid()}.{SUFFIX}")
    env = dict(os.environ, **({"BLOOD_CPU": "generic"} if portable else {}))
    # Gets what package.lock names, and checks its digest. It does nothing when that is already here.
    if subprocess.run([blood, "pkg", "fetch"], cwd=ROOT, stdout=subprocess.DEVNULL, check=False).returncode:
        raise SystemExit("Blood could not get the packages in package.lock")
    if subprocess.run([blood, "build", "bpypdf.cabi", "--emit", "cdylib", "-o", str(temporary)], cwd=ROOT, env=env, check=False).returncode:
        raise SystemExit("the Blood build failed")
    temporary.replace(out)
    return out


if __name__ == "__main__":
    print(build("--portable" in sys.argv))
