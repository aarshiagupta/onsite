"""SessionState load/save (state.json). A cache of what the event log says."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

from onsite.models import SessionState

STATE_FILE = "state.json"


def state_path(session_dir: Path) -> Path:
    return session_dir / STATE_FILE


def load(session_dir: Path) -> SessionState:
    return SessionState.model_validate_json(state_path(session_dir).read_text(encoding="utf-8"))


def save(session_dir: Path, state: SessionState) -> None:
    """Atomic write, so a reader in another process never sees half a file."""
    fd, tmp = tempfile.mkstemp(dir=session_dir, prefix=".state-", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(state.model_dump_json(indent=2))
        os.replace(tmp, state_path(session_dir))
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
