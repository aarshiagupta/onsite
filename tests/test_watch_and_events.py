"""Watchers, demo reactions, and the chat pane reacting to other processes."""

import asyncio
import subprocess
import time
from pathlib import Path

from onsite import events, loader, session
from onsite.clock import FakeClock
from onsite.engine import reactions
from onsite.engine.conversation import Conversation
from onsite.engine.director import Director
from onsite.llm import FakeLLM
from onsite.ui.chat_app import ChatApp, Message
from onsite.watch import FileWatcher, GitPoller, is_ignored


async def _no_sleep(_):
    return None


def make_conv(persona="dana", scripts=None, clock=None):
    sc, p = loader.get_scenario("claims-triage"), loader.get_persona(persona)
    clock = clock or FakeClock()
    s = session.create_session(sc, p, clock=clock)
    return Conversation(s, sc, p, FakeLLM(scripts=scripts or {}), clock=clock, sleep=_no_sleep)


DEMO = {
    "passed": 6, "failed": 4, "run_ok": True, "output_exists": True, "holdout_passed": False,
    "results": [
        {"test": "test_columns_are_exact", "requirement_id": "output_format", "passed": True,
         "message": ""},
        {"test": "test_only_open", "requirement_id": "exclude_closed", "passed": False,
         "message": "212 closed claims are in the output"},
        {"test": "test_dupes", "requirement_id": "duplicates", "passed": False,
         "message": "18 of 32 resubmitted claims were graded on an older version"},
        {"test": "test_spanish", "requirement_id": "spanish_notes", "passed": False,
         "message": "22 of 22 injuries mentioned in Spanish notes are not P1"},
        {"test": "test_holdout", "requirement_id": "tomorrows_file", "passed": False,
         "message": "65 closed claims are in the output"},
    ],
}


# --------------------------------------------------------------------------- watchers


def test_ignored_paths():
    assert is_ignored(Path(".git/HEAD")) and is_ignored(Path("out/triaged_claims.csv"))
    assert is_ignored(Path("pkg/__pycache__/x.pyc")) and is_ignored(Path(".venv/bin/python"))
    assert not is_ignored(Path("triage.py")) and not is_ignored(Path("src/rules.py"))


def test_file_watcher_debounces(tmp_path):
    now = [0.0]
    w = FileWatcher(tmp_path, debounce=2.0, clock=lambda: now[0])
    w.touch(tmp_path / "triage.py")
    w.touch(tmp_path / "out" / "x.csv")       # ignored
    w.touch(tmp_path.parent / "elsewhere.py")  # outside the workspace
    now[0] = 1.0
    w.touch(tmp_path / "triage.py")            # still being edited
    now[0] = 2.5
    assert w.flush() == []
    now[0] = 3.0
    assert w.flush() == ["triage.py"]
    assert w.flush() == []


def test_file_watcher_sees_real_edits(tmp_path):
    w = FileWatcher(tmp_path, debounce=0.0)
    w.start()
    try:
        time.sleep(0.3)
        (tmp_path / "rules.py").write_text("x = 1\n")
        for _ in range(50):
            time.sleep(0.1)
            got = w.flush()
            if got:
                break
        assert got == ["rules.py"]
    finally:
        w.stop()


def test_git_poller_reports_new_commits():
    conv = make_conv()
    ws = conv.session.workspace
    poller = GitPoller(ws)
    assert poller.poll() == []  # the initial commit was already there
    (ws / "triage.py").write_text("print('v2')\n")
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@t"]
    subprocess.run(git + ["commit", "-qam", "Skip closed claims"], cwd=ws, check=True)
    new = poller.poll()
    assert [m for _, m in new] == ["Skip closed claims"] and len(new[0][0]) == 40
    assert poller.poll() == []


# --------------------------------------------------------------------------- reactions


def test_demo_reaction_never_leaks_unrevealed_requirements():
    conv = make_conv()
    conv.state.revealed = ["exclude_closed"]
    text = reactions.demo_instruction(conv.scenario, conv.state, DEMO)
    assert "212 closed claims are in the output" in text          # known: specific
    assert "resubmitted" not in text and "Spanish notes are not P1" not in text
    assert "duplicate claims" in text and "the notes field" in text  # unknown: topic only
    assert "fresh export" not in text  # unfired curveball: not mentioned at all
    for r in conv.scenario.hidden_requirements:
        if r.id not in conv.state.revealed:
            assert r.detail.strip() not in text


def test_demo_reaction_describes_a_crash():
    conv = make_conv()
    crash = {"passed": 0, "failed": 10, "run_ok": False, "output_exists": False, "results": []}
    assert "crashed" in reactions.demo_instruction(conv.scenario, conv.state, crash)


