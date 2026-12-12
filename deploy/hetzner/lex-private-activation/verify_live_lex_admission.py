"""Only in-process health and grant checks; no fake cookies, login or real records."""
import json, os
from datetime import datetime, timezone
from flask import Flask
from redis import Redis
from lex.voice_demo_host import ENROLLMENT_FILE, WORKER_SOCKET, private_socket_ready, read_enrollment
from lex.voice_demo_release import load_demo_grant
from lex.voice_demo_routes import register_voice_demo_from_env

def main():
    actor = json.loads(input())
    assert len(actor) == 2 and (os.geteuid(),os.getegid()) == (100,101)
    assert os.getenv("IUSENTRA_LEX_PRIVATE_DEMO") == "1"
    assert os.getenv("IUSENTRA_LEX_PRIVATE_DEMO_TRANSPORT") == "portainer-bind"
    assert "IUSENTRA_LEX_PRIVATE_DEMO_GRANT" not in os.environ
    raw = read_enrollment(ENROLLMENT_FILE, os.geteuid())
    grant = load_demo_grant(enabled=True, entry=json.loads(raw))
    now = datetime.now(timezone.utc)
    assert grant.permits(session_tenant=actor[0],session_user=actor[1],now=now)
    assert not grant.permits(session_tenant=actor[0],session_user=actor[1]+"-wrong",now=now)
    assert not grant.permits(session_tenant=actor[0]+"-wrong",session_user=actor[1],now=now)
    assert private_socket_ready(WORKER_SOCKET, os.geteuid())
    # Standalone blueprint registration uses the installed module and current
    # environment. No startup hooks or access to studio data are run.
    store = os.environ.get("REDIS_URL") or os.environ.get("IUSENTRA_REDIS_URL")
    assert store and Redis.from_url(store,socket_timeout=1,socket_connect_timeout=1).ping()
    check = Flask("lex-isolated-admission-check")
    check.config["REDIS_URL"] = store
    assert register_voice_demo_from_env(check)
    assert any(rule.rule == "/api/assistente/voce-demo/stato" for rule in check.url_map.iter_rules())
    print("LEX_ACTUAL_GRANT_NATIVE_BLUEPRINT_AND_SOCKET_VERIFIED")

try:
    main()
except Exception:
    raise SystemExit("LEX_NATIVE_ADMISSION_PROOF_REFUSED") from None
