"""Load and validate scenarios and personas from the bundled content/ folder."""

from __future__ import annotations

from pathlib import Path
from typing import TypeVar

import yaml
from pydantic import BaseModel, ValidationError

from onsite import config, sealed
from onsite.models import Persona, Scenario

M = TypeVar("M", bound=BaseModel)


class ContentError(Exception):
    """A content file is missing or invalid, or an id doesn't exist."""


def _read_yaml(path: Path) -> dict:
    try:
        data = yaml.safe_load(sealed.read_text(path))
    except yaml.YAMLError as e:
        raise ContentError(f"{path}: invalid YAML: {e}") from e
    if not isinstance(data, dict):
        raise ContentError(f"{path}: expected a mapping at the top level")
    return data


def _validate(model: type[M], data: dict, path: Path) -> M:
    try:
        return model.model_validate(data)
    except ValidationError as e:
        lines = [f"{path}: invalid {model.__name__.lower()}"]
        for err in e.errors():
            loc = ".".join(str(p) for p in err["loc"]) or "(root)"
            lines.append(f"  {loc}: {err['msg']}")
        raise ContentError("\n".join(lines)) from e


def load_persona_file(path: Path) -> Persona:
    persona = _validate(Persona, _read_yaml(path), path)
    if persona.id != path.stem:
        raise ContentError(f"{path}: id {persona.id!r} must match the file name {path.stem!r}")
    return persona


def load_scenario_dir(path: Path) -> Scenario:
    scenario = _validate(Scenario, _read_yaml(path / "scenario.yaml"), path / "scenario.yaml")
    scenario.source_dir = path
    return scenario


def load_personas(personas_dir: Path | None = None) -> dict[str, Persona]:
    personas_dir = personas_dir or config.PERSONAS_DIR
    personas = [load_persona_file(p) for p in sorted(personas_dir.glob("*.yaml"))]
    return {p.id: p for p in personas}


def load_scenarios(scenarios_dir: Path | None = None) -> dict[str, Scenario]:
    scenarios_dir = scenarios_dir or config.SCENARIOS_DIR
    result: dict[str, Scenario] = {}
    for d in sorted(scenarios_dir.iterdir()) if scenarios_dir.is_dir() else []:
        if not sealed.exists(d / "scenario.yaml"):
            continue
        s = load_scenario_dir(d)
        if s.id in result:
            raise ContentError(f"{d}: scenario id {s.id!r} is used twice")
        result[s.id] = s
    return result


def _not_found(kind: str, wanted: str, available: list[str]) -> ContentError:
    options = ", ".join(sorted(available)) or "(none)"
    return ContentError(f"No {kind} called {wanted!r}. Available: {options}. Run `onsite list`.")


def get_persona(persona_id: str) -> Persona:
    personas = load_personas()
    if persona_id not in personas:
        raise _not_found("persona", persona_id, list(personas))
    return personas[persona_id]


def get_scenario(scenario_id: str) -> Scenario:
    scenarios = load_scenarios()
    # Accept the folder spelling too (claims_triage for claims-triage).
    key = scenario_id if scenario_id in scenarios else scenario_id.replace("_", "-")
    if key not in scenarios:
        raise _not_found("scenario", scenario_id, list(scenarios))
    return scenarios[key]
