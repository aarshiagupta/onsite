import asyncio
import json

import pytest

from onsite import events, loader, session
from onsite.clock import FakeClock
from onsite.engine import mood, prompts, reveal
from onsite.engine.conversation import Conversation, typing_delay
from onsite.engine.responder import clean_reply
from onsite.llm import FakeLLM


async def _no_sleep(_):
    return None


def make_conv(persona_id="dana", scripts=None, clock=None):
    sc, p = loader.get_scenario("claims-triage"), loader.get_persona(persona_id)
    clock = clock or FakeClock()
    s = session.create_session(sc, p, clock=clock)
    llm = FakeLLM(scripts=scripts or {})
    return Conversation(s, sc, p, llm, clock=clock, sleep=_no_sleep), llm


def cls(*triggered, flags=()):
    return json.dumps({
        "triggered": [{"id": i, "confidence": c, "justified": j} for i, c, j in triggered],
        "flags": list(flags),
    })


def run(coro):
    return asyncio.run(coro)


# --------------------------------------------------------------------------- leak safety


def test_persona_never_sees_unrevealed_requirements():
    """The must-have test (SPEC 6.1/12): across a scripted conversation, no
    persona prompt contains the detail of a requirement not yet revealed."""
    script = [
        cls(),                                                   # small talk
        cls(("exclude_closed", 0.9, False)),                     # reveal 1
        cls(("priority_rule", 0.5, False), ("adj_cd_meaning", 0.8, False)),  # 1 below threshold
        cls(("output_format", 0.95, False), ("spanish_notes", 0.7, True)),
        cls(flags=["clear_update"]),
        cls(("not_a_real_id", 0.99, True)),                      # junk is ignored
    ]
    conv, llm = make_conv(scripts={"classifier": script})
    sc = conv.scenario
    secrets = {r.id: r.detail.strip() for r in sc.hidden_requirements}
    curveball_secrets = [c.detail.strip() for c in sc.curveballs]

    def check_last_persona_prompt():
        prompt = llm.calls_of("persona")[-1].prompt
        for rid, detail in secrets.items():
            if rid in conv.state.revealed:
                assert detail in prompt, f"{rid} was revealed but isn't in the prompt"
            else:
                assert detail not in prompt, f"LEAK: unrevealed {rid} in persona prompt"
        for detail in curveball_secrets:
            assert detail not in prompt, "LEAK: unfired curveball detail in persona prompt"

    run(conv.opening())
    check_last_persona_prompt()
    for msg in ["hi Dana!", "do closed claims matter?", "what's adj_cd? how do you rank?",
                "where does the output go? any spanish notes?", "update: parser done",
                "anything else?"]:
        run(conv.handle_user_message(msg))
        check_last_persona_prompt()

    assert conv.state.revealed == ["exclude_closed", "adj_cd_meaning", "output_format",
                                   "spanish_notes"]
    # The classifier never gets details either: only ids, topics and reveal conditions.
    for call in llm.calls_of("classifier"):
        for detail in [*secrets.values(), *curveball_secrets]:
            assert detail not in call.prompt


def test_newly_revealed_detail_is_flagged_for_the_persona():
    conv, llm = make_conv(scripts={"classifier": [cls(("duplicates", 0.9, False))]})
    result = run(conv.handle_user_message("are there duplicate claim ids?"))
    assert result.revealed == ["duplicates"]
    assert "They just asked about something you do know" in llm.calls_of("persona")[-1].prompt


