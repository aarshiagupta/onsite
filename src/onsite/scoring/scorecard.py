"""Assemble, render and save the scorecard (SPEC 9)."""

from __future__ import annotations

import datetime as dt
from pathlib import Path

from pydantic import BaseModel, Field
from rich.console import Group
from rich.markup import escape
from rich.table import Table
from rich.text import Text

from onsite import events, state
from onsite.engine.prompts import Turn, clock
from onsite.engine.responder import Responder
from onsite.llm import LLMClient, LLMError
from onsite.models import Event, Persona, Scenario, utcnow
from onsite.scoring import judge as judging
from onsite.scoring.metrics import Metrics, communication_score, compute

WEIGHTS = {"discovery": 0.30, "solution": 0.30, "curveball": 0.20, "communication": 0.20}
NAMES = {"discovery": "Discovery", "solution": "Solution", "curveball": "Curveball",
         "communication": "Communication"}
FALLBACK_TIPS = {
    "discovery": "Before building, ask which records count, what each odd column means, "
                 "and exactly what format the output needs.",
    "solution": "Run `onsite demo` early and often; the customer's feedback tells you what's broken.",
    "curveball": "When the customer changes the rules, acknowledge it, say how you'll handle "
                 "it, and commit the fix with a message that names it.",
    "communication": "Send a one-line update every ~10 minutes, even if it's \"still on it\".",
}


class Moment(BaseModel):
    minute: float
    quote: str
    note: str = ""


class Dimension(BaseModel):
    key: str
    name: str
    weight: float
    score: float | None  # 0..1, None = not applicable
    headline: str
    summary: str = ""
    moments: list[Moment] = Field(default_factory=list)
    tip: str = ""


class Missed(BaseModel):
    id: str
    topic: str
    detail: str


class Scorecard(BaseModel):
    session_id: str
    scenario_id: str
    scenario_title: str
    persona_id: str
    persona_name: str
    difficulty: str
    duration_min: float
    ended_reason: str | None
    overall: int
    dimensions: list[Dimension]
    missed: list[Missed] = Field(default_factory=list)
    best_moment: Moment | None = None
    top_tip: str = ""
    closing_message: str = ""
    judged: bool = False
    generated_at: dt.datetime = Field(default_factory=utcnow)

    @property
    def first_name(self) -> str:
        return self.persona_name.split()[0]


# --------------------------------------------------------------------------- build


def _label(item_id: str) -> str:
    return item_id.replace("_", " ")


def _moments(fb) -> list[Moment]:
    return [Moment(**mo.model_dump()) for mo in fb.moments] if fb else []


