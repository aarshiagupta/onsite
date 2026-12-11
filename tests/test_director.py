"""Director timing with an injectable clock (SPEC 12)."""

import asyncio

from onsite import events, loader, session
from onsite.clock import FakeClock
from onsite.engine.conversation import Conversation
from onsite.engine.director import Director
from onsite.llm import FakeLLM


async def _no_sleep(_):
    return None


def setup(persona_id="dana", minutes=None):
    sc, p = loader.get_scenario("claims-triage"), loader.get_persona(persona_id)
    clock = FakeClock()
    s = session.create_session(sc, p, minutes=minutes, clock=clock)
    llm = FakeLLM()
    conv = Conversation(s, sc, p, llm, clock=clock, sleep=_no_sleep)
    return Director(conv), conv, clock, llm


def tick(d):
    return asyncio.run(d.tick())


def at(clock, conv, minute):
    """Move the fake clock to `minute` after session start."""
    clock.advance(seconds=(minute - conv.minute()) * 60)


def talk(conv, text="still on it"):
    asyncio.run(conv.handle_user_message(text))


def types(conv):
    return [e.type for e in events.read_all(conv.session.dir)]


def test_time_curveball_fires_at_its_minute_and_joins_known_facts():
    d, conv, clock, llm = setup()
    detail = conv.scenario.curveball("no_auto_reject").detail.strip()
    for m in (5, 10, 15):  # keep talking so silence pings stay out of the way
        at(clock, conv, m)
        talk(conv)
    at(clock, conv, 24.9)
    assert tick(d) is None
    at(clock, conv, 25)
    fired = tick(d)
    assert fired.action.key == "curveball:no_auto_reject"
    assert "legal" in llm.calls_of("persona")[-1].prompt
    assert detail in "\n".join(conv.known_facts())
    assert "curveball_fired" in types(conv)
    assert tick(d) is None  # never twice


def test_event_curveball_waits_for_nth_event():
    d, conv, clock, _ = setup()
    assert tick(d) is None
    conv.log("demo_result", passed=3, failed=7)
    fired = tick(d)
    assert fired.action.key == "curveball:tomorrows_file"


def test_scope_creep_only_for_personas_that_do_it():
    d, conv, clock, _ = setup("priya")
    at(clock, conv, 15)
    keys = [a.key for a in d.due()]
    assert "scope:fraud_flag" in keys
    d2, conv2, clock2, _ = setup("dana")
    at(clock2, conv2, 40)
    assert not [a for a in d2.due() if a.key.startswith("scope:")]


def test_design_challenges_only_for_marcus():
    d, conv, clock, _ = setup("marcus")
    at(clock, conv, 20)
    assert "design:0" in [a.key for a in d.due()]
    d2, conv2, clock2, _ = setup("priya")
    at(clock2, conv2, 45)
    assert not [a for a in d2.due() if a.key.startswith("design:")]


def test_priya_asks_for_an_early_demo():
    d, conv, clock, _ = setup("priya")
    at(clock, conv, 19)
    talk(conv)
    assert "early_demo" not in [a.key for a in d.due()]
    at(clock, conv, 20)
    assert "early_demo" in [a.key for a in d.due()]


def test_silence_ping_respects_threshold_and_window():
    d, conv, clock, _ = setup("dana")  # 20 min threshold, high patience: -5
    at(clock, conv, 19.9)
    assert tick(d) is None
    at(clock, conv, 20)
    fired = tick(d)
    assert fired.action.key == "silence"
    assert conv.state.mood == 70
    at(clock, conv, 30)
    fired = tick(d)  # the 25-min curveball is due; a second ping is not
    assert fired.action.key == "curveball:no_auto_reject"
    assert types(conv).count("silence_ping") == 1
    at(clock, conv, 40)
    assert tick(d).action.key == "silence"
    assert types(conv).count("silence_ping") == 2


def test_user_message_resets_silence_and_drops_a_stale_ping():
    d, conv, clock, _ = setup("dana")
    at(clock, conv, 20)
    conv.state.last_proactive_at = clock.now()  # spacing blocks firing right now
    assert [a.key for a in d.due()] == ["silence"]
    talk(conv, "update: parsing works")
    clock.advance(seconds=61)
    assert tick(d) is None  # the queued ping was no longer valid
    assert "silence_ping" not in types(conv)


def test_spacing_queues_the_second_message():
    d, conv, clock, _ = setup("priya", minutes=60)
    at(clock, conv, 21)  # silence (10 min), scope creep (15) and early demo (20) all due
    first = tick(d)
    assert first is not None and len(d.queue) >= 2
    clock.advance(seconds=30)
    assert tick(d) is None
    clock.advance(seconds=30)
    assert tick(d) is not None


def test_time_warnings():
    d, conv, clock, _ = setup("dana", minutes=30)
    at(clock, conv, 15)
    talk(conv)
    at(clock, conv, 20)
    keys = [a.key for a in d.due()]
    assert "warn_10" in keys and "warn_0" not in keys
    at(clock, conv, 30)
    assert "warn_0" in [a.key for a in d.due()]
    assert not d._silence_due()  # no pings once time is up


def test_fired_items_survive_a_restart():
    d, conv, clock, llm = setup("dana")
    conv.log("demo_result", passed=1, failed=9)
    tick(d)
    reloaded = session.load_session(conv.session.dir)
    conv2 = Conversation(reloaded, conv.scenario, conv.persona, llm, clock=clock, sleep=_no_sleep)
    assert "curveball:tomorrows_file" not in [a.key for a in Director(conv2).due()]


def test_demo_hint_halfway_and_near_the_end_only_without_a_demo():
    d, conv, clock, _ = setup()
    assert d.hint() is None
    at(clock, conv, 30)
    assert "onsite demo" in d.hint()
    assert d.hint() is None                      # once per stage
    at(clock, conv, 50)
    assert "onsite demo" in d.hint()
    at(clock, conv, 55)
    assert d.hint() is None


def test_no_demo_hint_once_they_have_demoed():
    d, conv, clock, _ = setup()
    conv.state.demos_run = 1
    at(clock, conv, 55)
    assert d.hint() is None


def test_session_schedule_moves_the_curveball():
    d, conv, clock, _ = setup()
    conv.state.schedule = {"curveball:no_auto_reject": 12.0}
    for m in (5, 10):
        at(clock, conv, m)
        talk(conv)
    at(clock, conv, 11.9)
    assert tick(d) is None
    at(clock, conv, 12)
    assert tick(d).action.key == "curveball:no_auto_reject"


def test_planned_schedules_vary_and_stay_in_bounds():
    import random

    sc = loader.get_scenario("claims-triage")
    plans = [session.plan_schedule(sc, 45, random.Random(i)) for i in range(40)]
    assert set(plans[0]) == {"curveball:no_auto_reject", "scope:fraud_flag",
                             "scope:board_dashboard", "challenge:0", "challenge:1"}
    lawyer = {p["curveball:no_auto_reject"] for p in plans}
    assert len(lawyer) > 5
    assert all(session.EARLIEST <= m <= 45 * session.LATEST for p in plans for m in p.values())


def test_cli_sessions_vary_timing_and_save_it():
    sc, p = loader.get_scenario("claims-triage"), loader.get_persona("priya")
    s = session.create_session(sc, p, clock=FakeClock(), vary_timing=True)
    assert "curveball:no_auto_reject" in session.load_session(s.dir).state.schedule
