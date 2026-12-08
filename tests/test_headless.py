"""Drive the headless REPL end to end with a fake LLM and scripted input."""

import asyncio

from rich.console import Console

from onsite import events, loader, session
from onsite.engine.conversation import Conversation
from onsite.llm import FakeLLM
from onsite.ui import headless


def test_headless_session(monkeypatch):
    lines = iter(["hi Dana", "/status", "", "what does adj_cd mean?", "/quit"])

    async def fake_input(console, prompt):
        return next(lines)

    async def no_sleep(_):
        return None

    monkeypatch.setattr(headless, "_ainput", fake_input)
    sc, p = loader.get_scenario("claims-triage"), loader.get_persona("dana")
    s = session.create_session(sc, p)
    llm = FakeLLM(scripts={"persona": ["hey!! queue is wild", "hi!", "it's a severity code"]})
    conv = Conversation(s, sc, p, llm, sleep=no_sleep)
    console = Console(record=True, width=120)

    asyncio.run(headless.run(conv, console, debug=True))

    out = console.export_text()
    assert "Dana: hey!! queue is wild" in out
    assert "Dana: it's a severity code" in out
    assert "API calls" in out and "Resume with" in out
    msgs = [e.type for e in events.read_all(s.dir) if e.type.endswith("_message")]
    assert msgs == ["customer_message", "user_message", "customer_message",
                    "user_message", "customer_message"]


def test_headless_exits_cleanly_on_eof(monkeypatch):
    async def eof(console, prompt):
        raise EOFError

    monkeypatch.setattr(headless, "_ainput", eof)
    sc, p = loader.get_scenario("claims-triage"), loader.get_persona("dana")
    s = session.create_session(sc, p)

    async def no_sleep(_):
        return None

    conv = Conversation(s, sc, p, FakeLLM(), sleep=no_sleep)
    console = Console(record=True, width=120)
    asyncio.run(headless.run(conv, console))
    assert "Session saved" in console.export_text()