def _dimensions(m: Metrics, scenario: Scenario, persona: Persona,
                v: judging.Verdict | None) -> list[Dimension]:
    n = len(scenario.hidden_requirements)
    missed = ", ".join(_label(i) for i in m.missed)
    disc = Dimension(
        key="discovery", name="Discovery", weight=WEIGHTS["discovery"], score=m.discovery_score,
        headline=f"{len(m.found)}/{n} requirements found" + (f" (missed: {missed})" if missed else ""),
        summary=v.discovery.summary if v else "", moments=_moments(v.discovery if v else None),
        tip=v.discovery.tip if v else "",
    )

    if m.last_demo is None:
        sol_head = "no demo run"
    else:
        total = m.last_demo.get("passed", 0) + m.last_demo.get("failed", 0)
        sol_head = (f"{m.last_demo.get('passed', 0)}/{total} checks passed · held-out file: "
                    f"{'✓' if m.holdout_passed else '✗'}")
    sol = Dimension(key="solution", name="Solution", weight=WEIGHTS["solution"],
                    score=m.solution_score, headline=sol_head)

    if not m.curveballs:
        cb = Dimension(key="curveball", name="Curveball", weight=WEIGHTS["curveball"],
                       score=None, headline="no curveballs fired")
    else:
        tests = sum(c.test_score for c in m.curveballs) / len(m.curveballs)
        jfb = v.curveball if v else None
        score = 0.5 * tests + 0.5 * (jfb.score - 1) / 4 if jfb else tests
        parts = []
        for c in m.curveballs:
            if c.adapt_minutes is None:
                parts.append(f'never responded to "{c.label}"')
            elif c.demo_after and c.test_score == 1:
                parts.append(f'adapted to "{c.label}" in {c.adapt_minutes:g} min')
            elif c.demo_after:
                parts.append(f'responded to "{c.label}" in {c.adapt_minutes:g} min, '
                             "but its checks still fail")
            else:
                parts.append(f'responded to "{c.label}" in {c.adapt_minutes:g} min, '
                             "no demo since")
        cb = Dimension(key="curveball", name="Curveball", weight=WEIGHTS["curveball"],
                       score=score, headline="; ".join(parts),
                       summary=jfb.summary if jfb else "", moments=_moments(jfb),
                       tip=jfb.tip if jfb else "")

    det = communication_score(m, persona)
    cfb = v.communication if v else None
    com_score = 0.5 * det + 0.5 * (cfb.score - 1) / 4 if cfb else det
    if m.user_messages == 0:
        com_head = "never sent a message"
    elif m.longest_silence >= persona.silence_threshold_min:
        com_head = (f"went quiet for {m.longest_silence:.0f} min at "
                    f"{clock(m.longest_silence_start)}")
    else:
        updates = m.clear_updates
        com_head = (f"{updates} clear update{'s' if updates != 1 else ''}, "
                    f"longest quiet stretch {m.longest_silence:.0f} min")
    if m.silence_pings:
        com_head += f" · pinged {m.silence_pings}x"
    com = Dimension(key="communication", name="Communication", weight=WEIGHTS["communication"],
                    score=com_score, headline=com_head, summary=cfb.summary if cfb else "",
                    moments=_moments(cfb), tip=cfb.tip if cfb else "")

    dims = [disc, sol, cb, com]
    for d in dims:
        if not d.tip and d.score is not None and d.score < 0.8:
            d.tip = FALLBACK_TIPS[d.key]
    return dims


def overall(dims: list[Dimension]) -> int:
    live = [d for d in dims if d.score is not None]
    weight = sum(d.weight for d in live)
    return round(100 * sum(d.score * d.weight for d in live) / weight) if weight else 0


def _turns(evs: list[Event]) -> list[Turn]:
    return [Turn("user" if e.type == "user_message" else "customer", e.data.get("text", ""),
                 e.minute) for e in evs if e.type in ("user_message", "customer_message")]


async def closing_message(llm: LLMClient, evs: list[Event], scenario: Scenario,
                          persona: Persona, m: Metrics, mood_value: int) -> str:
    known = list(scenario.public_facts)
    known += [scenario.requirement(r).detail for r in m.found]
    known += [scenario.curveball(c.id).detail for c in m.curveballs]
    demo = ("they never showed you a demo" if m.last_demo is None else
            f"their last demo got about {m.solution_score:.0%} of what you need right")
    instruction = (
        "The session is over. In one or two sentences, tell them honestly how you feel about "
        f"how it went overall. To draw on: {demo}; they asked about {len(m.found)} of the "
        f"{len(scenario.hidden_requirements)} things you needed; their longest quiet stretch "
        f"was {m.longest_silence:.0f} minutes. Stay in character."
    )
    try:
        r = Responder(llm, persona, scenario.company)
        return await r.reply(known, _turns(evs), mood_value, 0, instruction=instruction)
    except LLMError:
        return ""


