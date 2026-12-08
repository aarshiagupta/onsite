import pytest


@pytest.fixture(autouse=True)
def isolated_onsite_home(tmp_path, monkeypatch):
    """Never touch the real ~/.onsite (sessions, API key) from tests."""
    home = tmp_path / "onsite_home"
    monkeypatch.setenv("ONSITE_HOME", str(home))
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    return home
