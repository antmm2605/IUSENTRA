#!/usr/bin/env bash
# Synthetic Unix permission model for IUSENTRA's atomic JSON replacement.
set -euo pipefail
tmp=$(mktemp -d)
trap 'sudo rm -rf -- "$tmp"' EXIT
chmod 0755 "$tmp"
mkdir "$tmp/operational" "$tmp/archive"
chmod 0755 "$tmp/operational"
printf '%s\n' '{"synthetic":true}' > "$tmp/operational/utenti.json"
printf '%s\n' '[]' > "$tmp/operational/audit.json"
printf '%s\n' 'unchanged' > "$tmp/archive/example.txt"
chmod 0555 "$tmp/archive"
chmod 0444 "$tmp/archive/example.txt"
sudo chown 100:101 "$tmp/operational"
sudo chown 0:0 "$tmp/operational/utenti.json" "$tmp/operational/audit.json" "$tmp/archive" "$tmp/archive/example.txt"
sudo chmod 0644 "$tmp/operational/utenti.json" "$tmp/operational/audit.json"
sudo setpriv --reuid=100 --regid=101 --clear-groups python3 - "$tmp" <<'PY'
import os
from pathlib import Path
import sys
import tempfile
assert (os.geteuid(), os.getegid(), os.getgroups()) == (100, 101, [])
root = Path(sys.argv[1])
archive = root / "archive" / "example.txt"
assert archive.read_text() == "unchanged\n" and not os.access(archive, os.W_OK)
for name in ("utenti.json", "audit.json"):
    existing = root / "operational" / name
    assert existing.stat().st_uid == 0
    assert os.access(existing, os.R_OK) and not os.access(existing, os.W_OK)
    with tempfile.NamedTemporaryFile(dir=existing.parent, delete=False) as out:
        out.write(b'{"synthetic":2}\n')
    os.replace(out.name, existing)
    assert existing.stat().st_uid == 100
    assert existing.read_bytes() == b'{"synthetic":2}\n'
print("LEX_SYNTHETIC_ATOMIC_REPLACE_100_101_OK")
PY
[[ "$(stat -c '%u:%g:%a' "$tmp/archive/example.txt")" == 0:0:444 ]]
