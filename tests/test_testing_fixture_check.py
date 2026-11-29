"""Eval cases with a fixture directory and a checker command."""

import json
from pathlib import Path
from unittest.mock import patch

from blueclaw.models import TestCase
from blueclaw.testing import _run_single, load_spec
from tests.test_testing import _make_mock_run_outcome


def _spec(tmp_path: Path, case: str) -> Path:
    (tmp_path / "fix" / "pkg").mkdir(parents=True)
    (tmp_path / "fix" / "pkg" / "a.txt").write_text("hello")
    p = tmp_path / "jobs.yaml"
    p.write_text("tests:\n" + case)
    return p


def test_load_spec_resolves_fixture_and_spec_dir(tmp_path):
    p = _spec(
        tmp_path,
        "  - goal: g\n"
        "    fixture: fix\n"
        "    check: python3 {spec_dir}/checks/ok.py\n",
    )
    case = load_spec(p).tests[0]
    assert case.fixture == str((tmp_path / "fix").resolve())
    assert case.check == f"python3 {tmp_path.resolve()}/checks/ok.py"


def test_load_spec_quotes_spec_dir_with_spaces(tmp_path):
    d = tmp_path / "with space"
    d.mkdir()
    p = _spec(d, "  - goal: g\n    check: test -d {spec_dir}\n")
    assert load_spec(p).tests[0].check == f"test -d '{d.resolve()}'"


@patch("blueclaw.runner.run_turn")
def test_fixture_copied_before_the_run(mock_rt, tmp_path, sample_config):
    seen = {}

    def run(config, workspace, *a, **k):
        seen["a"] = (Path(workspace.root) / "pkg" / "a.txt").read_text()
        return _make_mock_run_outcome()

    mock_rt.side_effect = run
    fixture = tmp_path / "fix"
    (fixture / "pkg").mkdir(parents=True)
    (fixture / "pkg" / "a.txt").write_text("hello")
    case = TestCase(goal="g", fixture=str(fixture))
    result = _run_single(case, sample_config, tmp_path / "ws", None)
    assert seen["a"] == "hello"
    assert result.passed


@patch("blueclaw.runner.run_turn")
def test_check_exit_zero_passes(mock_rt, tmp_path, sample_config):
    mock_rt.return_value = _make_mock_run_outcome()
    case = TestCase(goal="g", check="test 1 -eq 1")
    assert _run_single(case, sample_config, tmp_path / "ws", None).passed


@patch("blueclaw.runner.run_turn")
def test_check_runs_in_workspace_and_failure_shows_output(
    mock_rt, tmp_path, sample_config
):
    mock_rt.return_value = _make_mock_run_outcome()
    case = TestCase(goal="g", check="pwd; echo 'answer was wrong'; exit 3")
    result = _run_single(case, sample_config, tmp_path / "ws", None)
    assert not result.passed
    (failure,) = result.failures
    assert "Check failed (exit 3)" in failure
    assert "answer was wrong" in failure
    assert str((tmp_path / "ws").resolve()) in failure


@patch("blueclaw.runner.run_turn")
def test_result_records_tokens_and_is_kept_with_artifacts(
    mock_rt, tmp_path, sample_config
):
    mock_rt.return_value = _make_mock_run_outcome()
    inv = tmp_path / "inv"
    case = TestCase(goal="g")
    result = _run_single(case, sample_config, tmp_path / "ws", None, invocation_dir=inv)
    assert result.tokens == 150
    kept = inv / "case-000" / "run-000" / "result.json"
    assert json.loads(kept.read_text())["tokens"] == 150


def test_validate_warns_on_missing_fixture(tmp_path):
    from blueclaw.testing import validate_spec

    p = tmp_path / "jobs.yaml"
    p.write_text("tests:\n  - goal: g\n    fixture: nope\n")
    assert any("fixture is not a directory" in w for w in validate_spec(load_spec(p)))


@patch("blueclaw.runner.run_turn")
def test_capture_lives_in_workspace_then_is_copied_to_artifacts(
    mock_rt, tmp_path, sample_config
):
    # The tool-output store only accepts captures at
    # <workspace>/.blueclaw/conversations/<id>/turns/turn-NNN, so an eval that
    # captured straight into ~/blueclaw/test-runs lost recoverable outputs.
    seen = {}

    def run(config, workspace, *a, capture_path=None, **k):
        seen["capture"] = capture_path
        capture_path.mkdir(parents=True, exist_ok=True)
        (capture_path / "events.jsonl").write_text("{}\n")
        (capture_path / "tool-outputs").mkdir()
        (capture_path / "tool-outputs" / "out.txt").write_text("big")
        return _make_mock_run_outcome()

    mock_rt.side_effect = run
    ws, inv = tmp_path / "ws", tmp_path / "inv"
    result = _run_single(
        TestCase(goal="g"), sample_config, ws, None, invocation_dir=inv
    )
    rel = seen["capture"].resolve().relative_to(ws.resolve())
    assert rel.parts[:2] == (".blueclaw", "conversations")
    assert rel.parts[3:] == ("turns", "turn-001")
    run_dir = inv / "case-000" / "run-000"
    assert result.artifacts_path == str(run_dir)
    assert (run_dir / "events.jsonl").exists()
    assert (run_dir / "tool-outputs" / "out.txt").read_text() == "big"
    assert (run_dir / "result.json").exists()
