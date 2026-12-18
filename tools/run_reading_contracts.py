#!/usr/bin/env python3
"""Regressioni delle letture, ripartite stabilmente e con PostgreSQL reale."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from scripts.run_pytest_phases import CI_TEST_SUITES  # noqa: E402

NATIVE_CONTRACTS = frozenset(str(path.relative_to(ROOT)) for path in CI_TEST_SUITES["reading-native"])
TEST_FILES = sorted(NATIVE_CONTRACTS | {
    str(path.relative_to(ROOT)) for path in CI_TEST_SUITES["reading-regressions"]
})


def run_group(label: str, paths: list[str], *, strict: bool) -> bool:
    if not paths:
        return True
    out = ROOT / "artifacts/reading-contracts"
    out.mkdir(parents=True, exist_ok=True)
    junit = out / (label + ".xml")
    command = [sys.executable, "-m", "pytest", "-o", "addopts=", "-q", "--tb=short", "-ra",
               "--junitxml=" + str(junit), *paths]
    timed_out = False
    try:
        result = subprocess.run(command, cwd=ROOT, env=dict(os.environ, PYTHONPATH=str(ROOT)),
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=300)
        output, code = result.stdout, result.returncode
    except subprocess.TimeoutExpired as exc:
        output = exc.stdout or ""
        if isinstance(output, bytes):
            output = output.decode("utf-8", errors="replace")
        code, timed_out = 124, True
    print(output, flush=True)
    (out / (label + ".log")).write_text(output, encoding="utf-8")
    cases = list(ET.parse(junit).getroot().iter("testcase")) if junit.exists() else []
    counts = {kind: sum(case.find(kind) is not None for case in cases)
              for kind in ("failure", "error", "skipped")}
    ok = code == 0 and bool(cases) and not counts["failure"] and not counts["error"]
    if strict:
        ok = ok and not counts["skipped"]
    receipt = {"label": label, "paths": paths, "tests": len(cases), **counts, "returncode": code,
               "timed_out": timed_out, "native_contracts": strict, "ok": ok}
    (out / (label + ".json")).write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(receipt, sort_keys=True), flush=True)
    return ok


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--shard", type=int, required=True)
    parser.add_argument("--total-shards", type=int, default=4)
    args = parser.parse_args()
    if not 1 <= args.shard <= args.total_shards <= 16:
        parser.error("Shard fuori intervallo")
    if not os.environ.get("IUSENTRA_TEST_PG_DSN"):
        raise SystemExit("PostgreSQL temporaneo obbligatorio per i contratti nativi.")
    import psycopg2
    if not getattr(psycopg2, "__file__", "") or not callable(psycopg2.connect):
        raise SystemExit("Il driver PostgreSQL deve essere reale.")
    with psycopg2.connect(os.environ["IUSENTRA_TEST_PG_DSN"]) as conn:
        with conn.cursor() as cursor:
            cursor.execute("SELECT version()")
            print(cursor.fetchone()[0], flush=True)
    paths = [name for name in TEST_FILES
             if int.from_bytes(hashlib.sha256(name.encode()).digest()[:8], "big")
             % args.total_shards == args.shard - 1]
    if not paths or any(not (ROOT / name).is_file() for name in paths):
        raise SystemExit("Inventario dei test vuoto o incompleto.")
    prefix = "shard-" + str(args.shard)
    native_ok = run_group(prefix + "-native", [name for name in paths if name in NATIVE_CONTRACTS], strict=True)
    regressions_ok = run_group(prefix + "-regressions", [name for name in paths if name not in NATIVE_CONTRACTS], strict=False)
    return 0 if native_ok and regressions_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
