"""Remix: one seed changes the names, codes, thresholds and timing consistently
across the customer's facts, the workspace data and the hidden tests."""

import csv
import json
import shutil
import sys
from pathlib import Path

import pytest

from onsite import config, demo, events, loader, remix, sealed, session
from onsite.clock import FakeClock

FIXTURES = Path(__file__).parent / "fixtures"
MAKE_ENV = {"PYTHON": sys.executable}
SCENARIOS = {
    # scenario -> (solution file in the workspace, reference, checks in a full pass)
    "claims-triage": ("triage.py", FIXTURES / "reference_triage.py", 10),
    "medical-bills": ("review.py", FIXTURES / "reference_review.py", 11),
    "claim-assignment": ("assign.py", FIXTURES / "reference_assign.py", 11),
    "storm-fast-track": ("fast_track.py", FIXTURES / "reference_fast_track.py", 11),
}
# The renamed column in each scenario's main input.
COLUMN = {"claims-triage": "sev_col", "medical-bills": "units_col", "claim-assignment": None,
          "storm-fast-track": None}
SEEDS = [1001, 4242, 7777]


def _yaml_dump(sc) -> str:
    return json.dumps(sc.model_dump(mode="json"))


def test_render_fills_placeholders_and_rejects_unknown_ones():
    assert remix.render("over {{ age_days }} days, {{x}}", {"age_days": 45, "x": "y"}) == \
        "over 45 days, y"
    with pytest.raises(remix.RemixError, match="nope"):
        remix.render("{{nope}}", {})


@pytest.mark.parametrize("scenario_id", SCENARIOS)
def test_original_is_unchanged_and_fully_rendered(scenario_id):
    sc = loader.get_scenario(scenario_id)
    assert sc.remix_seed is None and sc.label == sc.title
    assert sc.variant == remix.default_variant(sc.source_dir)
    assert "{{" not in _yaml_dump(sc)
    # The shipped answer key was generated from the same default values.
    key = json.loads(sealed.read_text(sc.acceptance_tests_path.parent / "variant.json"))
    assert key == sc.variant


@pytest.mark.parametrize("scenario_id", SCENARIOS)
def test_seeds_pick_varied_but_repeatable_variants(scenario_id):
    d = loader.get_scenario(scenario_id).source_dir
    assert remix.variant_for(d, 1234) == remix.variant_for(d, 1234)
    variants = [remix.variant_for(d, s) for s in range(1000, 1060)]
    for key in variants[0]:
        assert len({json.dumps(v[key]) for v in variants}) > 1, f"{key} never changes"


@pytest.mark.parametrize("scenario_id", SCENARIOS)
def test_remixed_scenario_uses_the_variant_everywhere(scenario_id):
    sc = loader.get_scenario(scenario_id, 4242)
    assert sc.remix_seed == 4242 and "remix #4242" in sc.label
    dumped = _yaml_dump(sc)
    assert "{{" not in dumped
    v = sc.variant
    assert sc.demo.expected_output == f"out/{v['output_file']}"
    timed = [c.trigger.at_minute for c in sc.curveballs if c.trigger.type == "time"]
    assert timed == [v[k] for k in v if k.endswith("_minute")]
    raw = sealed.read_text(sc.source_dir / "scenario.yaml")
    for key in set(remix.PLACEHOLDER.findall(raw)):
        assert str(v[key]) in dumped, key


def test_remixed_values_live_only_in_hidden_details():
    """The customer states hidden details only once revealed (Conversation.known_facts),
    so the remixed answers must sit in those details, not in what she always knows."""
    sc = loader.get_scenario("claims-triage", 4242)
    v = sc.variant
    public = " ".join(sc.public_facts + [sc.opening_message_intent])
    assert v["output_file"] not in public and v["flag_col"] not in public
    assert v["sev_col"] in sc.requirement("adj_cd_meaning").detail
    assert v["output_file"] in sc.requirement("output_format").detail


