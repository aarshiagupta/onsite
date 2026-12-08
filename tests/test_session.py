import subprocess
import threading

import pytest

from onsite import events, loader, session, state
from onsite.clock import FakeClock
from onsite.models import Event


@pytest.fixture
def new_session():
    return session.create_session(
        loader.get_scenario("claims-triage"), loader.get_persona("dana"), clock=FakeClock()
    )


def test_events_roundtrip(tmp_path):
    events.log(tmp_path, "user_message", 1.234, text="hi")
    events.append(tmp_path, Event(minute=2, type="customer_message", data={"text": "yo"}))
    got = events.read_all(tmp_path)
    assert [e.type for e in got] == ["user_message", "customer_message"]
    assert got[0].minute == 1.23 and got[0].data == {"text": "hi"}


def test_events_skip_garbage_lines(tmp_path):
    events.log(tmp_path, "user_message", 0, text="a")
    with events.events_path(tmp_path).open("a") as f:
        f.write("not json\n\n")
    events.log(tmp_path, "user_message", 0, text="b")
    assert [e.data["text"] for e in events.read_all(tmp_path)] == ["a", "b"]


def test_concurrent_appends_never_interleave(tmp_path):
    def writer(tag):
        for i in range(50):
            events.log(tmp_path, "file_changed", 0, path=f"{tag}-{i}" + "x" * 500)

    threads = [threading.Thread(target=writer, args=(t,)) for t in "abcd"]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(events.read_all(tmp_path)) == 200


def test_tailer_sees_only_new_complete_lines(tmp_path):
    events.log(tmp_path, "user_message", 0, text="old")
    tail = events.Tailer(tmp_path)
    assert tail.poll() == []
    events.log(tmp_path, "demo_started", 1)
    with events.events_path(tmp_path).open("a") as f:
        f.write('{"partial": ')  # another process mid-write
    assert [e.type for e in tail.poll()] == ["demo_started"]
    assert tail.poll() == []


def test_create_session_sets_everything_up(new_session):
    s = new_session
    assert (s.workspace / "triage.py").is_file()
    assert (s.workspace / "data" / "claims.csv").is_file()
    assert not (s.workspace / "acceptance").exists()
    log = subprocess.run(["git", "log", "--oneline"], cwd=s.workspace,
                         capture_output=True, text=True, check=True).stdout
    assert len(log.strip().splitlines()) == 1

    assert state.load(s.dir).mood == 75
    assert s.state.time_limit_minutes == 60
    first = events.read_all(s.dir)[0]
    assert first.type == "session_started" and first.data["persona"] == "dana"
    assert "claims-triage-dana" in s.dir.name


def test_two_sessions_in_the_same_second_get_distinct_dirs():
    sc, p, clock = loader.get_scenario("claims-triage"), loader.get_persona("dana"), FakeClock()
    a = session.create_session(sc, p, clock=clock)
    b = session.create_session(sc, p, clock=clock)
    assert a.dir != b.dir


def test_find_session_from_inside_workspace(new_session):
    deep = new_session.workspace / "out"
    assert session.find_current_session(deep).dir == new_session.dir
    assert session.load_session(deep).dir == new_session.dir


def test_find_session_falls_back_to_latest_active(new_session, tmp_path):
    assert session.find_current_session(tmp_path).dir == new_session.dir
    new_session.state.status = "ended"
    new_session.save()
    with pytest.raises(session.SessionError, match="onsite start"):
        session.find_current_session(tmp_path)
