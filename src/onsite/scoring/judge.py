"""The LLM judge: reads the whole session and grades curveball handling and
communication against the persona's rubric, grounded in quotes (SPEC 9)."""

from __future__ import annotations

import json
import re

from pydantic import BaseModel, Field, ValidationError

from onsite.engine.prompts import clock
from onsite.llm import LLMClient, LLMError
from onsite.models import Event, Persona, Scenario
from onsite.scoring.metrics import Metrics


class Moment(BaseModel):
    minute: float
    quote: str
    note: str


class Feedback(BaseModel):
    score: int = Field(ge=1, le=5)
    summary: str
    moments: list[Moment] = Field(default_factory=list)
    tip: str


class Verdict(BaseModel):
    discovery: Feedback
    curveball: Feedback | None = None
    communication: Feedback
    best_moment: Moment | None = None
    top_tip: str


def _feedback_schema() -> dict:
    moment = {
        "type": "object",
        "properties": {"minute": {"type": "number"}, "quote": {"type": "string"},
                       "note": {"type": "string"}},
        "required": ["minute", "quote", "note"], "additionalProperties": False,
    }
    return {
        "type": "object",
        "properties": {
            "score": {"type": "integer", "enum": [1, 2, 3, 4, 5]},
            "summary": {"type": "string"},
            "moments": {"type": "array", "items": moment},
            "tip": {"type": "string"},
        },
        "required": ["score", "summary", "moments", "tip"], "additionalProperties": False,
    }


def schema(has_curveballs: bool) -> dict:
    fb = _feedback_schema()
    props = {
        "discovery": fb,
        "communication": fb,
        "best_moment": fb["properties"]["moments"]["items"],
        "top_tip": {"type": "string"},
    }
    if has_curveballs:
        props["curveball"] = fb
    return {"type": "object", "properties": props, "required": list(props),
            "additionalProperties": False}


SYSTEM = """\
You are an experienced forward-deployed engineering lead reviewing a practice \
session. An engineer worked with a customer over Slack while building a \
solution in the customer's repo. You get the customer's profile, the hidden \
requirements, the full timeline, and some metrics.

Grade like a fair, specific coach. Scores are 1-5:
1 = clearly poor, 2 = weak, 3 = adequate, 4 = good, 5 = excellent.

Rules:
- Every moment must quote the engineer's own words exactly, copied from a line \
marked "Engineer" in the timeline (a short phrase is fine). Give the minute \
from that line. Never paraphrase inside a quote, never quote the customer.
- 1-3 moments per dimension: the ones that most explain the score, good or bad.
- Tips are one sentence, specific to what happened in this session, and \
actionable next time. No generic advice.
- best_moment is the single best thing the engineer said.
- top_tip is the most valuable change for next time."""


def timeline(events: list[Event], persona: Persona, scenario: Scenario) -> str:
    lines = []
    for e in events:
        t, d = clock(e.minute), e.data
        if e.type == "user_message":
            lines.append(f"[{t}] Engineer: {d.get('text', '')}")
        elif e.type == "customer_message":
            lines.append(f"[{t}] {persona.first_name}: {d.get('text', '')}")
        elif e.type == "requirement_revealed":
            lines.append(f"[{t}] (requirement discovered: {d['id']})")
        elif e.type == "curveball_fired":
            lines.append(f"[{t}] (curveball: {d['id']})")
        elif e.type == "scope_creep_fired":
            lines.append(f"[{t}] (scope creep request: {d['id']})")
        elif e.type == "design_challenge_fired":
            lines.append(f"[{t}] (design challenge)")
        elif e.type == "silence_ping":
            lines.append(f"[{t}] (customer pinged after {d.get('minutes_quiet')} quiet minutes)")
        elif e.type == "git_commit":
            lines.append(f"[{t}] (commit: {d.get('message', '')})")
        elif e.type == "demo_result" and not d.get("error"):
            failing = sorted({r["requirement_id"] for r in d.get("results", [])
                              if not r.get("passed")})
            lines.append(f"[{t}] (demo: {d.get('passed')}/{d.get('passed', 0) + d.get('failed', 0)}"
                         f" checks passed; failing: {', '.join(failing) or 'none'})")
        elif e.type == "session_ended":
            lines.append(f"[{t}] (session ended: {d.get('reason')})")
    return "\n".join(lines)


