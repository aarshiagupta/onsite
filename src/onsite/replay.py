"""Play a finished session back in the terminal (onsite replay). Needs no API key."""

from __future__ import annotations

import tempfile
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

from rich.console import Console
from rich.markup import escape
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from onsite import config, events, sealed
from onsite.engine import mood as moods
from onsite.engine.prompts import clock
from onsite.models import Event, Persona, Scenario

SAMPLE_NAME = "claims-triage-dana"
DEFAULT_SPEED = 30.0
# Long quiet stretches would stall a sped-up replay (a 20-minute silence is 40 s at 30x),
# so no single gap waits longer than this. The timestamps still show the real gap.
MAX_GAP_SECONDS = 2.5
MIN_GAP_SECONDS = 0.15

# Events that only matter to the scorer or are too noisy to show one by one.
HIDDEN = {"score_generated", "requirement_withheld"}


class ReplayError(Exception):
    pass


def sample_dir() -> Path:
    """Where the sample ships (its files may be sealed: use open_sample to read it)."""
    return config.SAMPLE_SESSIONS_DIR / SAMPLE_NAME


@contextmanager
def open_sample() -> Iterator[Path]:
    """The bundled sample as a readable session folder, for as long as it's needed."""
    with tempfile.TemporaryDirectory(prefix="onsite-sample-") as tmp:
        yield sealed.materialize(sample_dir(), Path(tmp) / SAMPLE_NAME)


def _label(item_id: str) -> str:
    return item_id.replace("_", " ")


@dataclass
class Replayer:
    scenario: Scenario
    persona: Persona
    console: Console
    mood: int = 0
    _files_shown: set[str] = field(default_factory=set)

    def __post_init__(self) -> None:
        self.mood = self.persona.mood_start

    def line(self, e: Event) -> Text | None:
        """One event as a line of output, or None to show nothing."""
        d = e.data
        p = self.persona
        if e.type in HIDDEN:
            return None
        if e.type == "session_started":
            return Text.from_markup(f"[dim]session started · {d.get('time_limit_minutes')} "
                                        "min on the clock[/dim]")
        if e.type == "user_message":
            return Text.from_markup(f"[bold cyan]you[/]  {escape(d.get('text', ''))}")
        if e.type == "customer_message":
            return Text.from_markup(f"[bold magenta]{escape(p.first_name)}[/] "
                                        f"{moods.emoji(self.mood)}  {escape(d.get('text', ''))}")
        if e.type == "requirement_revealed":
            topic = self._topic(d.get("id", ""))
            return Text.from_markup(f"[green]  ✓ found a hidden requirement:[/] "
                                        f"[green]{escape(topic)}[/]")
        if e.type == "mood_changed":
            old, new = int(d.get("from", self.mood)), int(d.get("to", self.mood))
            self.mood = new
            color = "green" if new > old else "red"
            sign = "+" if new >= old else ""
            return Text.from_markup(
                f"[{color}]  mood {sign}{new - old} → {new} {moods.emoji(new)} "
                    f"({escape(d.get('reason', ''))})[/]")
        if e.type == "curveball_fired":
            return Text.from_markup(f"[bold yellow]  ⚡ curveball: "
                                        f"{escape(self._topic(d.get('id', '')))}[/]")
        if e.type == "scope_creep_fired":
            return Text.from_markup(f"[yellow]  ➕ scope creep: "
                                        f"{escape(_label(d.get('id', '')))}[/]")
        if e.type == "design_challenge_fired":
            return Text.from_markup("[yellow]  ? design challenge[/]")
        if e.type == "silence_ping":
            return Text.from_markup(f"[dim red]  … quiet for "
                                        f"{int(d.get('minutes_quiet', 0))} min[/]")
        if e.type == "file_changed":
            path = d.get("path", "")
            if path in self._files_shown:
                return None
            self._files_shown.add(path)
            return Text.from_markup(f"[dim]  ✎ edited {escape(path)}[/dim]")
        if e.type == "git_commit":
            return Text.from_markup(f"[blue]  ● commit {escape(d.get('sha', '')[:7])}[/] "
                                        f"{escape(d.get('message', ''))}")
        if e.type == "demo_started":
            return Text.from_markup("[bold]  ▶ onsite demo[/bold]")
        if e.type == "demo_result":
            if d.get("error"):
                return Text.from_markup(f"[red]  demo failed to run: "
                                            f"{escape(str(d['error']))}[/]")
            passed, failed = int(d.get("passed", 0)), int(d.get("failed", 0))
            total = passed + failed
            color = "green" if total and passed / total >= 0.7 else "yellow"
            hold = "✓" if d.get("holdout_passed") else "✗"
            return Text.from_markup(f"[{color}]  demo: {passed}/{total} checks passed · "
                                        f"held-out file {hold}[/]")
        if e.type == "session_ended":
            return Text.from_markup(f"[dim]session ended "
                                        f"({_label(d.get('reason', ''))})[/dim]")
        return None

    def _topic(self, item_id: str) -> str:
        return self.scenario.topic_of(item_id)


def gap_seconds(prev_minute: float, minute: float, speed: float) -> float:
    real = max(minute - prev_minute, 0.0) * 60.0 / speed
    return min(max(real, MIN_GAP_SECONDS), MAX_GAP_SECONDS)


def play(
    session_dir: Path,
    scenario: Scenario,
    persona: Persona,
    console: Console,
    speed: float = DEFAULT_SPEED,
    instant: bool = False,
    sleep: Callable[[float], None] = time.sleep,
) -> int:
    """Print the timeline; returns how many lines were shown."""
    evs = events.read_all(session_dir)
    if not evs:
        raise ReplayError(f"No events in {session_dir}. Is that a session directory?")
    r = Replayer(scenario, persona, console)
    console.print(Panel.fit(
        f"[bold]{escape(scenario.title)}[/bold]\n"
        f"Customer: {escape(persona.name)}, {escape(persona.role)} "
        f"({escape(persona.difficulty)})",
        title="replay", border_style="magenta"))
    shown, prev = 0, evs[0].minute
    for e in evs:
        text = r.line(e)
        if text is None:
            continue
        if not instant and shown:
            sleep(gap_seconds(prev, e.minute, speed))
        prev = e.minute
        row = Table.grid(padding=(0, 2))
        row.add_column(width=5, justify="right", style="dim", no_wrap=True)
        row.add_column(overflow="fold")
        row.add_row(clock(e.minute), text)
        console.print(row)
        shown += 1
    return shown
