"""Exercise the actual isolated Gunicorn login and check committed SQLite state."""
import contextlib
from html.parser import HTMLParser
import http.cookiejar
import json
import os
from pathlib import Path
import sqlite3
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


assert (os.geteuid(), os.getegid()) == (100, 101)
assert os.environ["IUSENTRA_ROOTLESS_QA_FIXTURE"] == "1"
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
path = Path(Path("/data/.lex-rootless-fixture-db").read_text(encoding="utf-8")).resolve(strict=True)
assert path.is_relative_to(Path("/data/tenants"))
with contextlib.closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=5)) as db:
    when = db.execute("SELECT ultimo_accesso FROM utenti WHERE username=?", ("lex-qa-owner",)).fetchone()
assert when and when[0], "Login timestamp not persisted to fixture SQLite"
print("LEX_ROOTLESS_NATIVE_FIXTURE_LOGIN_AND_COMMITTED_DB_WRITE_OK")