def _start(scenario_id: str, seed: int | None) -> session.Session:
    sc = loader.get_scenario(scenario_id, seed)
    return session.create_session(sc, loader.get_persona("dana"), clock=FakeClock())


def _grade(s: session.Session, reference: Path, solution: str, variant: dict | None):
    sc = loader.scenario_for(s.state)
    shutil.copy(reference, s.workspace / solution)
    env = dict(MAKE_ENV, REFERENCE_VARIANT=json.dumps(variant or {}))
    return demo.grade_workspace(sc, s.workspace, env=env)


@pytest.mark.parametrize("seed", SEEDS)
@pytest.mark.parametrize("scenario_id", SCENARIOS)
def test_reference_that_asked_passes_a_remix(scenario_id, seed):
    solution, reference, total = SCENARIOS[scenario_id]
    s = _start(scenario_id, seed)
    sc = loader.scenario_for(s.state)
    assert s.state.remix_seed == seed

    started = events.read_all(s.dir)[0]
    assert started.data["remix_seed"] == seed

    grade = _grade(s, reference, solution, sc.variant)
    assert [(r.test, r.message) for r in grade.results if not r.passed] == []
    assert grade.passed == total and grade.holdout_passed


@pytest.mark.parametrize("scenario_id", SCENARIOS)
def test_remembering_the_original_fails_a_remix(scenario_id):
    solution, reference, total = SCENARIOS[scenario_id]
    d = loader.get_scenario(scenario_id).source_dir
    base = remix.default_variant(d)
    # A remix where everything that can differ does.
    seed = next(s for s in range(1000, 2000)
                if all(remix.variant_for(d, s)[k] != base[k]
                       for k in ("output_file", COLUMN[scenario_id] or "output_file")))
    grade = _grade(_start(scenario_id, seed), reference, solution, variant=None)
    assert grade.passed < total


@pytest.mark.parametrize("scenario_id", SCENARIOS)
def test_remix_session_keeps_no_answer_key_on_disk(scenario_id):
    s = _start(scenario_id, 7777)
    sc = loader.scenario_for(s.state)
    names = {p.name for p in s.dir.rglob("*")}
    assert not names & {"ground_truth.csv", "variant.json", "claims_holdout.csv",
                        "bills_holdout.csv"}
    data = sorted((s.workspace / "data").glob("*.csv"))
    header = next(csv.reader((s.workspace / sc.demo.input).open()))
    if COLUMN[scenario_id]:
        assert sc.variant[COLUMN[scenario_id]] in header
    # Same seed, same data: a remix can be played again with --seed.
    again = _start(scenario_id, 7777)
    for p in data:
        assert (again.workspace / "data" / p.name).read_bytes() == p.read_bytes()


def test_original_session_has_no_remix_seed():
    s = _start("claims-triage", None)
    assert s.state.remix_seed is None
    assert "remix_seed" not in events.read_all(s.dir)[0].data


def test_unknown_scenario_still_errors_with_a_seed():
    with pytest.raises(loader.ContentError):
        loader.get_scenario("nope", 1234)


def test_remix_runs_from_sealed_content(tmp_path):
    content = tmp_path / "content"
    shutil.copytree(config.CONTENT_DIR, content,
                    ignore=shutil.ignore_patterns("__pycache__", ".DS_Store"))
    sealed.seal_tree(content)
    d = content / "scenarios" / "claims_triage"
    assert not (d / "generate_data.py").exists() and sealed.exists(d / "generate_data.py")
    sc = loader.load_scenario_dir(d, 1001)
    s = session.create_session(sc, loader.get_persona("dana"), clock=FakeClock())
    shutil.copy(FIXTURES / "reference_triage.py", s.workspace / "triage.py")
    env = dict(MAKE_ENV, REFERENCE_VARIANT=json.dumps(sc.variant))
    grade = demo.grade_workspace(sc, s.workspace, env=env)
    assert grade.failed == 0 and grade.holdout_passed
