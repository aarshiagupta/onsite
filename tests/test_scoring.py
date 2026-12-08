"""Metrics from a fixture event log, the judge's grounding, and the scorecard."""

import asyncio
import json

import pytest
from typer.testing import CliRunner

from onsite import events, loader, session
from onsite.cli import app
from onsite.clock import FakeClock
from onsite.llm import FakeLLM
from onsite.models import Event
from onsite.scoring import judge as judging
from onsite.scoring import scorecard as scoring
from onsite.scoring.metrics import communication_score, compute

SC = loader.get_scenario("claims-triage")
DANA = loader.get_persona("dana")


def ev(minute, type, **data):
    return Event(minute=minute, type=type, data=data)


def demo(minute, passed, results):
    return ev(minute, "demo_result", passed=passed, failed=len(results) - passed,
              holdout_passed=False, results=results)


def result(req, ok):
    return {"test": f"t_{req}", "requirement_id": req, "passed": ok, "message": "m"}


FIXTURE = [
    ev(0, "session_started"),
    ev(0.1, "customer_message", text="hey!! queue is wild", proactive=True, reason="opening"),
    ev(2.0, "user_message", text="hi Dana! how does your team decide what's urgent today?"),
    ev(2.1, "requirement_revealed", id="priority_rule"),
    ev(2.2, "customer_message", text="injuries first", proactive=False, reason="reply",
       flags=["good_question"]),
    ev(4.0, "user_message", text="which claims count? does closed stuff matter?"),
    ev(4.1, "requirement_revealed", id="exclude_closed"),
    ev(4.2, "customer_message", text="open + pending only", flags=["good_question"]),
    ev(10.0, "user_message", text="update: parsing done, rules next"),
    ev(10.1, "customer_message", text="super", flags=["clear_update"]),
    ev(25.0, "curveball_fired", id="no_auto_reject"),
    ev(25.1, "customer_message", text="legal says...", proactive=True,
       reason="curveball:no_auto_reject"),
    ev(32.0, "silence_ping", minutes_quiet=22),
    ev(33.0, "user_message", text="got it, routing lawyer claims to a human now"),
    ev(37.0, "git_commit", sha="a" * 40, message="Send attorney claims to humans"),
    demo(40.0, 7, [result("output_format", True), result("output_format", True),
                   result("exclude_closed", True), result("duplicates", False),
                   result("adj_cd_meaning", True), result("spanish_notes", False),
                   result("priority_rule", True), result("priority_rule", True),
                   result("no_auto_reject", True), result("tomorrows_file", False)]),
    ev(45.0, "session_ended", reason="user_ended"),
]


def test_metrics_from_fixture():
    m = compute(FIXTURE, SC, DANA)
    assert m.duration_min == 45.0 and m.ended_reason == "user_ended"
    assert m.found == ["exclude_closed", "priority_rule"]
    assert m.discovery_score == pytest.approx(3 / 8)  # weights 1 + 2 of 8
    assert m.solution_score == 0.7 and m.demos_run == 1 and not m.holdout_passed
    (cb,) = m.curveballs
    assert cb.id == "no_auto_reject" and cb.adapt_minutes == 12.0  # 25 -> commit at 37
    assert cb.demo_after and cb.test_score == 1.0
    assert m.longest_silence == 23.0 and m.longest_silence_start == 10.0
    assert m.silence_pings == 1 and m.clear_updates == 1 and m.user_messages == 4
    assert m.avg_reply_minutes is not None


def test_metrics_with_no_demo_and_no_messages():
    m = compute([ev(0, "session_started"), ev(30, "session_ended", reason="time_up")], SC, DANA)
    assert m.solution_score == 0 and m.last_demo is None and m.found == []
    assert communication_score(m, DANA) == 0.0


def test_judge_drops_quotes_that_were_never_said():
    verdict = {
        "discovery": {"score": 4, "summary": "s", "tip": "t", "moments": [
            {"minute": 1, "quote": "how does your team decide what's urgent today?", "note": "n"},
            {"minute": 1, "quote": "I asked about duplicates", "note": "made up"},
        ]},
        "curveball": {"score": 3, "summary": "s", "tip": "t", "moments": []},
        "communication": {"score": 2, "summary": "s", "tip": "t", "moments": [
            {"minute": 0, "quote": "injuries first", "note": "that's the customer"},
        ]},
        "best_moment": {"minute": 0, "quote": "routing lawyer claims to a human", "note": "n"},
        "top_tip": "update more",
    }
    llm = FakeLLM(scripts={"judge": [json.dumps(verdict)]})
    m = compute(FIXTURE, SC, DANA)
    v = asyncio.run(judging.judge(llm, FIXTURE, SC, DANA, m))
    assert [mo.quote for mo in v.discovery.moments] == [
        "how does your team decide what's urgent today?"]
    assert v.discovery.moments[0].minute == 2.0  # corrected to the real line
    assert v.communication.moments == []
    assert v.best_moment.minute == 33.0
    prompt = llm.calls_of("judge")[0].prompt
    assert "MISSED" in prompt and "(curveball: no_auto_reject)" in prompt


