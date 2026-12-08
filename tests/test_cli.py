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
    assert "API key" in result.stdout
    assert "onsite replay --sample" in result.stdout


def test_doctor_detects_api_key(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    key_check = next(c for c in run_checks() if c.name == "API key")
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


def test_api_key_file_is_used_when_env_is_unset(isolated_onsite_home):
    from onsite import config

    assert config.api_key() is None and config.api_key_source() is None
    isolated_onsite_home.mkdir(parents=True)
    (isolated_onsite_home / "api_key").write_text("sk-ant-from-file\n")
    assert config.api_key() == "sk-ant-from-file"
    assert config.api_key_source() == "file"


def test_env_key_wins_over_file(isolated_onsite_home, monkeypatch):
    from onsite import config

    isolated_onsite_home.mkdir(parents=True)
    (isolated_onsite_home / "api_key").write_text("sk-ant-from-file")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-from-env")
    assert config.api_key() == "sk-ant-from-env"
    assert config.api_key_source() == "env"


def test_chat_without_key_points_to_sample():
    result = runner.invoke(app, ["chat", "--headless", "--scenario", "claims-triage"])
    assert result.exit_code == 1
    assert "onsite replay --sample" in result.stdout
