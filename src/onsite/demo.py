"""Run a solution and grade it against the scenario's hidden acceptance tests.

This is the engine behind `onsite demo`:
  1. run the scenario's demo command on the main input, in the workspace
  2. copy the workspace to a scratch dir and run the same command on the holdout export
  3. run the acceptance tests with pytest (as a subprocess) against both outputs
"""

from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from onsite import remix, sealed
from onsite.models import Scenario

DEFAULT_TIMEOUT = 300
# Not copied for the holdout run: big, machine-specific, or irrelevant.
COPY_IGNORE = shutil.ignore_patterns(
    ".git", ".venv", "venv", "node_modules", "__pycache__", ".pytest_cache", ".mypy_cache"
)


class DemoError(Exception):
    """The acceptance run itself broke (not the user's solution)."""


@dataclass
class RunResult:
    command: str
    returncode: int | None
    stdout: str
    stderr: str
    timed_out: bool
    output_exists: bool

    @property
    def ok(self) -> bool:
        return self.returncode == 0 and not self.timed_out


@dataclass
class TestResult:
    test: str
    requirement_id: str | None
    passed: bool
    message: str = ""
    holdout: bool = False


@dataclass
class Grade:
    main: RunResult
    holdout: RunResult
    results: list[TestResult] = field(default_factory=list)

    @property
    def passed(self) -> int:
        return sum(r.passed for r in self.results)

    @property
    def failed(self) -> int:
        return len(self.results) - self.passed

    @property
    def holdout_passed(self) -> bool:
        hold = [r for r in self.results if r.holdout]
        return bool(hold) and all(r.passed for r in hold)

    @property
    def pass_rate(self) -> float:
        return self.passed / len(self.results) if self.results else 0.0


def _subprocess_env(extra: dict[str, str] | None) -> dict[str, str]:
    env = dict(os.environ)
    env.update(extra or {})
    return env


def _text(out: str | bytes | None) -> str:
    if out is None:
        return ""
    return out.decode(errors="replace") if isinstance(out, bytes) else out


def run_solution(
    scenario: Scenario,
    workdir: Path,
    input_rel: str | None = None,
    env: dict[str, str] | None = None,
    timeout: float = DEFAULT_TIMEOUT,
) -> RunResult:
    """Run the scenario's demo command in workdir. Removes any stale output first."""
    input_rel = input_rel or scenario.demo.input
    command = scenario.demo.run.format(input=shlex.quote(input_rel))
    output = workdir / scenario.demo.expected_output
    output.unlink(missing_ok=True)  # never grade a stale file from an earlier run
    try:
        proc = subprocess.run(
            command, shell=True, cwd=workdir, capture_output=True, text=True,
            timeout=timeout, env=_subprocess_env(env),
        )
        rc, stdout, stderr, timed_out = proc.returncode, proc.stdout, proc.stderr, False
    except subprocess.TimeoutExpired as e:
        rc, stdout, stderr, timed_out = None, _text(e.stdout), _text(e.stderr), True
    return RunResult(command, rc, stdout, stderr, timed_out, output.is_file())


def answer_key(scenario: Scenario, dest: Path) -> Path:
    """Unseal the hidden tests and data into dest. A remix's data is generated
    from its seed here, so it never sits on disk outside a grading run."""
    acc = sealed.materialize(scenario.acceptance_tests_path.parent, dest)
    if scenario.remix_seed is not None:
        with tempfile.TemporaryDirectory(prefix="onsite-remix-") as tmp:
            root = remix.generate(scenario.source_dir, scenario.variant, scenario.remix_seed,
                                  Path(tmp))
            for p in (root / "acceptance").iterdir():
                shutil.copyfile(p, acc / p.name)
    return acc


