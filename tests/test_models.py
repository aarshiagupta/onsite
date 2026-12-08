import datetime as dt
import textwrap

import pytest

from onsite.loader import ContentError, load_persona_file, load_scenario_dir
from onsite.models import Event, Scenario, SessionState

MIN_SCENARIO = {
    "id": "toy",
    "title": "Toy",
    "difficulty_base": "easy",
    "time_limit_minutes": 30,
    "scenario_date": "2026-12-01",
    "company": {"name": "Acme", "industry": "widgets", "description": "makes widgets"},
    "opening_message_intent": "say hi",
    "hidden_requirements": [
        {"id": "a", "topic": "t", "reveal_when": "asks", "detail": "secret A", "weight": 2},
        {"id": "b", "topic": "t", "reveal_when": "asks", "detail": "secret B"},
    ],
    "curveballs": [
        {
            "id": "cb",
            "trigger": {"type": "event", "event": "demo_result"},
            "message_intent": "x",
            "detail": "y",
        }
    ],
    "demo": {"run": "make run INPUT={input}", "input": "in.csv", "expected_output": "out.csv"},
    "acceptance": {"tests": "acceptance/test_x.py", "holdout_input": "acceptance/h.csv"},
}


def test_scenario_parses_and_defaults():
    s = Scenario.model_validate(MIN_SCENARIO)
    assert s.scenario_date == dt.date(2026, 12, 1)
    assert s.total_requirement_weight == 3
    assert s.curveballs[0].trigger.nth == 1
    assert s.requirement("b").weight == 1


def test_scenario_rejects_id_clash_between_requirement_and_curveball():
    bad = {**MIN_SCENARIO, "curveballs": [{**MIN_SCENARIO["curveballs"][0], "id": "a"}]}
    with pytest.raises(ValueError, match="duplicate"):
        Scenario.model_validate(bad)


def test_scenario_rejects_unknown_trigger_event():
    cb = {**MIN_SCENARIO["curveballs"][0], "trigger": {"type": "event", "event": "nope"}}
    with pytest.raises(ValueError):
        Scenario.model_validate({**MIN_SCENARIO, "curveballs": [cb]})


def test_demo_run_needs_input_placeholder():
    bad = {**MIN_SCENARIO, "demo": {**MIN_SCENARIO["demo"], "run": "make run"}}
    with pytest.raises(ValueError, match="input"):
        Scenario.model_validate(bad)


def test_scenario_paths_need_source_dir(tmp_path):
    s = Scenario.model_validate(MIN_SCENARIO)
    with pytest.raises(RuntimeError):
        _ = s.workspace_dir
    s.source_dir = tmp_path
    assert s.acceptance_tests_path == tmp_path / "acceptance/test_x.py"


def test_event_roundtrip():
    e = Event(minute=4.2, type="user_message", data={"text": "hi"})
    back = Event.from_json_line(e.to_json_line())
    assert back == e
    assert e.to_json_line().endswith("\n")


def test_event_rejects_unknown_type():
    with pytest.raises(ValueError):
        Event(minute=0, type="made_up")


def test_session_state_clock():
    start = dt.datetime(2026, 12, 1, 10, 0, tzinfo=dt.timezone.utc)
    st = SessionState(
        session_id="s", scenario_id="toy", persona_id="dana",
        started_at=start, time_limit_minutes=60, mood=75,
    )
    later = start + dt.timedelta(minutes=12, seconds=30)
    assert st.minutes_elapsed(later) == pytest.approx(12.5)
    assert st.minutes_left(later) == pytest.approx(47.5)
    assert st.minutes_left(start + dt.timedelta(hours=2)) == 0


def test_persona_file_id_must_match_name(tmp_path):
    p = tmp_path / "zed.yaml"
    p.write_text(textwrap.dedent("""
        id: notzed
        name: Zed Q
        role: r
        difficulty: easy
        tech_level: low
        patience: low
        silence_threshold_min: 5
        mood_start: 50
        reveal_policy: on_ask
        style: s
        wants: w
        voice_examples: ["hi"]
    """))
    with pytest.raises(ContentError, match="must match"):
        load_persona_file(p)


def test_persona_errors_are_readable(tmp_path):
    p = tmp_path / "zed.yaml"
    p.write_text("id: zed\nname: Zed\nmood_start: 400\n")
    with pytest.raises(ContentError) as exc:
        load_persona_file(p)
    msg = str(exc.value)
    assert "zed.yaml" in msg and "mood_start" in msg and "role" in msg


def test_scenario_dir_sets_source(tmp_path):
    import yaml

    (tmp_path / "scenario.yaml").write_text(yaml.safe_dump(MIN_SCENARIO))
    s = load_scenario_dir(tmp_path)
    assert s.workspace_dir == tmp_path / "workspace"
