"""The offline shell serves the exact licensed assets used before the CDN removal."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
ASSETS = json.loads((ROOT / "web/static/vendor/bootstrap-assets.json").read_text(encoding="utf-8"))["assets"]


@pytest.mark.parametrize("asset", ASSETS, ids=lambda item: item["path"])
def test_offline_bootstrap_asset_matches_official_release_blob(asset):
    path = ROOT / asset["path"]
    assert path.is_file() and not path.is_symlink()
    content = path.read_bytes()
    actual = hashlib.sha1(b"blob " + str(len(content)).encode() + b"\0" + content).hexdigest()
    assert actual == asset["sha"], "Vendor asset differs from its reviewed upstream release."