async def build(session_dir: Path, scenario: Scenario, persona: Persona,
                llm: LLMClient | None) -> Scorecard:
    evs = events.read_all(session_dir)
    st = state.load(session_dir)
    m = compute(evs, scenario, persona)
    verdict = await judging.judge(llm, evs, scenario, persona, m) if llm else None
    closing = (await closing_message(llm, evs, scenario, persona, m, st.mood)) if llm else ""
    dims = _dimensions(m, scenario, persona, verdict)

    weakest = min((d for d in dims if d.score is not None), key=lambda d: d.score)
    best = None
    if verdict and verdict.best_moment:
        best = Moment(**verdict.best_moment.model_dump())
    return Scorecard(
        session_id=st.session_id, scenario_id=scenario.id, scenario_title=scenario.label,
        persona_id=persona.id, persona_name=persona.name, difficulty=persona.difficulty,
        duration_min=m.duration_min, ended_reason=m.ended_reason, overall=overall(dims),
        dimensions=dims,
        missed=[Missed(id=r, topic=scenario.requirement(r).topic,
                       detail=" ".join(scenario.requirement(r).detail.split())) for r in m.missed],
        best_moment=best,
        top_tip=(verdict.top_tip if verdict else "") or FALLBACK_TIPS[weakest.key],
        closing_message=closing, judged=verdict is not None,
    )


# --------------------------------------------------------------------------- output


def bar(score: float | None, width: int = 5) -> str:
    if score is None:
        return "·" * width
    filled = round(max(0.0, min(1.0, score)) * width)
    return "█" * filled + "░" * (width - filled)


def render(sc: Scorecard, detail: bool = True) -> Group:
    t = []
    t.append(Text.from_markup(
        f"[bold]SCORECARD[/bold] · {sc.scenario_id} · {sc.first_name} ({sc.difficulty}) · "
        f"{sc.duration_min:.0f} min"))
    rows = Table.grid(padding=(0, 2))
    rows.add_column(no_wrap=True)
    rows.add_column(no_wrap=True)
    rows.add_column()
    for d in sc.dimensions:
        color = "dim" if d.score is None else \
            "green" if d.score >= 0.75 else "yellow" if d.score >= 0.45 else "red"
        rows.add_row(d.name, Text(bar(d.score), style=color), Text(d.headline))
    color = "green" if sc.overall >= 75 else "yellow" if sc.overall >= 50 else "red"
    rows.add_row("Overall", Text(f"{sc.overall}/100", style=f"bold {color}"), "")
    t.append(Text(""))
    t.append(rows)
    notes = Table.grid(padding=(0, 2))
    notes.add_column(no_wrap=True, min_width=12)
    notes.add_column()
    if sc.best_moment:
        notes.add_row("Best moment",
                      Text(f'{clock(sc.best_moment.minute)} "{sc.best_moment.quote}"'))
    if sc.top_tip:
        notes.add_row("Tip", Text(sc.top_tip))
    if notes.row_count:
        t.append(Text(""))
        t.append(notes)
    if sc.closing_message:
        t.append(Text(""))
        t.append(Text.from_markup(f'[bold magenta]{sc.first_name}:[/] '
                                  f'"{escape(sc.closing_message)}"'))
    if detail:
        if sc.missed:
            t.append(Text(""))
            t.append(Text.from_markup("[bold]What you missed[/bold]"))
            for mi in sc.missed:
                t.append(Text.from_markup(f"  • [bold]{escape(mi.topic)}[/bold]: "
                                          f"{escape(mi.detail)}"))
        for d in sc.dimensions:
            if not (d.summary or d.moments or d.tip):
                continue
            t.append(Text(""))
            t.append(Text.from_markup(f"[bold]{d.name}[/bold]"
                                      + (f"  [dim]{escape(d.summary)}[/dim]" if d.summary else "")))
            for mo in d.moments:
                t.append(Text.from_markup(f'  {clock(mo.minute)} "{escape(mo.quote)}"'
                                          + (f" [dim]{escape(mo.note)}[/dim]" if mo.note else "")))
            if d.tip:
                t.append(Text.from_markup(f"  [cyan]Tip:[/cyan] {escape(d.tip)}"))
        if not sc.judged:
            t.append(Text(""))
            t.append(Text.from_markup("[dim]Judge unavailable: scores are from metrics only.[/dim]"))
    return Group(*t)


