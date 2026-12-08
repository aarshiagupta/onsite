"""Injectable clocks, so timing logic (director, silence pings) is testable."""

from __future__ import annotations

import datetime as dt
from typing import Protocol

from onsite.models import utcnow


class Clock(Protocol):
    def now(self) -> dt.datetime: ...


class SystemClock:
    def now(self) -> dt.datetime:
        return utcnow()


class FakeClock:
    """A clock that only moves when told to."""

    def __init__(self, start: dt.datetime | None = None):
        self._now = start or dt.datetime(2026, 12, 1, 9, 0, tzinfo=dt.timezone.utc)

    def now(self) -> dt.datetime:
        return self._now

    def advance(self, minutes: float = 0, seconds: float = 0) -> None:
        self._now += dt.timedelta(minutes=minutes, seconds=seconds)
