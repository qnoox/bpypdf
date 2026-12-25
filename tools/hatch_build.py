"""Builds the engine for a wheel, and tags the wheel for this platform and any Python 3."""

from __future__ import annotations

import os
import re
import sys
import sysconfig
from pathlib import Path
from typing import Any

from hatchling.builders.hooks.plugin.interface import BuildHookInterface


class CustomBuildHook(BuildHookInterface):  # type: ignore[type-arg]
    def initialize(self, version: str, build_data: dict[str, Any]) -> None:
        sys.path.insert(0, str(Path(self.root, "tools")))
        from build import build

        # BPYPDF_PREBUILT=1 packs the library that is there, for example one built in another step.
        library = next(Path(self.root, "python", "bpypdf").glob("libbpypdf.*"), None)
        if not (os.environ.get("BPYPDF_PREBUILT") and library):
            # An editable install is for this machine, so it may use everything the CPU has.
            library = build(portable=version != "editable")
        platform = sysconfig.get_platform().replace("-", "_").replace(".", "_")
        if platform.startswith("linux_"):
            # The library uses nothing but glibc, so the newest symbol version it asks for decides where it runs.
            needed = max(int(v) for v in re.findall(rb"GLIBC_2\.(\d+)", library.read_bytes()))
            platform = f"manylinux_2_{needed}_{platform.removeprefix('linux_')}"
        build_data["tag"] = f"py3-none-{platform}"
        build_data["pure_python"] = False
        build_data["artifacts"].append(f"python/bpypdf/{library.name}")
