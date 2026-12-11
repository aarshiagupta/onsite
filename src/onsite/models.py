"""Pydantic models for content (personas, scenarios) and runtime (events, session state)."""

from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Annotated, Any, Literal, Union

from pydantic import BaseModel, ConfigDict, Field, model_validator

Difficulty = Literal["easy", "medium", "hard"]
Level = Literal["low", "medium", "high"]
RevealPolicy = Literal["on_ask", "on_justified_ask"]

EventType = Literal[
    "session_started",
    "user_message",
    "customer_message",
    "requirement_revealed",
    "requirement_withheld",
    "curveball_fired",
    "scope_creep_fired",
    "design_challenge_fired",
    "silence_ping",
    "mood_changed",
    "file_changed",
    "git_commit",
    "demo_started",
    "demo_result",
    "session_ended",
    "score_generated",
]
EVENT_TYPES: tuple[str, ...] = EventType.__args__  # type: ignore[attr-defined]


class _Strict(BaseModel):
    """Content files are hand-written; reject unknown keys so typos surface early."""

    model_config = ConfigDict(extra="forbid")


# --------------------------------------------------------------------------- persona


class Behaviors(_Strict):
    scope_creep: bool = False
    challenges_design: bool = False
    early_demo_request_min: float | None = Field(default=None, gt=0)


class Persona(_Strict):
    id: str
    name: str
    role: str
    difficulty: Difficulty
    tech_level: Level
    patience: Level
    silence_threshold_min: float = Field(gt=0)
    mood_start: int = Field(ge=0, le=100)
    reveal_policy: RevealPolicy
    style: str
    annoyed_by: list[str] = Field(default_factory=list)
    pleased_by: list[str] = Field(default_factory=list)
    wants: str
    skill: str = ""  # what this persona trains, shown in `onsite list`
    rubric: str = ""  # what the judge weighs most in communication
    behaviors: Behaviors = Field(default_factory=Behaviors)
    voice_examples: list[str] = Field(min_length=1)

    @property
    def first_name(self) -> str:
        return self.name.split()[0]


# --------------------------------------------------------------------------- scenario


class Company(_Strict):
    name: str
    industry: str
    description: str


class HiddenRequirement(_Strict):
    id: str
    topic: str
    reveal_when: str
    detail: str
    weight: int = Field(default=1, ge=1)


class TimeTrigger(_Strict):
    type: Literal["time"]
    at_minute: float = Field(ge=0)


class EventTrigger(_Strict):
    type: Literal["event"]
    event: EventType
    nth: int = Field(default=1, ge=1)


Trigger = Annotated[Union[TimeTrigger, EventTrigger], Field(discriminator="type")]


class Curveball(_Strict):
    id: str
    topic: str = ""  # how the customer would vaguely refer to it before it's raised
    trigger: Trigger
    message_intent: str
    detail: str


class ScopeCreep(_Strict):
    id: str
    at_minute: float = Field(ge=0)
    request: str


class DesignChallenge(_Strict):
    at_minute: float = Field(ge=0)
    challenge: str


class DemoConfig(_Strict):
    run: str
    input: str
    expected_output: str

    @model_validator(mode="after")
    def _run_takes_input(self) -> DemoConfig:
        if "{input}" not in self.run:
            raise ValueError("demo.run must contain the {input} placeholder")
        return self


class AcceptanceConfig(_Strict):
    tests: str
    holdout_input: str