def user_prompt(events: list[Event], scenario: Scenario, persona: Persona, m: Metrics) -> str:
    reqs = "\n".join(
        f"- {r.id} ({'FOUND' if r.id in m.found else 'MISSED'}): {r.detail.strip()}"
        for r in scenario.hidden_requirements
    )
    fired = {c.id for c in m.curveballs}
    cbs = "\n".join(f"- {c.id}: {c.detail.strip()}" for c in scenario.curveballs if c.id in fired)
    adapt = "\n".join(
        f"- {c.id}: fired at {clock(c.fired_minute)}, first commit after "
        f"{'none' if c.first_commit_minute is None else clock(c.first_commit_minute)}, "
        f"tagged checks passed {c.tests_passed}/{c.tests_total}"
        f"{'' if c.demo_after else ' (no demo after it)'}"
        for c in m.curveballs
    ) or "- none fired"
    return f"""\
# Customer
{persona.name}, {persona.role}. Tech level: {persona.tech_level}. Patience: {persona.patience}.
What they care about most in communication: {persona.rubric or persona.wants}

# Scenario
{scenario.title}. {scenario.company.description.strip()}

# Hidden requirements (the engineer had to ask to learn these)
{reqs}

# Curveballs that fired
{cbs or "- none"}

# Metrics
- Duration: {m.duration_min} min, engineer messages: {m.user_messages}
- Longest silence from the engineer: {m.longest_silence} min starting {clock(m.longest_silence_start)}
- Silence pings received: {m.silence_pings}
- Message labels: {json.dumps(m.flag_counts)}
- Demos run: {m.demos_run}; last demo {m.solution_score:.0%} of checks passed
- Curveball adaptation:
{adapt}

# Timeline
{timeline(events, persona, scenario)}

Grade discovery (how well they asked about requirements), {"curveball handling, " if m.curveballs else ""}and communication (weighted toward what this customer cares about)."""


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip().strip('"\'“”‘’').lower()


def _grounded(moments: list[Moment], engineer_lines: list[tuple[float, str]]) -> list[Moment]:
    """Keep moments whose quote really appears in one of the engineer's messages."""
    kept = []
    for mo in moments:
        q = _norm(mo.quote)
        hit = next(((mi, t) for mi, t in engineer_lines if q and q in _norm(t)), None)
        if hit:
            kept.append(mo.model_copy(update={"minute": round(hit[0], 2),
                                              "quote": mo.quote.strip().strip('"“”')}))
    return kept


async def judge(llm: LLMClient, events: list[Event], scenario: Scenario, persona: Persona,
                m: Metrics) -> Verdict | None:
    """Returns None if the judge can't be reached or returns garbage."""
    try:
        result = await llm.complete(
            "judge", system=SYSTEM,
            messages=[{"role": "user", "content": user_prompt(events, scenario, persona, m)}],
            json_schema=schema(bool(m.curveballs)),
        )
        verdict = Verdict.model_validate_json(result.text)
    except (LLMError, ValidationError, ValueError):
        return None
    lines = [(e.minute, e.data.get("text", "")) for e in events if e.type == "user_message"]
    updates = {}
    for key in ("discovery", "curveball", "communication"):
        fb = getattr(verdict, key)
        if fb is not None:
            updates[key] = fb.model_copy(update={"moments": _grounded(fb.moments, lines)})
    if verdict.best_moment is not None:
        best = _grounded([verdict.best_moment], lines)
        updates["best_moment"] = best[0] if best else None
    if not m.curveballs:
        updates["curveball"] = None
    return verdict.model_copy(update=updates)
