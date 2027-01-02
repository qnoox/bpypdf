"""The release tools: labels of packages, notes of a version, and that the pinned versions agree."""

from __future__ import annotations

import importlib.util
import re
import struct
import sys
from pathlib import Path

import pytest

import bpypdf

ROOT = Path(__file__).resolve().parent.parent


def load(name: str):
    spec = importlib.util.spec_from_file_location(f"bpypdf_tools_{name}", ROOT / "tools" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


build, notes = load("build"), load("notes")


def elf(machine: int, *versions: int) -> bytes:
    return b"\x7fELF".ljust(18, b"\0") + struct.pack("<H", machine) + b"".join(b"\0GLIBC_2.%d\0" % v for v in versions)


def mach(machine: int, major: int, minor: int = 0) -> bytes:
    other = struct.pack("<4I", 0x1B, 16, 0, 0)
    return (
        struct.pack("<8I", 0xFEEDFACF, machine, 0, 6, 2, 40, 0, 0) + other + struct.pack("<6I", 0x32, 24, 1, major << 16 | minor << 8, 0, 0)
    )


def windows(machine: int) -> bytes:
    return b"MZ".ljust(0x3C, b"\0") + struct.pack("<I", 0x80) + bytes(0x40) + b"PE\0\0" + struct.pack("<H", machine)


@pytest.mark.parametrize("library, tag", [
    (elf(62, 4, 34, 17), "manylinux_2_34_x86_64"),
    (elf(183, 17, 9), "manylinux_2_17_aarch64"),
    (mach(0x0100000C, 15), "macosx_15_0_arm64"),
    (mach(0x01000007, 26), "macosx_26_0_x86_64"),
    (windows(0x8664), "win_amd64"),
    (windows(0xAA64), "win_arm64"),
])  # fmt: skip
def test_platform_tag(library: bytes, tag: str):
    assert build.platform_tag(library) == tag


def test_platform_tag_refuses():
    with pytest.raises(ValueError, match="a whole one"):
        build.platform_tag(mach(0x0100000C, 14, 4))
    with pytest.raises(ValueError, match="no library"):
        build.platform_tag(b"something else")


def test_platform_tag_of_this_library():
    library = next(Path(bpypdf.__file__).parent.glob("libbpypdf.*"))
    start = {"win32": "win_", "darwin": "macosx_"}.get(sys.platform, "manylinux_2_")
    assert build.platform_tag(library.read_bytes()).startswith(start)


def test_the_package_has_what_it_needs_and_no_more():
    folder = Path(bpypdf.__file__).parent
    rest = {p.name for p in folder.iterdir() if p.suffix != ".py" and p.name != "__pycache__"}
    assert rest == {"py.typed", "libbpypdf" + {"win32": ".dll", "darwin": ".dylib"}.get(sys.platform, ".so")}


def test_notes():
    assert notes.notes(bpypdf.__version__), "CHANGELOG.md describes the version that the next release gets"
    with pytest.raises(SystemExit, match="says nothing"):
        notes.notes("0.0.9")


def test_the_same_versions_everywhere():
    """What the release is built with is what the README, the workspace and the lock files name."""
    setup = (ROOT / "tools" / "setup.sh").read_text(encoding="utf-8")
    blood = re.search(r'toolchain: "([0-9.]+)"', (ROOT / "workspace.blood").read_text(encoding="utf-8"))[1]
    assert set(re.findall(r"[Bb]lood[-/ a-z]*?v?(\d+\.\d+\.\d+)", setup)) == {blood}
    assert f"Blood](https://github.com/anomalyco/blood) {blood}" in (ROOT / "README.md").read_text(encoding="utf-8")
    project = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    locked = (ROOT / "tools" / "lock" / "test.txt").read_text(encoding="utf-8")
    assert re.search(r"pypdf==([0-9.]+)", project)[0] + " " in locked
