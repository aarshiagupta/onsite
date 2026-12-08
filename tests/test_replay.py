"""onsite replay: the bundled sample and the user's own sessions, with no API key."""

import io
import os

from rich.console import Console
from typer.testing import CliRunner

from onsite import events, loader, replay, session
from onsite.cli import app
from onsite.clock import FakeClock
from onsite.scoring import scorecard

runner = CliRunner(env={"COLUMNS": "200"})


def test_sample_ships_with_the_package():
    with replay.open_sample() as d:
        for name in ("events.jsonl", "scorecard.json", "transcript.md"):
            assert (d / name).is_file(), name
        evs = events.read_all(d)
        assert evs[0].type == "session_started"
        assert {"curveball_fired", "demo_result", "git_commit", "mood_changed"} <= {
            e.type for e in evs}
        assert scorecard.load(d).persona_id == "dana"


def test_replay_sample_needs_no_api_key():
    assert "ANTHROPIC_API_KEY" not in os.environ  # conftest removes it
    result = runner.invoke(app, ["replay", "--sample", "--instant"])
    assert result.exit_code == 0, result.stdout
    out = result.stdout
    assert "Dana" in out and "you" in out
    assert "curveball" in out and "demo:" in out and "commit" in out
    assert "SCORECARD" in out and "Overall" in out


def test_replay_paces_by_speed_and_caps_long_gaps():
    sc, p = loader.get_scenario("claims-triage"), loader.get_persona("dana")
    waits: list[float] = []
    console = Console(file=io.StringIO(), width=120)
    with replay.open_sample() as d:
        shown = replay.play(d, sc, p, console, speed=30, sleep=waits.append)
    assert shown > 10 and len(waits) == shown - 1
    assert all(replay.MIN_GAP_SECONDS <= w <= replay.MAX_GAP_SECONDS for w in waits)
    assert replay.gap_seconds(0, 1, speed=30) == 2.0          # one minute at 30x
    assert replay.gap_seconds(0, 20, speed=30) == replay.MAX_GAP_SECONDS

    waits.clear()
    with replay.open_sample() as d:
        replay.play(d, sc, p, console, instant=True, sleep=waits.append)
    assert waits == []


def test_replay_own_session_without_scorecard_shows_metrics_only(tmp_path):
    sc, p = loader.get_scenario("claims-triage"), loader.get_persona("dana")
    s = session.create_session(sc, p, clock=FakeClock())
    events.log(s.dir, "customer_message", 0.1, text="hey! the export is in data/claims.csv")
    events.log(s.dir, "user_message", 1.0, text="do closed claims matter?")
    events.log(s.dir, "requirement_revealed", 1.0, id="exclude_closed")
    events.log(s.dir, "session_ended", 5.0, reason="user_ended")

    result = runner.invoke(app, ["replay", str(s.dir), "--instant"])
    assert result.exit_code == 0, result.stdout
    assert "do closed claims matter?" in result.stdout
    assert "which claims should be included" in result.stdout  # the topic, by name
    assert "SCORECARD" in result.stdout
    assert not (s.dir / "scorecard.json").exists()  # replay never writes


def test_replay_argument_errors(tmp_path):
    assert runner.invoke(app, ["replay"]).exit_code == 1
    assert runner.invoke(app, ["replay", "--sample", str(tmp_path)]).exit_code == 1
    missing = runner.invoke(app, ["replay", str(tmp_path / "nope")])
    assert missing.exit_code == 1 and "No session" in missing.stdout
    empty = runner.invoke(app, ["replay", str(tmp_path)])
    assert empty.exit_code == 1 and "no session events" in empty.stdout
