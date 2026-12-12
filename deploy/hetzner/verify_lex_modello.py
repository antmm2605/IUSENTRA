"""Verifica risoluzione per studio, digest e generazione del modello distribuito."""
import json
import os

import requests

from web.app import create_app
from lex.providers.ollama_runtime import resolved_ollama_runtime
from lex.gateway.config import _modello_predefinito
from scripts.backfill_archivio_batches import _targets, _tenant_context


def verify_speech():
    """Only a synthetic question, never session audio or case data."""
    import io
    import wave

    from web.services.lex_colloquio_audio import _client, _pcm16

    client = _client()
    spoken = client.synthesize("Quali sono le udienze di oggi?")
    with wave.open(io.BytesIO(spoken), "rb") as source:
        if source.getnchannels() != 1 or source.getsampwidth() != 2:
            raise ValueError("unexpected voice format")
        rate = source.getframerate()
        count = source.getnframes()
        samples = memoryview(source.readframes(count)).cast("h")
    # Match the browser's mono 16 kHz PCM and include a short pause for VAD.
    import array
    pcm = array.array("h", (samples[i * rate // 16000] for i in range(len(samples) * 16000 // rate)))
    buf = io.BytesIO()
    with wave.open(buf, "wb") as target:
        target.setparams((1, 2, 16000, 0, "NONE", "NONE"))
        target.writeframes(bytes(6400) + pcm.tobytes() + bytes(16000))
    audio = buf.getvalue()
    if not _pcm16(audio):
        raise ValueError("invalid test recording")
    transcript = client.transcribe(audio)
    return {"synthesis": True, "transcription": bool(transcript.strip()), "topic": "udienz" in transcript.lower()}


def main():
    app = create_app()
    # Keep the independent model and cleanup checks running if audio is unavailable.
    try:
        speech = verify_speech()
    except Exception as exc:
        speech = {"error": type(exc).__name__}
    print(json.dumps({"lex_voice_self_test": speech}), flush=True)
    manager, studios = _targets(app, os.getenv("LEX_VERIFY_TENANT", ""))
    checked = set()
    for slug, owner in studios.items():
        with _tenant_context(app, manager, owner, slug):
            runtime = resolved_ollama_runtime(force_refresh=True)
            gateway_model = _modello_predefinito()
            assert runtime["chat_model"] == gateway_model == os.environ["LEX_MODELLO"], (runtime["chat_model"], gateway_model)
            base = runtime["base_url"].rstrip("/")
            key = (base, gateway_model)
            if key in checked:
                continue
            response = requests.get(base + "/api/tags", timeout=20)
            response.raise_for_status()
            model = next(x for x in response.json()["models"] if x["name"] == gateway_model)
            assert model["digest"] == os.environ["LEX_DIGEST"]
            response = requests.post(base + "/api/chat", json={
                "model": gateway_model,
                "messages": [{"role": "user", "content": "Scrivi una frase in italiano sull'organizzazione dello studio."}],
                "stream": False, "think": False,
                "options": {"num_ctx": 8192, "num_predict": 80, "temperature": 0.2},
            }, timeout=300)
            response.raise_for_status()
            answer = response.json()
            assert answer.get("done") and answer.get("message", {}).get("content", "").strip(), answer
            assert answer["model"] == gateway_model
            checked.add(key)
            print(json.dumps({"chat_model": gateway_model, "gateway_model": gateway_model,
                "digest": model["digest"], "answer": answer["message"]["content"],
                "eval_count": answer.get("eval_count"), "done": answer["done"]}, ensure_ascii=False), flush=True)
    print(json.dumps({"studios_checked": len(studios), "runtimes_checked": len(checked)}), flush=True)


if __name__ == "__main__":
    main()
