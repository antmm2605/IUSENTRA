from __future__ import annotations
import importlib.util
import json
import subprocess
from pathlib import Path
import pytest
import yaml
ROOT = Path(__file__).parents[1]
spec = importlib.util.spec_from_file_location("official_sources_network", ROOT / "deploy/hetzner/ensure_official_sources_network.py")
network = importlib.util.module_from_spec(spec)
spec.loader.exec_module(network)

def good():
    return {"Name": network.NAME, "Driver": "bridge", "EnableIPv6": True, "EnableIPv4": False, "Internal": False,
            "Options": {"com.docker.network.bridge.enable_icc": "false", "com.docker.network.bridge.host_binding_ipv4": "127.0.0.1"}}

def test_existing_ipv6_network_is_verified_without_mutation(monkeypatch):
    calls = []
    def run(args, **kw):
        calls.append(args)
        return subprocess.CompletedProcess(args, 0, json.dumps([good()]), "")
    monkeypatch.setattr(network.subprocess, "run", run)
    network.ensure_network()
    assert len(calls) == 1

@pytest.mark.parametrize("field,value", [("EnableIPv6", False), ("EnableIPv4", True), ("Internal", True), ("Driver", "host")])
def test_incompatible_existing_network_is_rejected(monkeypatch, field, value):
    item = good(); item[field] = value
    monkeypatch.setattr(network.subprocess, "run", lambda args, **kw: subprocess.CompletedProcess(args, 0, json.dumps([item]), ""))
    with pytest.raises(RuntimeError, match="non rispetta"):
        network.ensure_network()

def test_missing_network_is_created_then_verified(monkeypatch):
    calls = []
    def run(args, **kw):
        calls.append(args)
        if len(calls) == 1:
            return subprocess.CompletedProcess(args, 1, "", "Error: No such network")
        return subprocess.CompletedProcess(args, 0, json.dumps([good()]) if "inspect" in args else "created", "")
    monkeypatch.setattr(network.subprocess, "run", run)
    network.ensure_network()
    assert calls[1][2] == "create"
    assert "--ipv4=false" in calls[1] and "--ipv6" in calls[1]
    assert "com.docker.network.bridge.enable_icc=false" in calls[1]
    assert calls[2][2] == "inspect"

def test_daemon_error_does_not_trigger_network_creation(monkeypatch):
    calls = []
    def run(args, **kw):
        calls.append(args)
        return subprocess.CompletedProcess(args, 1, "", "Cannot connect to Docker daemon")
    monkeypatch.setattr(network.subprocess, "run", run)
    with pytest.raises(RuntimeError, match="Impossibile"):
        network.ensure_network()
    assert len(calls) == 1

def test_stack_preserves_existing_networks_and_prepares_egress_before_both_drivers():
    compose = yaml.safe_load((ROOT / "deploy/hetzner/docker-compose.hetzner.yml").read_text())
    assert compose["networks"]["official-sources-egress"] == {"external": True, "name": network.NAME}
    for key in ("app", "scheduler-worker", "ocr-worker"):
        assert compose["services"][key]["networks"] == ["default", "audit-internal", "official-sources-egress"]
    assert compose["networks"]["audit-internal"]["internal"] is True
    deploy = (ROOT / "deploy/hetzner/deploy.sh").read_text()
    assert deploy.index("python3 deploy/hetzner/ensure_official_sources_network.py") < deploy.index("# Build once;")
