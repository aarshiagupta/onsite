"""The content that ships with onsite must load and be internally consistent."""

import pytest
from typer.testing import CliRunner

from onsite import loader
from onsite.cli import app

runner = CliRunner(env={"COLUMNS": "200"})


def test_shipped_personas_load():
    personas = loader.load_personas()
    assert set(personas) == {"dana", "marcus", "priya"}
    assert personas["dana"].first_name == "Dana"
    assert personas["marcus"].reveal_policy == "on_justified_ask"
    assert personas["priya"].behaviors.scope_creep
    assert personas["priya"].behaviors.early_demo_request_min == 20
    for p in personas.values():
        assert p.skill, f"{p.id} needs a skill for `onsite list`"


def test_shipped_scenarios_load():
    scenarios = loader.load_scenarios()
    s = scenarios["claims-triage"]
    assert [r.id for r in s.hidden_requirements] == [
        "exclude_closed", "priority_rule", "output_format",
        "adj_cd_meaning", "spanish_notes", "duplicates",
    ]
    assert s.total_requirement_weight == 8
    assert s.curveball("tomorrows_file").trigger.type == "event"
    assert s.source_dir is not None and s.source_dir.name == "claims_triage"


def test_get_scenario_accepts_folder_spelling():
    assert loader.get_scenario("claims_triage").id == "claims-triage"


def test_get_unknown_ids_give_friendly_errors():
    with pytest.raises(loader.ContentError, match="Available: dana, marcus, priya"):
        loader.get_persona("bob")
    with pytest.raises(loader.ContentError, match="onsite list"):
        loader.get_scenario("nope")


def test_list_shows_everything():
    result = runner.invoke(app, ["list"])
    assert result.exit_code == 0, result.stdout
    for text in ["claims-triage", "Dana Reyes", "Marcus Chen", "Priya Natarajan",
                 "onsite start claims-triage --persona dana"]:
        assert text in result.stdout


def test_customer_facing_details_never_mention_grading():
    """Details become facts the customer can say, so no grader vocabulary in them."""
    banned = ("acceptance", "holdout", "held-out", "test", "grader", "scor")
    for s in loader.load_scenarios().values():
        texts = [r.detail for r in s.hidden_requirements] + [c.detail for c in s.curveballs]
        texts += [c.message_intent for c in s.curveballs] + list(s.public_facts)
        for t in texts:
            assert not any(b in t.lower() for b in banned), t
