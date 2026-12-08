from typer.testing import CliRunner

from onsite import __version__
from onsite.cli import app, run_checks

runner = CliRunner(env={"COLUMNS": "200"})


def test_version():
    result = runner.invoke(app, ["--version"])
    assert result.exit_code == 0
    assert __version__ in result.stdout


def test_doctor_runs_without_api_key(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    result = runner.invoke(app, ["doctor"])
    assert result.exit_code == 0
    assert "ANTHROPIC_API_KEY" in result.stdout
    assert "onsite replay --sample" in result.stdout


def test_doctor_detects_api_key(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    key_check = next(c for c in run_checks() if c.name == "ANTHROPIC_API_KEY")
    assert key_check.ok


def test_doctor_detects_missing_tmux(monkeypatch):
    import shutil

    real_which = shutil.which
    monkeypatch.setattr(
        "onsite.cli.shutil.which",
        lambda name: None if name == "tmux" else real_which(name),
    )
    tmux_check = next(c for c in run_checks() if c.name == "tmux")
    assert not tmux_check.ok
    assert "tmux" in tmux_check.fix


def test_list_runs():
    result = runner.invoke(app, ["list"])
    assert result.exit_code == 0
