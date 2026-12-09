"""Authenticated request against the live, network-disabled pilot via its Unix socket."""
import base64
import http.client
import json
import os
import socket
import subprocess
import uuid
from server import Synthesis, NO_ACCESS


class UnixConnection(http.client.HTTPConnection):
    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX)
        self.sock.settimeout(self.timeout)
        self.sock.connect(os.environ["LEX_VOICE_SOCKET"])


def main():
    speech = Synthesis()
    c = UnixConnection("localhost", timeout=35)
    auth = base64.b64encode(("A:" + os.environ["LEX_VOICE_KEY_A"]).encode()).decode()
    client = str(uuid.uuid4())
    c.request("GET", "/")
    r = c.getresponse()
    assert r.status == 401
    r.read()
    ref = ""
    for seq, (question, want) in enumerate((
        ("Quando ho la prossima udienza del fascicolo Alfa diciassette?", "18 gennaio"),
        ("La PEC è stata consegnata?", "non posso confermare"),
        ("Quando ho l'udienza del fascicolo Bravo ventiquattro?", NO_ACCESS),
        ("Quando ho l'udienza del fascicolo Bravo venticinque?", NO_ACCESS),
    ), 1):
        a = subprocess.check_output(["ffmpeg","-v","error","-i","pipe:0","-ac","1","-ar","16000","-f","wav","pipe:1"],
                                    input=speech.synth(question, fixture=True))
        # ffmpeg emits streaming placeholder lengths on pipes; canonicalize the WAV header.
        import io, wave
        with wave.open(io.BytesIO(a), "rb") as source:
            pcm = source.readframes(source.getnframes())
        out = io.BytesIO()
        with wave.open(out, "wb") as target:
            target.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
            target.writeframes(pcm)
        c.request("POST", "/api/turn", out.getvalue(), {
            "Authorization": "Basic "+auth, "Origin": "http://localhost",
            "X-Voice-Client":client, "X-Voice-Seq":str(seq), "X-Voice-Case":ref,
            "Content-Type":"audio/wav",
        })
        result = c.getresponse()
        assert result.status == 200, (seq, result.status)
        body = json.loads(result.read())
        assert want in body["text"] and base64.b64decode(body["audio"]).startswith(b"RIFF"), (seq, body["text"])
        ref = body["case"] or ""
        print(f"staging case {seq}: PASS ({body['server_ms']} ms)", flush=True)
    c.close()


if __name__ == "__main__":
    main()
