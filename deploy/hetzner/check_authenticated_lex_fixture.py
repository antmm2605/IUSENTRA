"""Exercise the actual isolated Gunicorn login and check committed SQLite state."""
import contextlib
from html.parser import HTMLParser
import http.cookiejar
import json
import os
from pathlib import Path
import sqlite3
import urllib.request


class Csrf(HTMLParser):
    token = None

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if tag == "meta" and values.get("name") == "csrf-token":
            self.token = values.get("content")


assert (os.geteuid(), os.getegid()) == (100, 101)
assert os.environ["IUSENTRA_ROOTLESS_QA_FIXTURE"] == "1"
origin = "http://127.0.0.1:8080"
jar = http.cookiejar.CookieJar()
client = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
with client.open(origin + "/login", timeout=8) as response:
    parser = Csrf()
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
    assert b"iusentra-lex-voice-demo" not in response.read(2_000_000)
path = Path(Path("/data/.lex-rootless-fixture-db").read_text(encoding="utf-8")).resolve(strict=True)
assert path.is_relative_to(Path("/data/tenants"))
with contextlib.closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=5)) as db:
    when = db.execute("SELECT ultimo_accesso FROM utenti WHERE username=?", ("lex-qa-owner",)).fetchone()
assert when and when[0]
print("LEX_ROOTLESS_NATIVE_FIXTURE_LOGIN_AND_COMMITTED_DB_WRITE_OK")