def prepare_holdout_copy(scenario: Scenario, workspace: Path, dest: Path,
                         key: Path | None = None) -> str:
    """Copy the workspace to dest with the holdout export dropped in next to the
    main input. Returns the holdout input path relative to dest."""
    shutil.copytree(workspace, dest, ignore=COPY_IGNORE, symlinks=True)
    holdout_rel = Path(scenario.demo.input).parent / scenario.holdout_input_path.name
    (dest / holdout_rel).parent.mkdir(parents=True, exist_ok=True)
    if key is None:
        sealed.copy_file(scenario.holdout_input_path, dest / holdout_rel)
    else:
        shutil.copyfile(key / scenario.holdout_input_path.name, dest / holdout_rel)
    return holdout_rel.as_posix()


def run_acceptance(
    scenario: Scenario,
    output: Path,
    holdout_output: Path,
    scratch: Path,
    timeout: float = DEFAULT_TIMEOUT,
    key: Path | None = None,
) -> list[TestResult]:
    """Run the hidden tests from a scratch copy, so pytest never writes into the package."""
    acc = key or answer_key(scenario, scratch / "acceptance")
    (scratch / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
    results_json = scratch / "results.json"
    env = {
        "ONSITE_OUTPUT": str(output),
        "ONSITE_HOLDOUT_OUTPUT": str(holdout_output),
        "ONSITE_GROUND_TRUTH": str(acc / "ground_truth.csv"),
        "ONSITE_SCENARIO_DATE": scenario.scenario_date.isoformat(),
        "ONSITE_RESULTS_JSON": str(results_json),
        "PYTHONDONTWRITEBYTECODE": "1",
    }
    cmd = [
        sys.executable, "-m", "pytest", str(acc / scenario.acceptance_tests_path.name),
        "-q", "-p", "no:cacheprovider", "--rootdir", str(scratch),
    ]
    try:
        proc = subprocess.run(cmd, cwd=scratch, capture_output=True, text=True,
                              timeout=timeout, env=_subprocess_env(env))
    except subprocess.TimeoutExpired as e:
        raise DemoError(f"acceptance tests timed out after {timeout:.0f}s") from e
    if not results_json.is_file():
        tail = "\n".join((proc.stdout + proc.stderr).strip().splitlines()[-15:])
        raise DemoError(f"acceptance tests did not report results:\n{tail}")
    raw = json.loads(results_json.read_text(encoding="utf-8"))
    return [TestResult(**r) for r in raw]


def grade_workspace(
    scenario: Scenario,
    workspace: Path,
    scratch: Path | None = None,
    env: dict[str, str] | None = None,
    timeout: float = DEFAULT_TIMEOUT,
) -> Grade:
    """Run the solution on the main and holdout inputs, then the acceptance tests."""
    with tempfile.TemporaryDirectory(prefix="onsite-demo-") as tmp:
        scratch = scratch or Path(tmp)
        scratch.mkdir(parents=True, exist_ok=True)
        key = answer_key(scenario, scratch / "acceptance")
        main = run_solution(scenario, workspace, env=env, timeout=timeout)

        hold_ws = scratch / "holdout_workspace"
        holdout_rel = prepare_holdout_copy(scenario, workspace, hold_ws, key)
        holdout = run_solution(scenario, hold_ws, holdout_rel, env=env, timeout=timeout)

        results = run_acceptance(
            scenario,
            output=workspace / scenario.demo.expected_output,
            holdout_output=hold_ws / scenario.demo.expected_output,
            scratch=scratch,
            timeout=timeout,
            key=key,
        )
        return Grade(main=main, holdout=holdout, results=results)


def _tail(text: str, lines: int = 20) -> str:
    return "\n".join(text.strip().splitlines()[-lines:])


def result_data(grade: Grade) -> dict:
    """The demo_result event payload (SPEC 7), plus run diagnostics."""
    return {
        "passed": grade.passed,
        "failed": grade.failed,
        "holdout_passed": grade.holdout_passed,
        "run_ok": grade.main.ok,
        "timed_out": grade.main.timed_out,
        "output_exists": grade.main.output_exists,
        "stderr_tail": _tail(grade.main.stderr),
        "results": [
            {"test": r.test, "requirement_id": r.requirement_id, "passed": r.passed,
             "message": r.message, "holdout": r.holdout}
            for r in grade.results
        ],
    }
