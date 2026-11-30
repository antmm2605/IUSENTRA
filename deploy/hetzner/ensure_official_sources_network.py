"""Assicura l'uscita IPv6 delle fonti senza cambiare la rete applicativa."""
from __future__ import annotations
import json
import subprocess

NAME = "iusentra-official-sources-egress"

def ensure_network() -> None:
    probe = subprocess.run(["docker", "network", "inspect", NAME], capture_output=True, text=True, check=False)
    if probe.returncode:
        if "No such network" not in probe.stderr and "not found" not in probe.stderr:
            raise RuntimeError("Impossibile verificare la rete delle fonti ufficiali")
        subprocess.run(["docker", "network", "create", "--driver", "bridge", "--ipv6", "--ipv4=false",
                        "--opt", "com.docker.network.bridge.enable_icc=false",
                        "--opt", "com.docker.network.bridge.host_binding_ipv4=127.0.0.1",
                        "--label", "io.iusentra.purpose=official-sources-egress", NAME], check=True, capture_output=True, text=True)
        probe = subprocess.run(["docker", "network", "inspect", NAME], capture_output=True, text=True, check=True)
    records = json.loads(probe.stdout)
    if len(records) != 1:
        raise RuntimeError("Identità della rete delle fonti non verificata")
    item = records[0]
    options = item.get("Options") or {}
    if (item.get("Name") != NAME or item.get("Driver") != "bridge" or not item.get("EnableIPv6")
            or item.get("EnableIPv4", True) or item.get("Internal")
            or options.get("com.docker.network.bridge.enable_icc") != "false"
            or options.get("com.docker.network.bridge.host_binding_ipv4") != "127.0.0.1"
            or options.get("com.docker.network.bridge.enable_ip_masquerade", "true") != "true"
            or options.get("com.docker.network.bridge.gateway_mode_ipv6", "nat") != "nat"):
        raise RuntimeError("La rete delle fonti non rispetta IPv6, NAT e isolamento richiesti")
    print("Rete delle fonti ufficiali: IPv6 con NAT e isolamento verificati")

if __name__ == "__main__":
    ensure_network()
