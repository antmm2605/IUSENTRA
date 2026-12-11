from pathlib import Path
import os
import stat
import pytest

from deploy.hetzner.prepare_lex_private_mounts import prepare
from lex.voice_demo_host import ENROLLMENT_FILE, WORKER_SOCKET

BASE = Path(__file__).resolve().parents[1]


def test_narrow_sources_only_for_the_web():
    overlay = (BASE / "deploy/hetzner/docker-compose.portainer-release.yml").read_text()
    web, other = overlay.split("  scheduler-worker:", 1)
    for leaf in ("control", "socket"):
        assert f"source: /opt/iusentra/lex-voice-private/{leaf}" in web
        assert f"target: /run/iusentra-lex-voice-private/{leaf}" in web
    assert web.count("read_only: true") == 2
    assert web.count("create_host_path: false") == 2
    assert "lex-voice-private" not in other
    assert str(ENROLLMENT_FILE) == "/run/iusentra-lex-voice-private/control/enrollment.json"
    assert str(WORKER_SOCKET) == "/run/iusentra-lex-voice-private/socket/speech.sock"


@pytest.mark.skipif(os.geteuid() != 0, reason="directory-owner fixture needs root")
def test_existing_metadata_and_unrelated_paths_are_never_changed(tmp_path):
    prepare(tmp_path)
    root = tmp_path / "lex-voice-private"
    control = root / "control"
    socket = root / "socket"
    cs = control.stat()
    assert (cs.st_uid, cs.st_gid, stat.S_IMODE(cs.st_mode)) == (100, 101, 0o700)
    before = [f.stat().st_ino for f in (root, control, socket)]
    prepare(tmp_path)
    assert [f.stat().st_ino for f in (root, control, socket)] == before
    control.rmdir()
    outside = tmp_path / "outside"
    outside.mkdir(mode=0o755)
    control.symlink_to(outside, target_is_directory=True)
    with pytest.raises(OSError):
        prepare(tmp_path)
    assert stat.S_IMODE(outside.stat().st_mode) == 0o755
