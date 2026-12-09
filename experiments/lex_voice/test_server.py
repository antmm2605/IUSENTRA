import base64
import http.client
import io
import json
import threading
import unittest
import uuid
import wave
from server import answer, make_server, NO_ACCESS


def wav(seconds=.2, sample=0):
    out = io.BytesIO()
    with wave.open(out, "wb") as file:
        file.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        file.writeframes(int(sample).to_bytes(2, "little", signed=True) * int(seconds*16000))
    return out.getvalue()


class FakeSpeech:
    def __init__(self):
        self.text = "Quando ho la prossima udienza del fascicolo A 17?"
    def transcribe(self, _):
        return self.text
    def synth(self, _):
        return wav()


class Tests(unittest.TestCase):
    def setUp(self):
        self.speech = FakeSpeech()
        self.server = make_server(self.speech, {"A": "a", "B": "b"}, port=0)
        self.thread = threading.Thread(target=self.server.serve_forever)
        self.thread.start()
        self.addr = f"127.0.0.1:{self.server.server_port}"
        self.client = str(uuid.uuid4())

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()

    def post(self, url="/api/turn", origin=None, auth="A:a", seq=1, ref="", data=None):
        headers = {"Host": self.addr, "Origin": origin or f"http://{self.addr}",
                   "X-Voice-Client": self.client, "X-Voice-Seq": str(seq),
                   "X-Voice-Case": ref, "Content-Type": "audio/wav"}
        if auth is not None:
            headers["Authorization"] = "Basic "+base64.b64encode(auth.encode()).decode()
        c = http.client.HTTPConnection(self.addr, timeout=5)
        c.request("POST", url, body=data if data is not None else (wav() if url.endswith("/turn") else b""), headers=headers)
        response = c.getresponse()
        raw = response.read()
        c.close()
        return response.status, json.loads(raw) if raw else None

    def test_routing(self):
        self.assertIn("18 gennaio", self.post()[1]["text"])
        self.speech.text = "La PEC è stata consegnata?"
        self.assertIn("non posso confermare", self.post(ref="A17", seq=2)[1]["text"])
        self.speech.text = "Quando ho l'udienza del fascicolo B 24?"
        foreign = self.post(ref="A17", seq=3)[1]
        self.speech.text = "Quando ho l'udienza del fascicolo B 25?"
        missing = self.post(ref="A17", seq=4)[1]
        self.assertEqual((foreign["text"], foreign["case"]), (missing["text"], missing["case"]))
        self.assertEqual(foreign["text"], NO_ACCESS)
        self.assertEqual(self.post(ref="B24", auth="B:b")[1]["text"], NO_ACCESS)

    def test_guards(self):
        for opts, expected in (({"auth": None},401),({"auth":"A:b"},401),
                ({"origin":"https://other.invalid"},403),({"data":b"x"*100},400)):
            self.assertEqual(self.post(**opts)[0], expected)
        self.assertEqual(self.post(url="/api/cancel",seq=3)[0], 204)
        self.assertEqual(self.post(seq=2)[0],409)
        self.assertEqual(self.post(seq=3)[0],200)

    def test_direct_language_and_correction(self):
        self.assertIn("18 gennaio", answer("A","Prima dimmi la PEC, anzi no: l'udienza del fascicolo A diciassette",None)[0])
        self.assertEqual(answer("A","udienza dell'altro studio","A17"), (NO_ACCESS, None))


if __name__ == "__main__":
    unittest.main()