class Scenario(_Strict):
    id: str
    title: str
    difficulty_base: Difficulty
    time_limit_minutes: int = Field(gt=0)
    scenario_date: dt.date
    company: Company
    opening_message_intent: str
    public_facts: list[str] = Field(default_factory=list)
    hidden_requirements: list[HiddenRequirement] = Field(min_length=1)
    curveballs: list[Curveball] = Field(default_factory=list)
    scope_creep: list[ScopeCreep] = Field(default_factory=list)
    design_challenges: list[DesignChallenge] = Field(default_factory=list)
    demo: DemoConfig
    acceptance: AcceptanceConfig

    # Set by the loader; not part of the YAML.
    source_dir: Path | None = Field(default=None, exclude=True)
    variant: dict[str, Any] = Field(default_factory=dict, exclude=True)
    remix_seed: int | None = Field(default=None, exclude=True)

    @property
    def label(self) -> str:
        """The title, marked when it's a remix."""
        return self.title if self.remix_seed is None else f"{self.title} (remix #{self.remix_seed})"

    @model_validator(mode="after")
    def _unique_ids(self) -> Scenario:
        # Acceptance tests are tagged with requirement *or* curveball ids, so the
        # two share one namespace.
        ids = [r.id for r in self.hidden_requirements] + [c.id for c in self.curveballs]
        dupes = sorted({i for i in ids if ids.count(i) > 1})
        if dupes:
            raise ValueError(f"duplicate requirement/curveball ids: {', '.join(dupes)}")
        sc_ids = [s.id for s in self.scope_creep]
        if len(sc_ids) != len(set(sc_ids)):
            raise ValueError("duplicate scope_creep ids")
        return self

    def requirement(self, req_id: str) -> HiddenRequirement:
        for r in self.hidden_requirements:
            if r.id == req_id:
                return r
        raise KeyError(req_id)

    def topic_of(self, item_id: str) -> str:
        """Topic of a requirement or curveball, for vague references."""
        for r in self.hidden_requirements:
            if r.id == item_id:
                return r.topic
        for c in self.curveballs:
            if c.id == item_id:
                return c.topic or c.id.replace("_", " ")
        return item_id.replace("_", " ")

    def curveball(self, cb_id: str) -> Curveball:
        for c in self.curveballs:
            if c.id == cb_id:
                return c
        raise KeyError(cb_id)

    @property
    def total_requirement_weight(self) -> int:
        return sum(r.weight for r in self.hidden_requirements)

    def _path(self, rel: str) -> Path:
        if self.source_dir is None:
            raise RuntimeError(f"scenario {self.id!r} was not loaded from disk")
        return self.source_dir / rel

    @property
    def workspace_dir(self) -> Path:
        return self._path("workspace")

    @property
    def acceptance_tests_path(self) -> Path:
        return self._path(self.acceptance.tests)

    @property
    def holdout_input_path(self) -> Path:
        return self._path(self.acceptance.holdout_input)


# --------------------------------------------------------------------------- runtime


def utcnow() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


class Event(BaseModel):
    """One line of events.jsonl."""

    ts: dt.datetime = Field(default_factory=utcnow)
    minute: float = Field(ge=0)
    type: EventType
    data: dict[str, Any] = Field(default_factory=dict)

    def to_json_line(self) -> str:
        return self.model_dump_json() + "\n"

    @classmethod
    def from_json_line(cls, line: str) -> Event:
        return cls.model_validate_json(line)


class SessionState(BaseModel):
    """Cached view of a session (state.json). Always derivable from events.jsonl."""

    session_id: str
    scenario_id: str
    persona_id: str
    started_at: dt.datetime
    time_limit_minutes: int
    remix_seed: int | None = None
    # Minute each timed event fires this session ("curveball:<id>", "scope:<id>",
    # "challenge:<n>"), shifted from the scenario's so they can't be memorized.
    # Missing keys fall back to the scenario's at_minute.
    schedule: dict[str, float] = Field(default_factory=dict)
    status: Literal["active", "ended"] = "active"
    ended_reason: Literal["time_up", "user_ended"] | None = None
    mood: int = Field(ge=0, le=100)
    revealed: list[str] = Field(default_factory=list)
    withheld: list[str] = Field(default_factory=list)
    fired_curveballs: list[str] = Field(default_factory=list)
    fired_scope_creep: list[str] = Field(default_factory=list)
    fired_design_challenges: list[int] = Field(default_factory=list)
    director_fired: list[str] = Field(default_factory=list)  # one-off nudges: early demo, time warnings
    last_silence_ping_minute: float | None = None
    last_proactive_at: dt.datetime | None = None
    last_user_message_minute: float | None = None
    demos_run: int = 0
    last_demo: dict[str, Any] | None = None

    def minutes_elapsed(self, now: dt.datetime | None = None) -> float:
        now = now or utcnow()
        return max(0.0, (now - self.started_at).total_seconds() / 60)

    def minutes_left(self, now: dt.datetime | None = None) -> float:
        return max(0.0, self.time_limit_minutes - self.minutes_elapsed(now))
