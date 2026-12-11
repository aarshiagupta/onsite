"""Remix: a scenario with the details you could memorize changed.

Each scenario's generate_data.py defines a DEFAULT_VARIANT (the original
values) and pick_variant(rng), which picks names, codes, thresholds and
timings. scenario.yaml reads those values through {{placeholders}}, the
generator writes data that uses them, and the hidden tests read the same
values from variant.json. So a remix is fully described by one seed:
`onsite start claims-triage --remix` stores the seed in the session, and the
answer key is regenerated from it only while grading.
"""

from __future__ import annotations

import random
import re
import shutil
import sys
import tempfile
import types
from pathlib import Path
from typing import Any

from onsite import sealed

GENERATOR = "generate_data.py"
PLACEHOLDER = re.compile(r"\{\{\s*(\w+)\s*\}\}")
SEED_RANGE = (1000, 9999)

_modules: dict[Path, types.ModuleType | None] = {}


class RemixError(Exception):
    pass


def render(text: str, variant: dict[str, Any]) -> str:
    """Fill {{name}} placeholders. An unknown name is a content bug, so it raises."""
    def sub(m: re.Match) -> str:
        name = m.group(1)
        if name not in variant:
            raise RemixError(f"unknown placeholder {{{{{name}}}}}")
        return str(variant[name])
    return PLACEHOLDER.sub(sub, text)


def generator(scenario_dir: Path) -> types.ModuleType | None:
    """The scenario's generate_data.py as a module (sealed in the wheel), or None."""
    scenario_dir = scenario_dir.resolve()
    if scenario_dir not in _modules:
        path = scenario_dir / GENERATOR
        mod = None
        if sealed.exists(path):
            name = f"_onsite_generator_{len(_modules)}"
            mod = types.ModuleType(name)
            mod.__file__ = str(path)
            sys.modules[name] = mod  # dataclasses look their module up while defining
            exec(compile(sealed.read_text(path), str(path), "exec"), mod.__dict__)
        _modules[scenario_dir] = mod
    return _modules[scenario_dir]


def can_remix(scenario_dir: Path) -> bool:
    gen = generator(scenario_dir)
    return gen is not None and hasattr(gen, "pick_variant")


def default_variant(scenario_dir: Path) -> dict[str, Any]:
    gen = generator(scenario_dir)
    return dict(getattr(gen, "DEFAULT_VARIANT", {}))


def variant_for(scenario_dir: Path, seed: int | None) -> dict[str, Any]:
    if seed is None:
        return default_variant(scenario_dir)
    if not can_remix(scenario_dir):
        raise RemixError("this scenario can't be remixed")
    return generator(scenario_dir).pick_variant(random.Random(seed))


def new_seed() -> int:
    return random.SystemRandom().randint(*SEED_RANGE)


def generate(scenario_dir: Path, variant: dict[str, Any], seed: int, out_root: Path) -> Path:
    """Write a remix's workspace data and answer key under out_root."""
    generator(scenario_dir).generate(out_root, variant, seed)
    return out_root


def write_workspace_data(scenario_dir: Path, variant: dict[str, Any], seed: int,
                         workspace: Path) -> None:
    """Replace the workspace's data files with the remix's. The answer key the
    generator also writes is thrown away: it's rebuilt only while grading."""
    with tempfile.TemporaryDirectory(prefix="onsite-remix-") as tmp:
        root = generate(scenario_dir, variant, seed, Path(tmp))
        src = root / "workspace"
        for p in src.rglob("*"):
            if p.is_file():
                dest = workspace / p.relative_to(src)
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(p, dest)


def changes(scenario_dir: Path, variant: dict[str, Any]) -> dict[str, tuple[Any, Any]]:
    """What a remix changed: {name: (original, remix)}."""
    base = default_variant(scenario_dir)
    return {k: (base.get(k), v) for k, v in variant.items() if base.get(k) != v}
