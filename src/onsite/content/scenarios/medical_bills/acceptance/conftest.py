"""Records each acceptance test's outcome and requirement tag for `onsite demo`.

Results go to the JSON file named by ONSITE_RESULTS_JSON as a list of
{test, requirement_id, holdout, passed, message}.
"""

import json
import os
from pathlib import Path

import pytest

_results: list[dict] = []


def pytest_configure(config):
    config.addinivalue_line("markers", "req(id): the requirement or curveball this test checks")
    config.addinivalue_line("markers", "holdout: the test grades the held-out export")


def _short_message(report) -> str:
    crash = getattr(report.longrepr, "reprcrash", None)
    text = crash.message if crash is not None else str(report.longrepr or "")
    first = text.strip().splitlines()[0] if text.strip() else ""
    for prefix in ("AssertionError: ", "Failed: "):
        if first.startswith(prefix):
            first = first[len(prefix):]
    return first[:300]


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    report = outcome.get_result()
    # Record the call phase, or a setup failure (e.g. a fixture that can't read the output).
    if report.when == "call" or (report.when == "setup" and not report.passed):
        marker = item.get_closest_marker("req")
        _results.append({
            "test": item.name,
            "requirement_id": marker.args[0] if marker else None,
            "holdout": item.get_closest_marker("holdout") is not None,
            "passed": report.passed,
            "message": "" if report.passed else _short_message(report),
        })


def pytest_sessionfinish(session, exitstatus):
    path = os.environ.get("ONSITE_RESULTS_JSON")
    if path:
        Path(path).write_text(json.dumps(_results, indent=2), encoding="utf-8")
