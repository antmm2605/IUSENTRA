FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 HF_HUB_OFFLINE=1 \
    HF_HUB_DISABLE_TELEMETRY=1 LEX_VOICE_THREADS=2 \
    LEX_VOICE_STT_DIR=/models/stt LEX_VOICE_TTS_ONNX=/models/tts/it_IT-paola-medium.onnx
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --system --uid 26518 --no-create-home voicepilot
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
# Riconoscimento sulla scheda video (solo PC dello studio): --build-arg LEX_VOICE_CUDA=1 aggiunge cuBLAS e cuDNN 9 per
# CUDA 12, richiesti da ctranslate2 4.x (circa 1,4 GB). Senza l'argomento l'immagine resta quella per il processore;
# il codice è lo stesso e sceglie da solo (speech_engine.dispositivo_riconoscimento).
ARG LEX_VOICE_CUDA=0
RUN if [ "$LEX_VOICE_CUDA" = "1" ]; then pip install --no-cache-dir "nvidia-cublas-cu12==12.*" "nvidia-cudnn-cu12==9.*"; fi
ENV LD_LIBRARY_PATH=/usr/local/lib/python3.12/site-packages/nvidia/cublas/lib:/usr/local/lib/python3.12/site-packages/nvidia/cudnn/lib
COPY speech_engine.py audio_ipc.py ./
COPY models/stt /models/stt
COPY models/tts /models/tts
USER 26518:26518
CMD ["python", "audio_ipc.py"]
