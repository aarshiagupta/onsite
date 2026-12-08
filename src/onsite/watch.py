"""Watch the workspace: file edits (watchdog, debounced) and new git commits.

Both are pull-based: the chat app calls flush()/poll() on a timer and logs
whatever they return, so they're easy to test without real timing.
"""

from __future__ import annotations

import subprocess
import threading
import time
from pathlib import Path

from watchdog.events import FileSystemEvent, FileSystemEventHandler
from watchdog.observers import Observer

IGNORED_DIRS = {".git", ".venv", "venv", "__pycache__", "out", "node_modules",
                ".pytest_cache", ".mypy_cache", ".ruff_cache", ".idea", ".vscode"}
IGNORED_SUFFIXES = (".pyc", ".swp", ".swx", "~", ".tmp", ".DS_Store")
DEBOUNCE_SECONDS = 2.0


def is_ignored(rel: Path) -> bool:
    return any(part in IGNORED_DIRS for part in rel.parts) or rel.name.endswith(IGNORED_SUFFIXES)


class FileWatcher(FileSystemEventHandler):
    """Collects changed paths; flush() returns those quiet for DEBOUNCE_SECONDS."""

    def __init__(self, workspace: Path, debounce: float = DEBOUNCE_SECONDS,
                 clock=time.monotonic):
        self.workspace = workspace.resolve()
        self.debounce = debounce
        self.clock = clock
        self._pending: dict[str, float] = {}
        self._lock = threading.Lock()
        self._observer: Observer | None = None

    # watchdog callback (runs on the observer thread)
    def on_any_event(self, event: FileSystemEvent) -> None:
        if event.is_directory or event.event_type in ("opened", "closed_no_write"):
            return
        for raw in (event.src_path, getattr(event, "dest_path", "")):
            if raw:
                self.touch(Path(raw if isinstance(raw, str) else raw.decode()))

    def touch(self, path: Path) -> None:
        try:
            rel = path.resolve().relative_to(self.workspace)
        except ValueError:
            return
        if is_ignored(rel):
            return
        with self._lock:
            self._pending[rel.as_posix()] = self.clock()

    def flush(self) -> list[str]:
        now = self.clock()
        with self._lock:
            ready = sorted(p for p, t in self._pending.items() if now - t >= self.debounce)
            for p in ready:
                del self._pending[p]
        return ready

    def start(self) -> None:
        self._observer = Observer()
        self._observer.schedule(self, str(self.workspace), recursive=True)
        self._observer.daemon = True
        self._observer.start()

    def stop(self) -> None:
        if self._observer is not None:
            self._observer.stop()
            self._observer = None


class GitPoller:
    """Reports commits that weren't there last time."""

    def __init__(self, workspace: Path):
        self.workspace = workspace
        self.seen: set[str] = {sha for sha, _ in self._log()}

    def _log(self) -> list[tuple[str, str]]:
        try:
            out = subprocess.run(
                ["git", "log", "--format=%H%x09%s", "-n", "200"], cwd=self.workspace,
                capture_output=True, text=True, timeout=10,
            )
        except (OSError, subprocess.TimeoutExpired):
            return []
        if out.returncode != 0:
            return []
        pairs = []
        for line in out.stdout.splitlines():
            sha, _, msg = line.partition("\t")
            pairs.append((sha, msg))
        return pairs

    def poll(self) -> list[tuple[str, str]]:
        """New (sha, message) pairs, oldest first."""
        new = [(sha, msg) for sha, msg in self._log() if sha not in self.seen]
        self.seen.update(sha for sha, _ in new)
        return list(reversed(new))
