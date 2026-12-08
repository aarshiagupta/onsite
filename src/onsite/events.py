"""The append-only event log (events.jsonl). Every process writes through append()."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from filelock import FileLock

from onsite.models import Event

EVENTS_FILE = "events.jsonl"
LOCK_TIMEOUT = 10


def events_path(session_dir: Path) -> Path:
    return session_dir / EVENTS_FILE


def _lock(session_dir: Path) -> FileLock:
    return FileLock(str(events_path(session_dir)) + ".lock", timeout=LOCK_TIMEOUT)


def append(session_dir: Path, event: Event) -> Event:
    """Append one event. Safe across processes (chat app, `onsite demo`, `onsite end`)."""
    line = event.to_json_line()
    with _lock(session_dir):
        with events_path(session_dir).open("a", encoding="utf-8") as f:
            f.write(line)
            f.flush()
    return event


def log(session_dir: Path, type: str, minute: float, **data: Any) -> Event:
    return append(session_dir, Event(type=type, minute=round(max(minute, 0.0), 2), data=data))


def _parse(lines: list[str]) -> list[Event]:
    out = []
    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            out.append(Event.from_json_line(line))
        except ValueError:
            continue  # a torn or hand-edited line shouldn't take the session down
    return out


def read_all(session_dir: Path) -> list[Event]:
    path = events_path(session_dir)
    if not path.is_file():
        return []
    return _parse(path.read_text(encoding="utf-8").splitlines())


class Tailer:
    """Yields events appended since the last poll. Only complete lines are consumed."""

    def __init__(self, session_dir: Path, from_start: bool = False):
        self.path = events_path(session_dir)
        self.offset = 0 if from_start or not self.path.is_file() else self.path.stat().st_size

    def poll(self) -> list[Event]:
        if not self.path.is_file():
            return []
        with self.path.open("rb") as f:
            f.seek(self.offset)
            chunk = f.read()
        end = chunk.rfind(b"\n")
        if end < 0:
            return []
        self.offset += end + 1
        return _parse(chunk[: end + 1].decode("utf-8").splitlines())
