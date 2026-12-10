FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 HF_HUB_OFFLINE=1 \
    HF_HUB_DISABLE_TELEMETRY=1 LEX_VOICE_THREADS=2 \
    LEX_VOICE_STT_DIR=/models/stt LEX_VOICE_TTS_ONNX=/models/tts/it_IT-paola-medium.onnx
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 ffmpeg \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --system --uid 26518 --no-create-home voicepilot
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY server.py turn_pipeline.py audio_ipc.py index.html client.mjs turns.mjs worklet.mjs smoke_audio.py stage_probe.py ./
COPY models/stt /models/stt
COPY models/tts /models/tts
USER 26518:26518
CMD ["python", "server.py"]
