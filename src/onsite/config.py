"""Paths, environment variables and model names."""

from __future__ import annotations

import os
from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parent
CONTENT_DIR = PACKAGE_DIR / "content"
SCENARIOS_DIR = CONTENT_DIR / "scenarios"
PERSONAS_DIR = CONTENT_DIR / "personas"
SAMPLE_SESSIONS_DIR = CONTENT_DIR / "sample_sessions"

MIN_PYTHON = (3, 10)

DEFAULT_MODEL_PERSONA = "claude-sonnet-5-5"
DEFAULT_MODEL_JUDGE = "claude-sonnet-5-5"
DEFAULT_MODEL_CLASSIFIER = "claude-haiku-5-5"


def onsite_home() -> Path:
    """Root for all onsite data. Override with ONSITE_HOME (useful in tests)."""
    return Path(os.environ.get("ONSITE_HOME", Path.home() / ".onsite")).expanduser()


def sessions_dir() -> Path:
    return onsite_home() / "sessions"


def api_key_file() -> Path:
    """A private alternative to exporting ANTHROPIC_API_KEY in every shell."""
    return onsite_home() / "api_key"


def api_key_source() -> str | None:
    """Where the key comes from: 'env', 'file', or None if there isn't one."""
    if os.environ.get("ANTHROPIC_API_KEY", "").strip():
        return "env"
    f = api_key_file()
    if f.is_file() and f.read_text(encoding="utf-8").strip():
        return "file"
    return None


def api_key() -> str | None:
    """ANTHROPIC_API_KEY if set, else the contents of ~/.onsite/api_key."""
    key = os.environ.get("ANTHROPIC_API_KEY", "").strip()
    if key:
        return key
    f = api_key_file()
    if f.is_file():
        return f.read_text(encoding="utf-8").strip() or None
    return None


def model_persona() -> str:
    return os.environ.get("ONSITE_MODEL_PERSONA", DEFAULT_MODEL_PERSONA)


def model_judge() -> str:
    return os.environ.get("ONSITE_MODEL_JUDGE", DEFAULT_MODEL_JUDGE)


def model_classifier() -> str:
    return os.environ.get("ONSITE_MODEL_CLASSIFIER", DEFAULT_MODEL_CLASSIFIER)
