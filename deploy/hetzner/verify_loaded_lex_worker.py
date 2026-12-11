"""Attest the already-loaded worker's immutable filesystem and runtime config."""
import hashlib
import json
import re
import subprocess
import sys

TAG = "iusentra-lex-voice-private:40df13b0f955"
SOURCE = "40df13b0f955b35ac64868152d3a5b764c857ead"
CI_ID = "sha256:3ed4e811da3a91b358e5286b4cd714e0644ebdde61349031244c37388554b890"


def digest(value):
    canonical = json.dumps(value, separators=(",", ":"), sort_keys=True, ensure_ascii=True)
    return hashlib.sha256(canonical.encode("ascii")).hexdigest()


try:
    args = ["docker", "image", "inspect", TAG]
    objects = json.loads(subprocess.check_output(args, timeout=8, stderr=subprocess.DEVNULL))
    assert len(objects) == 1
    obj = objects[0]
    image_id = obj["Id"]
    assert isinstance(image_id, str) and re.fullmatch(r"sha256:[a-f0-9]{64}", image_id)
    labels = obj["Config"].get("Labels") or {}
    layers = obj["RootFS"]
    assert layers.get("Type") == "layers" and len(layers["Layers"]) >= 2
    assert all(re.fullmatch(r"sha256:[a-f0-9]{64}", h) for h in layers["Layers"])
    assert obj["Os"] == "linux" and obj["Architecture"] == "amd64"
    src_match = labels.get("org.opencontainers.image.revision") == SOURCE
    # Compare immutable DiffIDs and all fields that control the process. Do not output original env,
    # command or labels; fingerprints are derived from the verified CI image.
    fields = ("User", "Entrypoint", "Cmd", "Env", "WorkingDir", "ExposedPorts", "Volumes",
              "Healthcheck", "Shell", "StopSignal", "OnBuild")
    fs = digest(layers["Layers"])
    config = digest({field: (obj["Config"].get(field) or None) for field in fields})
except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError, AssertionError):
    print("LEX_WORKER_INSPECT_UNAVAILABLE")
    raise SystemExit(1) from None

if sys.argv[1:] == ["runner"]:
    if not src_match or image_id != CI_ID:
        raise SystemExit("LEX_WORKER_ARCHIVE_BASELINE_MISMATCH")
    print(fs, config)
else:
    expected_fs, expected_config = sys.argv[1:]
    if not all(re.fullmatch(r"[a-f0-9]{64}", value) for value in (expected_fs, expected_config)):
        raise SystemExit("LEX_WORKER_BAD_EXPECTED_METADATA")
    print("LEX_WORKER_HOST_FINGERPRINT",
          f"oci_id_match={str(image_id == CI_ID).lower()}",
          f"source_match={str(src_match).lower()}",
          f"layers_match={str(fs == expected_fs).lower()}",
          f"process_match={str(config == expected_config).lower()}")
    if not (src_match and fs == expected_fs and config == expected_config):
        raise SystemExit(1)
    print("LEX_WORKER_HOST_CONTENT_VERIFIED_NO_ACTIVATION")
