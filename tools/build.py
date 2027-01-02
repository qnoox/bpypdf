"""Builds the native library into python/bpypdf. Needs Blood 0.0.30 on the path or in ~/.blood/bin.

    python tools/build.py [--portable]

`--portable` targets the baseline CPU of the platform instead of recent ones (AVX2 on x86-64).
Wheels are built this way. BPYPDF_TARGET builds for another platform, for example `macos-x64`.
"""

from __future__ import annotations

import os
import re
import shutil
import struct
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TARGET = os.environ.get("BPYPDF_TARGET") or {"win32": "windows-", "darwin": "macos-"}.get(sys.platform, "linux-")
SUFFIX = {"windows": "dll", "macos": "dylib"}.get(TARGET.partition("-")[0], "so")


def platform_tag(library: bytes) -> str:
    """The platform a wheel with this library is for. It is read from the library, so it is right for cross builds too."""
    if library.startswith(b"\x7fELF"):
        machine = {62: "x86_64", 183: "aarch64"}[struct.unpack_from("<H", library, 18)[0]]
        # It uses nothing but glibc, so the newest symbol version it asks for decides where it runs.
        return f"manylinux_2_{max(int(v) for v in re.findall(rb'GLIBC_2[.]([0-9]+)', library))}_{machine}"
    if library.startswith(b"\xcf\xfa\xed\xfe"):
        machine = {0x01000007: "x86_64", 0x0100000C: "arm64"}[struct.unpack_from("<I", library, 4)[0]]
        at = 32
        for _ in range(struct.unpack_from("<I", library, 16)[0]):
            command, size, _, oldest = struct.unpack_from("<4I", library, at)
            if command == 0x32:  # LC_BUILD_VERSION
                # pip looks at the first number only, so 14.4 would reach systems that are too old.
                if oldest >> 8 & 0xFF:
                    raise ValueError("the oldest macOS version must be a whole one, such as 15.0")
                return f"macosx_{oldest >> 16}_0_{machine}"
            at += size
    if library.startswith(b"MZ"):
        header = struct.unpack_from("<I", library, 0x3C)[0]
        return {0x8664: "win_amd64", 0xAA64: "win_arm64"}[struct.unpack_from("<H", library, header + 4)[0]]
    raise ValueError("this is no library for Linux, macOS or Windows")


def build(portable: bool = False) -> Path:
    home = Path.home() / ".blood" / "bin" / "blood"
    blood = shutil.which("blood") or (str(home) if home.exists() else None)
    if not blood:
        raise SystemExit("Blood 0.0.30 is needed to build bpypdf: https://github.com/anomalyco/blood")
    out = ROOT / "python" / "bpypdf" / f"libbpypdf.{SUFFIX}"
    # Built in a folder of its own, because Windows linkers leave more files there. Then it is moved over
    # the old one, so a running process keeps its open library.
    folder = ROOT / "build" / f"library-{os.getpid()}"
    temporary = folder / out.name
    env = dict(os.environ, **({"BLOOD_CPU": "generic"} if portable else {}))
    # Gets what package.lock names, and checks its digest. It does nothing when that is already here.
    if subprocess.run([blood, "pkg", "fetch"], cwd=ROOT, stdout=subprocess.DEVNULL, check=False).returncode:
        raise SystemExit("Blood could not get the packages in package.lock")
    folder.mkdir(parents=True, exist_ok=True)
    command = [blood, "build", "bpypdf.cabi", "--emit", "cdylib", "-o", str(temporary)]
    if "BPYPDF_TARGET" in os.environ:
        command += ["--target", TARGET]
    if subprocess.run(command, cwd=ROOT, env=env, check=False).returncode:
        raise SystemExit("the Blood build failed")
    temporary.replace(out)
    shutil.rmtree(folder)
    return out


if __name__ == "__main__":
    print(build("--portable" in sys.argv))
