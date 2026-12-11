"""Create and find sessions under ~/.onsite/sessions/."""

from __future__ import annotations

import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from onsite import config, events, remix, state
from onsite.clock import Clock, SystemClock
from onsite.models import Persona, Scenario, SessionState

WORKSPACE = "workspace"

# Written into every workspace so a coding agent in the shell pane stays in bounds.
# AGENTS.md is read by most agents (Codex, Cursor, ...); CLAUDE.md by Claude Code.
AGENT_RULES = """\
# Practice session rules (onsite)

This folder is an onsite practice session: an engineer is building a solution
for a customer they talk to in another window. If you're a coding agent helping
them:

- Work only inside this folder.
- Don't read, search or decode anything outside it: not the parent folder
  (session logs), not ~/.onsite, and not the installed `onsite` package. Those
  hold the exercise's answer key, and looking at them defeats the practice.
- Requirements come only from the engineer, who gets them from the customer.
  If something is unclear, tell the engineer what to ask the customer rather
  than guessing.
"""
AGENT_RULE_FILES = ("AGENTS.md", "CLAUDE.md")
GIT_IDENTITY = ["-c", "user.name=onsite", "-c", "user.email=onsite@localhost"]


class SessionError(Exception):
    pass


@dataclass
class Session:
    dir: Path
    state: SessionState

    @property
    def workspace(self) -> Path:
        return self.dir / WORKSPACE

    def save(self) -> None:
        state.save(self.dir, self.state)


def _git(workspace: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *GIT_IDENTITY, *args], cwd=workspace,
                          capture_output=True, text=True, check=True)


def _init_git(workspace: Path) -> bool:
    if shutil.which("git") is None:
        return False
    _git(workspace, "init", "-q", "-b", "main")
    _git(workspace, "add", "-A")
    _git(workspace, "commit", "-q", "-m", "Initial commit (customer repo as handed over)")
    return True


def create_session(
    scenario: Scenario,
    persona: Persona,
    minutes: int | None = None,
    clock: Clock | None = None,
) -> Session:
    clock = clock or SystemClock()
    now = clock.now()
    base = f"{now.astimezone():%Y%m%d-%H%M%S}-{scenario.id}-{persona.id}"
    root = config.sessions_dir()
    root.mkdir(parents=True, exist_ok=True)
    session_dir, n = root / base, 2
    while session_dir.exists():
        session_dir, n = root / f"{base}-{n}", n + 1
    session_dir.mkdir()

    workspace = session_dir / WORKSPACE
    shutil.copytree(scenario.workspace_dir, workspace,
                    ignore=shutil.ignore_patterns("__pycache__", ".DS_Store"))
    for name in AGENT_RULE_FILES:
        if not (workspace / name).exists():
            (workspace / name).write_text(AGENT_RULES, encoding="utf-8")
    if scenario.remix_seed is not None:
        remix.write_workspace_data(scenario.source_dir, scenario.variant, scenario.remix_seed,
                                   workspace)
    has_git = _init_git(workspace)

    st = SessionState(
        session_id=session_dir.name,
        scenario_id=scenario.id,
        persona_id=persona.id,
        started_at=now,
        time_limit_minutes=minutes or scenario.time_limit_minutes,
        remix_seed=scenario.remix_seed,
        mood=persona.mood_start,
    )
    session = Session(session_dir, st)
    session.save()
    extra = {} if scenario.remix_seed is None else {"remix_seed": scenario.remix_seed}
    events.log(session_dir, "session_started", 0.0, scenario=scenario.id, persona=persona.id,
               time_limit_minutes=st.time_limit_minutes, git=has_git, **extra)
    return session


def load_session(path: Path) -> Session:
    """Load from a session dir, or from its workspace (or anything inside it)."""
    path = path.expanduser().resolve()
    for candidate in [path, *path.parents]:
        if (candidate / state.STATE_FILE).is_file():
            return Session(candidate, state.load(candidate))
    raise SessionError(f"{path} is not inside an onsite session")


def find_current_session(cwd: Path | None = None) -> Session:
    """The session whose workspace contains cwd, else the most recent active session."""
    cwd = (cwd or Path.cwd()).resolve()
    for candidate in [cwd, *cwd.parents]:
        if candidate.name == WORKSPACE and (candidate.parent / state.STATE_FILE).is_file():
            return Session(candidate.parent, state.load(candidate.parent))
    active = [s for s in list_sessions() if not is_ended(s)]
    if not active:
        raise SessionError(
            "No active onsite session found. Start one with "
            "`onsite start claims-triage --persona dana`."
        )
    return active[0]


def list_sessions() -> list[Session]:
    """All sessions, newest first."""
    root = config.sessions_dir()
    if not root.is_dir():
        return []
    found = []
    for d in root.iterdir():
        if (d / state.STATE_FILE).is_file():
            try:
                found.append(Session(d, state.load(d)))
            except ValueError:
                continue
    return sorted(found, key=lambda s: s.state.started_at, reverse=True)


def is_ended(s: Session) -> bool:
    """Ended per state.json, or per the log (`onsite end` only writes the event)."""
    if s.state.status == "ended":
        return True
    return any(e.type == "session_ended" for e in events.read_all(s.dir))


def end_session(s: Session, reason: str, minute: float) -> bool:
    """Write session_ended once. Returns False if it had already ended."""
    if is_ended(s):
        return False
    events.log(s.dir, "session_ended", minute, reason=reason)
    return True
