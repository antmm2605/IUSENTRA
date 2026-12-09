"""Real server-side audio models + Chromium with a controlled virtual audio source."""
import base64
import os
import threading
import time
from playwright.sync_api import expect, sync_playwright
from server import Speech, make_server

SOURCE = """
(() => {
  let context, destination, input;
  navigator.mediaDevices.getUserMedia = async () => {
    context = new AudioContext({sampleRate:16000});
    await context.resume();
    destination = context.createMediaStreamDestination();
    return destination.stream;
  };
  window.supplyMicrophoneAudio = async b64 => {
    const bytes = Uint8Array.from(atob(b64), x => x.charCodeAt(0));
    const buffer = await context.decodeAudioData(bytes.buffer);
    input = context.createBufferSource();
    input.buffer = buffer;
    input.connect(destination);
    input.start();
  };
})();
"""

def main():
    speech = Speech()
    server = make_server(speech, {"A": "pilot-synthetic-A", "B": "pilot-synthetic-B"}, port=0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    cases = (
        "Quando ho la prossima udienza del fascicolo Alfa diciassette?",
        "La PEC è stata consegnata?",
        "Quando ho l'udienza del fascicolo Bravo ventiquattro?",
    )
    inputs = [base64.b64encode(speech.synth(q, fixture=True)).decode() for q in cases]
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.environ.get("CHROMIUM", "/usr/bin/chromium"),
                args=["--no-sandbox", "--disable-dev-shm-usage"])
            ctx = browser.new_context(http_credentials={"username":"A", "password":"pilot-synthetic-A"})
            ctx.add_init_script(SOURCE)
            page = ctx.new_page()
            page.on("pageerror", lambda exc: print("BROWSER ERROR", exc, flush=True))
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            page.get_by_role("button", name="Inizia colloquio").click()
            expect(page.locator("#status")).to_have_text("Ti ascolto…")
            for i, expected in enumerate(("18 gennaio", "non posso confermare", "Non trovo un fascicolo")):
                begin = time.monotonic()
                if i == 1: # interrupt the previous audio without clicking any control
                    assert "Lex sta parlando" in page.locator("#status").inner_text()
                page.evaluate("q => window.supplyMicrophoneAudio(q)", inputs[i])
                if i == 1:
                    expect(page.locator("#status")).to_have_text("Ti ascolto…", timeout=3500)
                    print("Virtual mic input → audio interrupted (includes WAV leading silence and browser scheduling):",
                          round((time.monotonic()-begin)*1000), "ms", flush=True)
                expect(page.locator("#answer")).to_contain_text(expected, timeout=25000)
                print(i+1, page.locator("#answer").inner_text(), page.locator("#metrics").text_content(), flush=True)
                if i == 1:
                    expect(page.locator("#status")).to_have_text("Ti ascolto…", timeout=20000)
            page.get_by_role("button", name="Termina colloquio").click()
            expect(page.locator("#status")).to_have_text("Microfono spento")
            browser.close()
    finally:
        server.shutdown(); server.server_close()

if __name__ == "__main__":
    main()