def test_judge_garbage_returns_none():
    m = compute(FIXTURE, SC, DANA)
    assert asyncio.run(judging.judge(FakeLLM(scripts={"judge": ["nope"]}),
                                     FIXTURE, SC, DANA, m)) is None


def _session_with(evs):
    s = session.create_session(SC, DANA, clock=FakeClock())
    for e in evs[1:]:
        events.append(s.dir, e)
    return s


def test_scorecard_without_judge():
    s = _session_with(FIXTURE)
    card = asyncio.run(scoring.finalize(s.dir, SC, DANA, None, 45))
    heads = {d.key: d.headline for d in card.dimensions}
    assert heads["discovery"].startswith("2/6 requirements found (missed: output format")
    assert heads["solution"] == "7/10 checks passed · held-out file: ✗"
    assert heads["curveball"] == 'adapted to "claims where a lawyer is involved" in 12 min'
    assert heads["communication"].startswith("went quiet for 23 min at 0:10")
    assert 0 < card.overall < 100 and not card.judged and card.top_tip
    assert {mi.id for mi in card.missed} == {"output_format", "adj_cd_meaning",
                                             "spanish_notes", "duplicates"}
    for name in ("scorecard.json", "scorecard.md", "transcript.md"):
        assert (s.dir / name).is_file()
    assert "**you** `0:02`: hi Dana!" in (s.dir / "transcript.md").read_text()
    assert events.read_all(s.dir)[-1].type == "score_generated"
    assert scoring.load(s.dir).overall == card.overall


def test_scorecard_with_judge_and_closing_message():
    s = _session_with(FIXTURE)
    verdict = {
        "discovery": {"score": 3, "summary": "asked early", "tip": "ask about columns",
                      "moments": []},
        "curveball": {"score": 5, "summary": "fast", "tip": "keep it up", "moments": []},
        "communication": {"score": 2, "summary": "long silence", "tip": "update every 10 min",
                          "moments": [{"minute": 10, "quote": "update: parsing done",
                                       "note": "clear"}]},
        "best_moment": {"minute": 2, "quote": "how does your team decide what's urgent today?",
                        "note": "great opener"},
        "top_tip": "Send a one-line update every ~10 min.",
    }
    llm = FakeLLM(scripts={"judge": [json.dumps(verdict)],
                           "persona": ["Dana: this is super helpful!! just wish I'd heard more"]})
    card = asyncio.run(scoring.finalize(s.dir, SC, DANA, llm, 45))
    assert card.judged and card.closing_message.startswith("this is super helpful")
    assert card.best_moment.quote.startswith("how does your team")
    assert card.top_tip == "Send a one-line update every ~10 min."
    out = scoring.to_markdown(card)
    assert "## Communication" in out and "update: parsing done" in out


def test_overall_reweights_without_curveballs():
    dims = [scoring.Dimension(key="discovery", name="D", weight=0.3, score=1.0, headline=""),
            scoring.Dimension(key="solution", name="S", weight=0.3, score=0.0, headline=""),
            scoring.Dimension(key="curveball", name="C", weight=0.2, score=None, headline=""),
            scoring.Dimension(key="communication", name="M", weight=0.2, score=1.0, headline="")]
    assert scoring.overall(dims) == round(100 * 0.5 / 0.8)
    assert scoring.bar(0.6) == "███░░" and scoring.bar(None) == "·····"


def test_score_cli_works_without_a_key():
    s = _session_with(FIXTURE)
    runner = CliRunner(env={"COLUMNS": "200"})
    first = runner.invoke(app, ["score", str(s.dir)])
    assert first.exit_code == 0, first.stdout
    assert "SCORECARD" in first.stdout and "metrics only" in first.stdout
    again = runner.invoke(app, ["score", str(s.dir)])  # reads the saved scorecard
    assert "SCORECARD" in again.stdout and "metrics only" not in again.stdout.split("SCORECARD")[0]
