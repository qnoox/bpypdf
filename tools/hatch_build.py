"""Builds the engine for a wheel, and tags the wheel for its platform and any Python 3."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any

from hatchling.builders.hooks.plugin.interface import BuildHookInterface


class CustomBuildHook(BuildHookInterface):  # type: ignore[type-arg]
    def initialize(self, version: str, build_data: dict[str, Any]) -> None:
        sys.path.insert(0, str(Path(self.root, "tools")))
        from build import SUFFIX, build, platform_tag

        # BPYPDF_PREBUILT=1 packs the library that is there, for example one built in another step.
        library = Path(self.root, "python", "bpypdf", f"libbpypdf.{SUFFIX}")
        if not (os.environ.get("BPYPDF_PREBUILT") and library.exists()):
            # An editable install is for this machine, so it may use everything the CPU has.
            library = build(portable=version != "editable")
        build_data["tag"] = f"py3-none-{platform_tag(library.read_bytes())}"
        build_data["pure_python"] = False
        build_data["artifacts"].append(f"python/bpypdf/{library.name}")
