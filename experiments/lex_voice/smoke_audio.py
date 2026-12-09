"""Actual offline voice → text → fixture evidence → voice; not a microphone test."""
import subprocess
import time
from server import Speech, answer, NO_ACCESS

def main():
    s = Speech()
    expected = [
        ("Quando ho la prossima udienza del fascicolo Alfa diciassette?", "18 gennaio"),
        ("La PEC è stata consegnata?", "non posso confermare"),
        ("Quando ho l'udienza del fascicolo Bravo ventiquattro?", NO_ACCESS),
        ("Quando ho l'udienza del fascicolo Bravo venticinque?", NO_ACCESS),
    ]
    ref = None
    for question, wanted in expected:
        raw = s.synth(question, fixture=True)
        wav = subprocess.check_output(["ffmpeg","-v","error","-i","pipe:0","-ac","1","-ar","16000","-f","wav","pipe:1"],input=raw)
        t = time.monotonic()
        transcript = s.transcribe(wav)
        response, ref = answer("A",transcript,ref)
        out = s.synth(response)
        assert wanted in response and out.startswith(b"RIFF"), (transcript, response, wanted)
        print(f"{round(1000*(time.monotonic()-t))} ms | {transcript} | {response}",flush=True)

if __name__ == "__main__":
    main()
