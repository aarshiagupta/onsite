"""Create and find sessions under ~/.onsite/sessions/."""

from __future__ import annotations

import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from onsite import config, events, state
from onsite.clock import Clock, SystemClock
from onsite.models import Persona, Scenario, SessionState

WORKSPACE = "workspace"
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
    has_git = _init_git(workspace)

    st = SessionState(
        session_id=session_dir.name,
        scenario_id=scenario.id,
        persona_id=persona.id,
        started_at=now,
        time_limit_minutes=minutes or scenario.time_limit_minutes,
        mood=persona.mood_start,
    )
    session = Session(session_dir, st)
    session.save()
    events.log(session_dir, "session_started", 0.0, scenario=scenario.id, persona=persona.id,
               time_limit_minutes=st.time_limit_minutes, git=has_git)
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
