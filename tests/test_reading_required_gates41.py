"""Il deploy attende ogni shard delle letture sullo stesso commit."""
import argparse
import json
from pathlib import Path

import pytest
import yaml

from tools import check_github_required_gates as gates


ROOT = Path(__file__).resolve().parents[1]


def configured_checks(event="push"):
    config = json.loads((ROOT / ".github/required-checks.json").read_text(encoding="utf-8"))
    return gates.expand_required_checks(config, event=event)


def reading_names():
    workflow = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8"))
    job = workflow["jobs"]["reading-contracts"]
    return {job["name"].replace("${{ matrix.shard }}", str(shard))
            for shard in job["strategy"]["matrix"]["shard"]}


def test_migration_and_retry_backups_are_executed_in_the_required_native_gate():
    from tools.run_reading_contracts import NATIVE_CONTRACTS, TEST_FILES

    required = {
        "tests/test_prepare_reading_controller41.py",
        "tests/test_prepare_reading_runtime_riprova.py",
        "tests/test_registro_letture_controller41.py",
    }
    assert required <= NATIVE_CONTRACTS
    assert all(TEST_FILES.count(path) == 1 for path in required)


@pytest.mark.parametrize("event", ["push", "pull_request", "workflow_dispatch"])
def test_every_native_shard_is_required_by_the_deployment_checker(event):
    names = reading_names()
    assert len(names) == 4
    assert names <= {check.name for check in configured_checks(event)}
    assert all(check.accepted_conclusions == ("success",)
               for check in configured_checks(event) if check.name in names)


@pytest.mark.parametrize("shard", [1, 2, 3, 4])
@pytest.mark.parametrize("state", ["missing", "failure", "skipped", "cancelled", "in_progress", "success"])
def test_deploy_gate_rejects_incomplete_or_failed_native_readings(tmp_path, monkeypatch, shard, state):
    target = f"Letture native SQLite/PostgreSQL parte {shard}/4"
    names = {check.name for check in configured_checks()}
    assert target in names
    checks = [{"name": name, "status": "completed", "conclusion": "success"}
              for name in sorted(names) if name != target]
    if state != "missing":
        checks.append({"name": target,
                       "status": "in_progress" if state == "in_progress" else "completed",
                       "conclusion": None if state == "in_progress" else state})
    calls = []
    def fetch(repo, sha):
        calls.append((repo, sha))
        return checks
    monkeypatch.setattr(gates, "fetch_check_runs", fetch)
    monkeypatch.setattr(gates, "fetch_statuses", lambda *args: [])
    report = tmp_path / "gate.json"
    args = argparse.Namespace(
        config=str(ROOT / ".github/required-checks.json"),
        repo="synthetic/repository", sha="a" * 40, event="push",
        wait=False, timeout_seconds=1, poll_seconds=0,
        report_md="", report_json=str(report), check_branch_protection=False,
        require_branch_head=None,
    )
    result = gates.run_gate(args)
    assert result == (0 if state == "success" else 1)
    assert calls == [("synthetic/repository", "a" * 40)]
    assert report.is_file()
