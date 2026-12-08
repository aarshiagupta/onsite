"""The Textual chat pane, driven headlessly with Textual's test pilot."""

import asyncio

from textual.containers import VerticalScroll
from textual.widgets import Static

from onsite import events, loader, session
from onsite.clock import FakeClock
from onsite.engine.conversation import Conversation
from onsite.llm import FakeLLM
from onsite.ui.chat_app import ChatApp, Message, countdown


async def _no_sleep(_):
    return None


def make_app(persona="dana", scripts=None, clock=None, minutes=None):
    sc, p = loader.get_scenario("claims-triage"), loader.get_persona(persona)
    clock = clock or FakeClock()
    s = session.create_session(sc, p, clock=clock, minutes=minutes)
    conv = Conversation(s, sc, p, FakeLLM(scripts=scripts or {}), clock=clock, sleep=_no_sleep)
    return ChatApp(conv, tick_seconds=0.05), conv, clock


async def settle(pilot, app, n_messages, tries=100):
    for _ in range(tries):
        await pilot.pause(0.02)
        if len(app.query(Message)) >= n_messages:
            return
    raise AssertionError(f"expected {n_messages} messages, got {len(app.query(Message))}")


def texts(app):
    return [str(m.render()) for m in app.query(Message)]


def test_countdown():
    assert countdown(47.2) == "47:12"
    assert countdown(-3) == "0:00"


def test_opening_then_reply():
    app, conv, _ = make_app(scripts={"persona": ["hey!! queue is wild", "only open ones"]})

    async def go():
        async with app.run_test(size=(70, 30)) as pilot:
            await settle(pilot, app, 1)
            header = str(app.query_one("#header", Static).render())
            assert "Dana Reyes" in header and "found 0/6" in header and "60:00" in header
            await pilot.click("#input")
            await pilot.press(*"which claims count?", "enter")
            await settle(pilot, app, 3)
            got = texts(app)
            assert "hey!! queue is wild" in got[0]
            assert "you" in got[1] and "which claims count?" in got[1]
            assert "only open ones" in got[2]
            assert str(app.query_one("#typing", Static).render()) == ""

    asyncio.run(go())
    kinds = [e.type for e in events.read_all(conv.session.dir) if e.type.endswith("_message")]
    assert kinds == ["customer_message", "user_message", "customer_message"]


def test_director_messages_show_up():
    clock = FakeClock()
    app, conv, _ = make_app(scripts={"persona": ["hi!", "where are we on this?"]},
                            clock=clock, minutes=11)

    async def go():
        async with app.run_test(size=(70, 30)) as pilot:
            await settle(pilot, app, 1)
            clock.advance(seconds=61)  # past the 60s spacing; 10-min warning is due
            await settle(pilot, app, 2)
            assert "where are we on this?" in texts(app)[1]

    asyncio.run(go())
    assert "warn_10" in conv.state.director_fired


def test_resumed_session_shows_history():
    app, conv, _ = make_app(scripts={"persona": ["hello there"]})
    asyncio.run(conv.opening())
    resumed = ChatApp(conv, tick_seconds=60)

    async def go():
        async with resumed.run_test(size=(70, 30)) as pilot:
            await settle(pilot, resumed, 1)
            await pilot.pause(0.1)
            assert len(resumed.query(Message)) == 1  # no second opening
            assert resumed.query_one("#messages", VerticalScroll)

    asyncio.run(go())