def test_justified_ask_policy_withholds_then_reveals():
    script = [cls(("adj_cd_meaning", 0.9, False)), cls(("adj_cd_meaning", 0.9, True))]
    conv, llm = make_conv("marcus", scripts={"classifier": script})
    detail = conv.scenario.requirement("adj_cd_meaning").detail.strip()

    r1 = run(conv.handle_user_message("what is adj_cd?"))
    assert r1.revealed == [] and r1.withheld == ["adj_cd_meaning"]
    prompt = llm.calls_of("persona")[-1].prompt
    assert "Ask why they need to know" in prompt and "the adj_cd column" in prompt
    assert detail not in prompt

    r2 = run(conv.handle_user_message("I need it to rank severity correctly"))
    assert r2.revealed == ["adj_cd_meaning"]
    assert conv.state.withheld == []
    types = [e.type for e in events.read_all(conv.session.dir)]
    assert types.count("requirement_withheld") == 1 and types.count("requirement_revealed") == 1


# --------------------------------------------------------------------------- pipeline


def test_turn_writes_events_and_state():
    conv, _ = make_conv(scripts={
        "classifier": [cls(("exclude_closed", 0.8, False), flags=["good_question"])],
        "persona": ["hey!! queue is wild", "Dana: only open + pending matter 🙏"],
    })
    clock = conv.clock
    assert run(conv.opening()) == "hey!! queue is wild"
    assert run(conv.opening()) is None  # only once
    clock.advance(minutes=3)
    result = run(conv.handle_user_message("  which claims should I include?  "))

    assert result.reply == "only open + pending matter 🙏"
    assert [m.reason for m in result.mood_changes] == ["asked a good question"]
    evs = events.read_all(conv.session.dir)
    assert [e.type for e in evs] == [
        "session_started", "customer_message", "user_message",
        "requirement_revealed", "mood_changed", "customer_message",
    ]
    assert evs[1].data == {"text": "hey!! queue is wild", "proactive": True, "reason": "opening"}
    assert evs[2].minute == 3.0 and evs[2].data["text"] == "which claims should I include?"
    assert evs[4].data == {"from": 75, "to": 79, "reason": "asked a good question"}

    saved = session.load_session(conv.session.dir).state
    assert saved.revealed == ["exclude_closed"] and saved.mood == 79
    assert saved.last_user_message_minute == 3.0


def test_bad_classifier_output_never_breaks_the_turn():
    conv, _ = make_conv(scripts={"classifier": ["not json at all"]})
    result = run(conv.handle_user_message("hello?"))
    assert result.revealed == [] and result.classification.error
    assert result.reply


def test_resumed_conversation_keeps_transcript():
    conv, llm = make_conv()
    run(conv.opening())
    run(conv.handle_user_message("first"))
    again = Conversation(conv.session, conv.scenario, conv.persona, llm,
                         clock=conv.clock, sleep=_no_sleep)
    assert [t.speaker for t in again.transcript] == ["customer", "user", "customer"]
    assert again.has_started


def test_typing_delay_is_bounded():
    assert typing_delay("") == 1.5
    assert typing_delay("x" * 45) == pytest.approx(2.5)
    assert typing_delay("x" * 10_000) == 7.0


def test_clean_reply():
    dana = loader.get_persona("dana")
    assert clean_reply('Dana: "super, thanks!"', dana) == "super, thanks!"
    assert clean_reply("[0:12] Dana Reyes: ok", dana) == "ok"
    assert clean_reply("  hi  ", dana) == "hi"


# --------------------------------------------------------------------------- classifier parsing


def test_parse_is_lenient():
    c = reveal.parse(json.dumps({
        "triggered": [
            {"id": "a", "confidence": 1.7, "justified": True},
            {"id": "a", "confidence": 0.2, "justified": False},
            {"id": "zzz", "confidence": 0.9, "justified": True},
            {"id": "b", "confidence": "high"},
        ],
        "flags": ["jargon", "made_up", "jargon"],
    }), {"a", "b"})
    assert [(t.id, t.confidence) for t in c.triggered] == [("a", 1.0)]
    assert c.flags == ["jargon"]


def test_decide_threshold_and_policy():
    c = reveal.Classification([reveal.Triggered("a", 0.6, False),
                               reveal.Triggered("b", 0.59, True),
                               reveal.Triggered("c", 0.9, True)])
    assert reveal.decide(c, "on_ask") == (["a", "c"], [])
    assert reveal.decide(c, "on_justified_ask") == (["c"], ["a"])


