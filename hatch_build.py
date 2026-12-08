"""Wheel build hook: ship the answer key sealed (see src/onsite/sealed.py).

The repository keeps scenario files plain. When a wheel is built (which is what
`uv add` / `uv tool install` install), every file that reveals answers is
replaced by a `.sealed` copy, and dev-only generators are left out. Editable
installs (a dev checkout) keep the plain files.
"""

from __future__ import annotations

import importlib.util
import shutil
import tempfile
from pathlib import Path

from hatchling.builders.hooks.plugin.interface import BuildHookInterface

ROOT = Path(__file__).parent
CONTENT = ROOT / "src" / "onsite" / "content"


def _sealed_module():
    spec = importlib.util.spec_from_file_location("onsite_sealed", ROOT / "src/onsite/sealed.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class SealHook(BuildHookInterface):
    PLUGIN_NAME = "custom"

    def initialize(self, version: str, build_data: dict) -> None:
        if self.target_name != "wheel" or version == "editable":
            return
        sealed = _sealed_module()
        self._tmp = Path(tempfile.mkdtemp(prefix="onsite-seal-"))
        copy = self._tmp / "content"
        shutil.copytree(CONTENT, copy, ignore=shutil.ignore_patterns("__pycache__", ".DS_Store"))

        sealed.seal_tree(copy)
        # The plain files are left out by [tool.hatch.build.targets.wheel] exclude in
        # pyproject.toml; each sealed copy goes where its plain file was.
        build_data.setdefault("force_include", {})
        for sp in copy.rglob("*.sealed"):
            target = "onsite/content/" + sp.relative_to(copy).as_posix()
            build_data["force_include"][str(sp)] = target

    def finalize(self, version: str, build_data: dict, artifact_path: str) -> None:
        if getattr(self, "_tmp", None):
            shutil.rmtree(self._tmp, ignore_errors=True)