def to_markdown(sc: Scorecard) -> str:
    lines = [f"# Scorecard · {sc.scenario_title}", "",
             f"**{sc.persona_name}** ({sc.difficulty}) · {sc.duration_min:.0f} min · "
             f"**{sc.overall}/100**", "",
             "| Dimension | Score | |", "|---|---|---|"]
    for d in sc.dimensions:
        s = "n/a" if d.score is None else f"{round(d.score * 100)}%"
        lines.append(f"| {d.name} | {s} | {d.headline} |")
    lines.append("")
    if sc.best_moment:
        lines.append(f"**Best moment** {clock(sc.best_moment.minute)}: "
                     f"\"{sc.best_moment.quote}\"  ")
    if sc.top_tip:
        lines.append(f"**Tip** {sc.top_tip}")
    if sc.closing_message:
        lines += ["", f"> **{sc.first_name}:** {sc.closing_message}"]
    if sc.missed:
        lines += ["", "## What you missed", ""]
        lines += [f"- **{mi.topic}**: {mi.detail}" for mi in sc.missed]
    for d in sc.dimensions:
        if d.summary or d.moments or d.tip:
            lines += ["", f"## {d.name}", ""]
            if d.summary:
                lines.append(d.summary)
                lines.append("")
            lines += [f"- {clock(mo.minute)} \"{mo.quote}\": {mo.note}" for mo in d.moments]
            if d.tip:
                lines.append(f"- **Tip:** {d.tip}")
    return "\n".join(lines) + "\n"


def transcript_markdown(evs: list[Event], scenario: Scenario, persona: Persona) -> str:
    lines = [f"# Transcript · {scenario.label}", "",
             f"Customer: {persona.name}, {persona.role}", ""]
    for e in evs:
        t, d = clock(e.minute), e.data
        if e.type == "user_message":
            lines.append(f"**you** `{t}`: {d.get('text', '')}  ")
        elif e.type == "customer_message":
            lines.append(f"**{persona.first_name}** `{t}`: {d.get('text', '')}  ")
        elif e.type == "curveball_fired":
            lines.append(f"*`{t}` curveball: {scenario.topic_of(d['id'])}*  ")
        elif e.type == "git_commit":
            lines.append(f"*`{t}` commit {d.get('sha', '')[:7]}: {d.get('message', '')}*  ")
        elif e.type == "demo_result" and not d.get("error"):
            lines.append(f"*`{t}` demo: {d.get('passed')}/"
                         f"{d.get('passed', 0) + d.get('failed', 0)} checks passed*  ")
        elif e.type == "session_ended":
            lines.append(f"*`{t}` session ended ({d.get('reason')})*  ")
    return "\n".join(lines) + "\n"


def write(session_dir: Path, sc: Scorecard, scenario: Scenario, persona: Persona) -> None:
    (session_dir / "scorecard.json").write_text(sc.model_dump_json(indent=2), encoding="utf-8")
    (session_dir / "scorecard.md").write_text(to_markdown(sc), encoding="utf-8")
    (session_dir / "transcript.md").write_text(
        transcript_markdown(events.read_all(session_dir), scenario, persona), encoding="utf-8")


def load(session_dir: Path) -> Scorecard | None:
    path = session_dir / "scorecard.json"
    if not path.is_file():
        return None
    return Scorecard.model_validate_json(path.read_text(encoding="utf-8"))


async def finalize(session_dir: Path, scenario: Scenario, persona: Persona,
                   llm: LLMClient | None, minute: float) -> Scorecard:
    """Score a finished session, save every file, and log score_generated."""
    sc = await build(session_dir, scenario, persona, llm)
    write(session_dir, sc, scenario, persona)
    events.log(session_dir, "score_generated", minute, overall=sc.overall, judged=sc.judged)
    return sc
