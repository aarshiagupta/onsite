"""Deterministic metrics computed from the event log (SPEC 9)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from onsite.models import Event, Persona, Scenario


@dataclass
class CurveballOutcome:
    id: str
    label: str
    fired_minute: float
    first_commit_minute: float | None = None
    first_reply_minute: float | None = None
    tests_total: int = 0
    tests_passed: int = 0
    demo_after: bool = False

    @property
    def adapt_minutes(self) -> float | None:
        """Minutes from the curveball to the first commit after it (else the first reply)."""
        anchor = (self.first_commit_minute if self.first_commit_minute is not None
                  else self.first_reply_minute)
        return None if anchor is None else round(anchor - self.fired_minute, 1)

    @property
    def test_score(self) -> float:
        if not self.demo_after or not self.tests_total:
            return 0.0
        return self.tests_passed / self.tests_total


@dataclass
class Metrics:
    duration_min: float = 0.0
    ended_reason: str | None = None
    user_messages: int = 0
    customer_messages: int = 0
    found: list[str] = field(default_factory=list)
    missed: list[str] = field(default_factory=list)
    discovery_score: float = 0.0
    demos_run: int = 0
    last_demo: dict[str, Any] | None = None
    solution_score: float = 0.0
    holdout_passed: bool = False
    curveballs: list[CurveballOutcome] = field(default_factory=list)
    longest_silence: float = 0.0
    longest_silence_start: float = 0.0
    silence_pings: int = 0
    flag_counts: dict[str, int] = field(default_factory=dict)
    avg_reply_minutes: float | None = None
    commits: int = 0

    @property
    def clear_updates(self) -> int:
        return self.flag_counts.get("clear_update", 0)

    def flags(self, name: str) -> int:
        return self.flag_counts.get(name, 0)


def compute(events: list[Event], scenario: Scenario, persona: Persona) -> Metrics:
    m = Metrics()
    if not events:
        return m

    ended = [e for e in events if e.type == "session_ended"]
    m.duration_min = round(ended[0].minute if ended else events[-1].minute, 1)
    m.ended_reason = ended[0].data.get("reason") if ended else None

    # Discovery
    revealed = [e.data["id"] for e in events if e.type == "requirement_revealed"]
    m.found = [r.id for r in scenario.hidden_requirements if r.id in revealed]
    m.missed = [r.id for r in scenario.hidden_requirements if r.id not in revealed]
    total_w = scenario.total_requirement_weight
    m.discovery_score = sum(scenario.requirement(r).weight for r in m.found) / total_w

    # Solution: the last demo that actually got graded
    demos = [e for e in events if e.type == "demo_result" and not e.data.get("error")]
    m.demos_run = len(demos)
    if demos:
        m.last_demo = demos[-1].data
        n = m.last_demo.get("passed", 0) + m.last_demo.get("failed", 0)
        m.solution_score = m.last_demo.get("passed", 0) / n if n else 0.0
        m.holdout_passed = bool(m.last_demo.get("holdout_passed"))

    # Curveballs
    commits = [e for e in events if e.type == "git_commit"]
    user_msgs = [e for e in events if e.type == "user_message"]
    m.commits = len(commits)
    for e in events:
        if e.type != "curveball_fired":
            continue
        cb_id = e.data["id"]
        out = CurveballOutcome(cb_id, scenario.topic_of(cb_id), e.minute)
        out.first_commit_minute = next((c.minute for c in commits if c.minute >= e.minute), None)
        out.first_reply_minute = next((u.minute for u in user_msgs if u.minute >= e.minute), None)
        later = [d for d in demos if d.minute >= e.minute]
        if later:
            tagged = [r for r in later[-1].data.get("results", []) if r.get("requirement_id") == cb_id]
            out.demo_after = True
            out.tests_total = len(tagged)
            out.tests_passed = sum(1 for r in tagged if r.get("passed"))
        m.curveballs.append(out)

    # Communication
    m.user_messages = len(user_msgs)
    m.customer_messages = sum(1 for e in events if e.type == "customer_message")
    m.silence_pings = sum(1 for e in events if e.type == "silence_ping")
    for e in events:
        if e.type == "customer_message":
            for f in e.data.get("flags") or []:
                m.flag_counts[f] = m.flag_counts.get(f, 0) + 1

    times = [0.0] + [u.minute for u in user_msgs] + [m.duration_min]
    gaps = [(b - a, a) for a, b in zip(times, times[1:])]
    if gaps:
        m.longest_silence, m.longest_silence_start = max(gaps)
        m.longest_silence = round(m.longest_silence, 1)

    # How fast the user answers the customer
    waits, pending = [], None
    for e in events:
        if e.type == "customer_message":
            pending = pending if pending is not None else e.minute
        elif e.type == "user_message" and pending is not None:
            waits.append(e.minute - pending)
            pending = None
    if waits:
        m.avg_reply_minutes = round(sum(waits) / len(waits), 1)
    return m


def communication_score(m: Metrics, persona: Persona) -> float:
    """The deterministic half of the communication score, 0..1."""
    if m.user_messages == 0:
        return 0.0
    s = 1.0
    s -= 0.10 * m.silence_pings
    if m.longest_silence > persona.silence_threshold_min:
        s -= 0.15
    if persona.tech_level == "low":
        s -= 0.05 * m.flags("jargon")
    s -= 0.05 * m.flags("vague")
    s += 0.05 * min(m.clear_updates, 4)
    return max(0.0, min(1.0, s))
