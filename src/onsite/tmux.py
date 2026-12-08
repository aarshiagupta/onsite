"""Build the two-pane tmux layout: chat on the left, the user's shell on the right."""

from __future__ import annotations

import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

from onsite import config

PASS_THROUGH_ENV = ["ONSITE_HOME", "ONSITE_MODEL_PERSONA", "ONSITE_MODEL_JUDGE",
                    "ONSITE_MODEL_CLASSIFIER"]


class TmuxError(Exception):
    pass


def available() -> bool:
    return shutil.which("tmux") is not None


def session_name(session_dir: Path) -> str:
    # tmux targets can't contain "." or ":".
    return "onsite-" + session_dir.name.replace(".", "-").replace(":", "-")


def write_shim(session_dir: Path) -> Path:
    """A bin/ dir with an `onsite` that runs this exact install, so `onsite demo`
    works in the shell pane even when onsite was installed with `uv add`."""
    bin_dir = session_dir / "bin"
    bin_dir.mkdir(exist_ok=True)
    shim = bin_dir / "onsite"
    shim.write_text(f'#!/bin/sh\nexec {shlex.quote(sys.executable)} -m onsite "$@"\n')
    shim.chmod(0o755)
    return bin_dir


def chat_command(session_dir: Path) -> str:
    """The left pane's command. Keeps the pane open if the chat exits or crashes."""
    run = shlex.join([sys.executable, "-m", "onsite", "chat", "--session", str(session_dir)])
    return (f"{run}; echo; echo '[chat closed: press Enter to close this pane]'; read _")


def _env_flags(names: list[str], extra: dict[str, str] | None = None) -> list[str]:
    flags = []
    for n in names:
        if os.environ.get(n):
            flags += ["-e", f"{n}={os.environ[n]}"]
    for k, v in (extra or {}).items():
        flags += ["-e", f"{k}={v}"]
    return flags


def build_commands(
    name: str,
    workspace: Path,
    chat_cmd: str,
    chat_title: str,
    shell_path_prefix: Path | None = None,
    socket: str | None = None,
) -> list[list[str]]:
    """The tmux invocations that create the layout (pure, so it's testable)."""
    t = ["tmux"] + (["-L", socket] if socket else [])
    ws = str(workspace)
    shell_env: dict[str, str] = {}
    if shell_path_prefix is not None:
        shell_env["PATH"] = f"{shell_path_prefix}:{os.environ.get('PATH', '')}"
    # The chat pane needs the key when it only lives in this process's env. The
    # shell pane never gets it from us, so a coding agent there won't pick it up.
    chat_env = _env_flags(PASS_THROUGH_ENV)
    if config.api_key_source() == "env":
        chat_env += ["-e", f"ANTHROPIC_API_KEY={config.api_key()}"]
    return [
        t + ["new-session", "-d", "-s", name, "-x", "220", "-y", "55", "-c", ws,
             *_env_flags(PASS_THROUGH_ENV, shell_env)],
        t + ["set-option", "-t", name, "mouse", "on"],
        t + ["set-option", "-t", name, "pane-border-status", "top"],
        t + ["set-option", "-t", name, "pane-border-format", " #{pane_title} "],
        t + ["set-option", "-t", name, "status-left", " onsite "],
        t + ["set-option", "-t", name, "status-right",
             " run `onsite demo` to show your work · `onsite end` to finish · click to switch panes "],
        t + ["set-option", "-t", name, "status-right-length", "100"],
        t + ["select-pane", "-t", f"{name}:0.0", "-T", f"your shell · {workspace.name}"],
        t + ["split-window", "-h", "-b", "-l", "42%", "-t", f"{name}:0.0", "-c", ws,
             *chat_env, chat_cmd],
        t + ["select-pane", "-t", f"{name}:0.0", "-T", chat_title],
    ]


def launch(
    session_dir: Path,
    workspace: Path,
    chat_title: str,
    attach: bool = True,
    chat_cmd: str | None = None,
    socket: str | None = None,
) -> str:
    if not available():
        raise TmuxError("tmux is not installed")
    name = session_name(session_dir)
    shim = write_shim(session_dir)
    cmds = build_commands(name, workspace, chat_cmd or chat_command(session_dir), chat_title,
                          shell_path_prefix=shim, socket=socket)
    # A tmux server started from here would copy our env into every pane.
    env = {k: v for k, v in os.environ.items() if k != "ANTHROPIC_API_KEY"}
    for cmd in cmds:
        proc = subprocess.run(cmd, capture_output=True, text=True, env=env)
        if proc.returncode != 0:
            raise TmuxError(f"`{shlex.join(cmd[:4])} …` failed: {proc.stderr.strip()}")
    if attach:
        t = ["tmux"] + (["-L", socket] if socket else [])
        verb = "switch-client" if os.environ.get("TMUX") else "attach-session"
        subprocess.call(t + [verb, "-t", name], env=env)
    return name
