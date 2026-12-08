import shutil
import subprocess
import uuid

import pytest
from typer.testing import CliRunner

from onsite import events, loader, session, tmux
from onsite.cli import app

runner = CliRunner(env={"COLUMNS": "200"})


@pytest.fixture
def dana_session():
    return session.create_session(loader.get_scenario("claims-triage"), loader.get_persona("dana"))


def test_build_commands_layout(tmp_path):
    cmds = tmux.build_commands("onsite-x", tmp_path, "CHAT", "💬 Dana", shell_path_prefix=tmp_path)
    joined = [" ".join(c) for c in cmds]
    assert joined[0].startswith("tmux new-session -d -s onsite-x")
    assert any("split-window -h -b -l 42%" in j and j.endswith("CHAT") for j in joined)
    assert any("mouse on" in j for j in joined)
    assert f"PATH={tmp_path}:" in joined[0]


def test_api_key_from_env_only_goes_to_the_chat_pane(tmp_path, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-secret")
    cmds = tmux.build_commands("onsite-x", tmp_path, "CHAT", "t")
    new_session = " ".join(cmds[0])
    split = next(" ".join(c) for c in cmds if "split-window" in c)
    assert "sk-ant-secret" not in new_session
    assert "ANTHROPIC_API_KEY=sk-ant-secret" in split


def test_shim_runs_this_install(dana_session):
    bin_dir = tmux.write_shim(dana_session.dir)
    out = subprocess.run([str(bin_dir / "onsite"), "--version"], capture_output=True, text=True)
    assert out.returncode == 0 and "onsite" in out.stdout


@pytest.mark.skipif(shutil.which("tmux") is None, reason="tmux not installed")
def test_launch_creates_two_panes(dana_session):
    sock = f"onsite-test-{uuid.uuid4().hex[:8]}"
    try:
        name = tmux.launch(dana_session.dir, dana_session.workspace, "💬 Dana Reyes",
                           attach=False, chat_cmd="sleep 30", socket=sock)
        panes = subprocess.run(
            ["tmux", "-L", sock, "list-panes", "-t", name, "-F",
             "#{pane_index}|#{pane_title}|#{pane_current_path}|#{pane_current_command}"],
            capture_output=True, text=True, check=True,
        ).stdout.strip().splitlines()
        assert len(panes) == 2
        left, right = (p.split("|") for p in panes)
        assert left[1] == "💬 Dana Reyes" and left[3] == "sleep"
        assert right[1].startswith("your shell")
        assert right[2] == str(dana_session.workspace.resolve())
    finally:
        subprocess.run(["tmux", "-L", sock, "kill-server"], capture_output=True)


def test_start_without_key_is_friendly():
    result = runner.invoke(app, ["start", "claims-triage"])
    assert result.exit_code == 1 and "onsite replay --sample" in result.stdout


def test_start_without_tmux_is_friendly(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-x")
    monkeypatch.setattr(tmux, "available", lambda: False)
    result = runner.invoke(app, ["start", "claims-triage"])
    assert result.exit_code == 1 and "install tmux" in result.stdout.lower()


def test_end_from_inside_workspace(dana_session, monkeypatch):
    monkeypatch.chdir(dana_session.workspace / "data")
    result = runner.invoke(app, ["end"])
    assert result.exit_code == 0, result.stdout
    assert "Session ended" in result.stdout
    ended = [e for e in events.read_all(dana_session.dir) if e.type == "session_ended"]
    assert len(ended) == 1 and ended[0].data == {"reason": "user_ended"}
    again = runner.invoke(app, ["end"])
    assert "already ended" in again.stdout


def test_end_with_no_session_is_friendly(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["end"])
    assert result.exit_code == 1 and "onsite start" in result.stdout