# --------------------------------------------------------------------------- mood


def test_mood_emoji_and_clamp():
    assert [mood.emoji(m) for m in (100, 75, 74, 55, 54, 35, 34, 15, 14, 0)] == \
        ["😄", "😄", "🙂", "🙂", "😐", "😐", "😕", "😕", "😠", "😠"]
    assert mood.clamp(-5) == 0 and mood.clamp(130) == 100


def test_jargon_only_bothers_non_technical_personas():
    dana, marcus = loader.get_persona("dana"), loader.get_persona("marcus")
    assert mood.flag_effects(["jargon"], dana) == [mood.JARGON_EFFECT]
    assert mood.flag_effects(["jargon"], marcus) == []
    assert [d for d, _ in mood.flag_effects(["vague", "clear_update"], marcus)] == [-3, 5]


def test_silence_and_demo_effects():
    assert mood.silence_penalty(loader.get_persona("priya")) == -12
    assert mood.silence_penalty(loader.get_persona("dana")) == -5
    assert mood.demo_effect(0.7)[0] == 10
    assert mood.demo_effect(0.5) is None
    assert mood.demo_effect(0.39)[0] == -10


def test_mood_clamps_in_conversation():
    conv, _ = make_conv()
    conv.state.mood = 98
    change = conv.change_mood(5, "x")
    assert change.new == 100
    assert conv.change_mood(5, "x") is None  # already maxed: no event


def test_classifier_is_told_which_topics_await_a_reason():
    script = [cls(("adj_cd_meaning", 0.9, False)), cls()]
    conv, llm = make_conv("marcus", scripts={"classifier": script})
    run(conv.handle_user_message("what is adj_cd?"))
    run(conv.handle_user_message("I need it to rank severity"))
    def awaiting(call):
        topics = json.loads(call.prompt.split("Topics:\n", 1)[1])
        return [t["id"] for t in topics if t.get("awaiting_reason")]

    first, second = llm.calls_of("classifier")
    assert awaiting(first) == []
    assert awaiting(second) == ["adj_cd_meaning"]


def test_sanity_flags_drop_over_applied_flags():
    from onsite.engine.reveal import sanity_flags

    assert sanity_flags(["clear_update"], "what do the p1-p4 levels mean?") == []
    assert sanity_flags(["vague", "good_question"], "is SV3 most severe?") == ["good_question"]
    assert sanity_flags(["clear_update"], "thanks!") == []
    kept = "it now drops closed claims. does that match what you need?"
    assert sanity_flags(["clear_update"], kept) == ["clear_update"]
    assert sanity_flags(["vague"], "working on it") == ["vague"]


def test_emoji_is_throttled_in_code():
    from onsite.engine.responder import throttle_emoji

    assert throttle_emoji("ok sounds good 🙏", ["hi there"]) == "ok sounds good 🙏"
    assert throttle_emoji("ok sounds good 🙏", ["hey 😊", "sure"]) == "ok sounds good"
    assert throttle_emoji("got it 👍🏽, thanks", ["yes 🙌"]) == "got it, thanks"
    assert throttle_emoji("P1 → P2 ✓", ["yes 🙌"]) == "P1 → P2 ✓"
    assert throttle_emoji("sounds good 👍 What about blanks?", ["ok 🙏"]) == \
        "sounds good. What about blanks?"
    assert throttle_emoji("looks right 🙌 injuries on top", ["ok 🙏"]) == \
        "looks right, injuries on top"


def test_persona_prompt_never_mentions_the_meeting_on_every_reply():
    p = loader.get_persona("dana")
    text = prompts.responder_situation(p, [], 80, "fine", 8, [], [], None)
    assert "extra brief" in text and "meeting in about" not in text
