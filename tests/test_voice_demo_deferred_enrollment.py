from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from flask import Flask, request, session

from lex.voice_demo_release import DEMO_CASE, DemoGrant
from lex.voice_demo_routes import active_demo_case, register_voice_demo


def test_deferred_enrollment_binds_new_views_and_denies_removed_existing_sessions():
    app = Flask(__name__)
    app.secret_key = "isolated unit fixture, not a deployed key"
    origin = "https://demo.invalid"
    csrf = "isolated-unit-test-csrf-token"
    prefix = "/api/assistente/voce-demo"
    result = {"grant": None}
    keys = []

    class Store:
        def eval(self, _command, _count, key, *args):
            keys.append(key)
            return True

        def ping(self):
            return True

    @app.before_request
    def fixture_session():
        session["_csrf_token"] = csrf

    @app.get("/fixture")
    def fixture():
        return active_demo_case()

    def synthetic_authenticated_owner(grant):
        tenant, user = request.headers.get("X-Test-Tenant"), request.headers.get("X-Test-User")
        now = datetime.now(timezone.utc)
        if grant.permits(session_tenant=tenant, session_user=user, now=now):
            return tenant, user
        return None

    assert register_voice_demo(app, grant=None, grant_provider=lambda: result["grant"], store=Store(),
        worker=object(), classify=lambda _: "prossima_udienza", expected_origin=origin,
        worker_ready=lambda: True)
    client = app.test_client()
    headers = {"X-Test-Tenant":"test-tenant", "X-Test-User":"test-owner",
               "Origin":origin, "X-CSRF-Token":csrf}

    def get(path, owner=headers, host=origin):
        return client.get(path, headers=owner, base_url=host)

    def open_view():
        return client.post(prefix+"/vista", base_url=origin, headers=headers,
                           json={"case":DEMO_CASE})

    status = prefix + "/stato?case=" + DEMO_CASE
    now = datetime.now(timezone.utc)
    first = DemoGrant("test-tenant","test-owner",now-timedelta(minutes=2),now+timedelta(days=1))
    other = {**headers,"X-Test-Tenant":"other-tenant"}
    with patch("lex.voice_demo_routes.authenticated_demo_owner", synthetic_authenticated_owner):
        assert get(status).status_code == 404 and get("/fixture").data == b""
        result["grant"] = first
        assert get(status).json == {"available":True}
        assert get("/fixture").data == DEMO_CASE.encode()
        assert get(status,other).status_code == 404
        assert get(status,host="https://other.invalid").status_code == 404
        assert open_view().status_code == 201
        key_first = keys[-1]
        result["grant"] = None
        assert get(status).status_code == 404 and get("/fixture").data == b""
        assert open_view().status_code == 404
        result["grant"] = DemoGrant(first.tenant_id,first.user_id,first.starts_at,first.expires_at+timedelta(minutes=1))
        assert open_view().status_code == 201 and keys[-1] != key_first
        result["grant"] = DemoGrant(first.tenant_id,first.user_id,first.starts_at,now-timedelta(seconds=1))
        assert get(status).status_code == 404


def test_managed_deferred_requires_explicit_opt_in_and_does_not_read_grant_at_boot(monkeypatch):
    from unittest.mock import Mock
    from lex import voice_demo_routes as routes

    monkeypatch.setattr(routes.os, "geteuid", lambda: 100)
    monkeypatch.setenv("IUSENTRA_LEX_PRIVATE_DEMO", "1")
    monkeypatch.setenv("IUSENTRA_LEX_PRIVATE_DEMO_TRANSPORT", "portainer-bind")
    read = Mock(return_value="")
    monkeypatch.setattr(routes, "read_enrollment", read)

    def app():
        result = Flask(__name__)
        result.config["REDIS_URL"] = "redis://test.invalid:6379"
        return result

    monkeypatch.delenv("IUSENTRA_LEX_PRIVATE_DEMO_DEFERRED", raising=False)
    assert not routes.register_voice_demo_from_env(app())
    read.assert_called_once_with(routes.ENROLLMENT_FILE, 100)
    read.reset_mock()
    monkeypatch.setenv("IUSENTRA_LEX_PRIVATE_DEMO_DEFERRED", "1")
    monkeypatch.setenv("IUSENTRA_LEX_PRIVATE_DEMO_TRANSPORT", "overlay")
    monkeypatch.delenv("IUSENTRA_LEX_PRIVATE_DEMO_GRANT", raising=False)
    assert not routes.register_voice_demo_from_env(app())
    read.assert_not_called()
    monkeypatch.setenv("IUSENTRA_LEX_PRIVATE_DEMO_TRANSPORT", "portainer-bind")
    monkeypatch.setenv("IUSENTRA_LEX_PRIVATE_DEMO", "0")
    assert not routes.register_voice_demo_from_env(app())
    monkeypatch.setenv("IUSENTRA_LEX_PRIVATE_DEMO", "1")
    with patch("redis.Redis.from_url", return_value=Mock()):
        armed = app()
        assert routes.register_voice_demo_from_env(armed)
        read.assert_not_called()
        response = armed.test_client().get("/api/assistente/voce-demo/stato?case="+DEMO_CASE,
                                           base_url="https://app.iusentra.it")
        assert response.status_code == 404
        read.assert_called_once_with(routes.ENROLLMENT_FILE, 100)