def test_clean_demo_does_not_invite_made_up_complaints():
    conv = make_conv()
    clean = {"passed": 10, "failed": 0, "run_ok": True, "output_exists": True,
             "results": [{"test": "t", "requirement_id": "exclude_closed", "passed": True}]}
    text = reactions.demo_instruction(conv.scenario, conv.state, clean)
    assert "happy with it" in text and "bothers you" not in text
    assert "bothers you" in reactions.demo_instruction(conv.scenario, conv.state, DEMO)
    # Failing only a check for a curveball that hasn't happened: nothing for her to see.
    unfired = {"passed": 9, "failed": 1, "run_ok": True, "output_exists": True, "results": [
        {"test": "t", "requirement_id": "no_auto_reject", "passed": False, "message": "x"}]}
    text = reactions.demo_instruction(conv.scenario, conv.state, unfired)
    assert "happy with it" in text and "9 of" not in text


def test_react_to_demo_updates_state_then_curveball_follows():
    conv = make_conv(scripts={"persona": ["hmm, I still see closed ones", "will it work tomorrow?"]})
    conv.log("demo_result", **DEMO)
    reply = asyncio.run(conv.react_to_demo(DEMO))
    assert reply == "hmm, I still see closed ones"
    assert conv.state.demos_run == 1 and conv.state.last_demo["passed"] == 6
    assert conv.state.mood == 75  # 60% is neither good nor bad
    d = Director(conv)
    assert asyncio.run(d.tick()) is None  # spacing after the reaction
    conv.clock.advance(seconds=61)
    assert asyncio.run(d.tick()).action.key == "curveball:tomorrows_file"


# --------------------------------------------------------------------------- chat pane


async def settle(pilot, app, n, tries=150):
    for _ in range(tries):
        await pilot.pause(0.02)
        if len(app.query(Message)) >= n:
            return
    raise AssertionError(f"wanted {n} messages, have {len(app.query(Message))}")


def test_pane_reacts_to_demo_and_end_from_other_processes():
    conv = make_conv(scripts={"persona": ["hi!", "nice, but closed ones are still in there"]})
    app = ChatApp(conv, tick_seconds=60, watch=False)

    async def go():
        async with app.run_test(size=(80, 30)) as pilot:
            await settle(pilot, app, 1)
            events.log(conv.session.dir, "demo_started", 5)      # `onsite demo`
            events.log(conv.session.dir, "demo_result", 6, **DEMO)
            await settle(pilot, app, 3)
            texts = [str(m.render()) for m in app.query(Message)]
            assert "trying out your demo" in texts[1]
            assert "closed ones are still in there" in texts[2]
            session.end_session(conv.session, "user_ended", 7)    # `onsite end`
            await settle(pilot, app, 5)  # "Session over…" then the scorecard line
            msgs = [str(m.render()) for m in app.query(Message)]
            assert app.ended and any("Session over" in t for t in msgs)
            assert "Scorecard:" in msgs[-1] and app.scorecard is not None

    asyncio.run(go())
    assert session.load_session(conv.session.dir).state.ended_reason == "user_ended"
    assert (conv.session.dir / "scorecard.json").is_file()
    assert (conv.session.dir / "transcript.md").is_file()


def test_pane_ends_the_session_after_the_grace_period():
    clock = FakeClock()
    conv = make_conv(scripts={"persona": ["hi!"]}, clock=clock)
    conv.state.time_limit_minutes = 1
    app = ChatApp(conv, tick_seconds=0.05, watch=False)

    async def go():
        async with app.run_test(size=(80, 30)) as pilot:
            await settle(pilot, app, 1)
            conv.state.director_fired += ["warn_10", "warn_0"]  # keep the director quiet
            clock.advance(minutes=6.1)
            for _ in range(100):
                await pilot.pause(0.02)
                if app.ended:
                    break
            assert app.ended

    asyncio.run(go())
    ended = [e for e in events.read_all(conv.session.dir) if e.type == "session_ended"]
    assert ended[0].data == {"reason": "time_up"}


def test_pane_logs_file_changes():
    conv = make_conv(scripts={"persona": ["hi!"]})
    app = ChatApp(conv, tick_seconds=60, watch=True)
    app.file_watcher.debounce = 0.0

    async def go():
        async with app.run_test(size=(80, 30)) as pilot:
            await settle(pilot, app, 1)
            await pilot.pause(0.3)
            (conv.session.workspace / "triage.py").write_text("# rewritten\n")
            for _ in range(100):
                await pilot.pause(0.05)
                changed = [e for e in events.read_all(conv.session.dir)
                           if e.type == "file_changed"]
                if changed:
                    break
            assert changed and changed[0].data["path"] == "triage.py"

    asyncio.run(go())
