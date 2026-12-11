"""Exercise the actual isolated Gunicorn login and check its on-disk tenant auth write."""
from datetime import datetime
from html.parser import HTMLParser
import http.cookiejar
import json
import os
from pathlib import Path
import urllib.request


class ShellMeta(HTMLParser):
    token = None
    private_demo = False
    shell = False

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if tag != "meta":
            return
        name = values.get("name")
        if name == "csrf-token":
            self.token = values.get("content")
        elif name == "iusentra-lex-voice-demo" and values.get("content") == "1":
            self.private_demo = True
        elif name == "iusentra-shell-marker":
            self.shell = True


def fixture_last_login(path):
    users = json.loads(path.read_text(encoding="utf-8"))
    matches = [u for u in users.values() if u.get("username") == "lex-qa-owner"]
    assert len(matches) == 1, "Expected exactly one synthetic owner"
    assert matches[0].get("tenant_slug") == "lex-rootless-qa"
    return matches[0].get("ultimo_accesso")


assert (os.geteuid(), os.getegid()) == (100, 101)
assert os.environ["IUSENTRA_ROOTLESS_QA_FIXTURE"] == "1"
# The native tenant login intentionally passes include_studio_db=False in
# auth_runtime: it atomically replaces the tenant JSON snapshot.
auth_manifest = Path("/data/.lex-rootless-fixture-auth")
auth_path = Path(auth_manifest.read_text(encoding="utf-8")).resolve(strict=True)
assert auth_path.is_relative_to(Path("/data/tenants"))
assert not fixture_last_login(auth_path), "Synthetic auth fixture is not fresh"
origin = "http://127.0.0.1:8080"
jar = http.cookiejar.CookieJar()
client = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
with client.open(origin + "/login", timeout=8) as response:
    parser = ShellMeta()
    parser.feed(response.read(2_000_000).decode("utf-8"))
assert parser.token
body = json.dumps({"username": "lex-qa-owner", "studio_slug": "lex-rootless-qa",
                   "password": os.environ["LEX_ROOTLESS_FIXTURE_PASSWORD"]}).encode()
request = urllib.request.Request(origin + "/api/v1/pubblico/accesso/login", data=body, headers={
    "Content-Type": "application/json", "X-CSRF-Token": parser.token, "Origin": origin})
with client.open(request, timeout=10) as response:
    outcome = json.load(response)
assert outcome.get("esito") == "accesso"
assert len(jar) > 0
with client.open(origin + "/lex-operativo", timeout=12) as response:
    assert response.status == 200 and response.url.endswith("/lex-operativo")
    protected_shell = ShellMeta()
    protected_shell.feed(response.read(2_000_000).decode("utf-8"))
    assert protected_shell.shell, "Expected authenticated React shell"
    assert not protected_shell.private_demo, "Private demo unexpectedly enabled for fixture"
print("LEX_ROOTLESS_NATIVE_FIXTURE_LOGIN_OK")
when = fixture_last_login(auth_path)
assert when, "Login timestamp not persisted to fixture tenant auth JSON"
datetime.fromisoformat(when)
print("LEX_ROOTLESS_NATIVE_FIXTURE_LOGIN_AND_COMMITTED_AUTH_JSON_WRITE_OK")
