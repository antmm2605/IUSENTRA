#!/usr/bin/env bash
# No network, records, credentials, or published ports in any test container.
set -euo pipefail
artifact=${1:?worker artifact directory required}
readonly image='iusentra-lex-voice-private:40df13b0f955'
readonly expected='sha256:3ed4e811da3a91b358e5286b4cd714e0644ebdde61349031244c37388554b890'
readonly revision='40df13b0f955b35ac64868152d3a5b764c857ead'
(
  cd "$artifact"
  [[ "$(cat source-sha.txt)" == "$revision" && "$(cat image-id.txt)" == "$expected" ]]
  [[ "$(wc -l < lex-worker.tar.gz.sha256)" == 1 ]]
  sha=$(cut -d' ' -f1 lex-worker.tar.gz.sha256)
  [[ "$sha" =~ ^[a-f0-9]{64}$ ]]
  printf '%s  lex-worker.tar.gz\n' "$sha" | sha256sum --strict -c -
  docker load -i lex-worker.tar.gz
)
[[ "$(docker image inspect -f '{{.Id}}' "$image")" == "$expected" ]]
[[ "$(docker image inspect -f '{{index .Config.Labels "org.opencontainers.image.revision"}}' "$image")" == "$revision" ]]
temp=$(mktemp -d)
container=lex-worker-uid-fixture
cleanup() {
  docker rm -f "$container" >/dev/null 2>&1 || true
  sudo rm -rf -- "$temp"
}
trap cleanup EXIT
mkdir "$temp/socket"
chmod 0700 "$temp/socket"
sudo chown 100:101 "$temp/socket"
flags=(--network none --read-only --cap-drop ALL --security-opt no-new-privileges
       --cpus 2 --memory 2g --pids-limit 192 --tmpfs /tmp:rw,noexec,nosuid,size=64m
       -e HOME=/tmp -e PYTHONPATH=/app -e OMP_NUM_THREADS=2 -e OPENBLAS_NUM_THREADS=1
       -e LEX_VOICE_AUDIO_SOCKET=/run/iusentra-lex-voice/speech.sock)
socket_bind="type=bind,source=$temp/socket,destination=/run/iusentra-lex-voice"
docker run --detach --init --name "$container" "${flags[@]}" --user 100:101 \
  --mount "$socket_bind" "$image" python /app/audio_ipc.py >/dev/null
test "$(docker inspect -f '{{.Config.User}}:{{.HostConfig.NetworkMode}}' "$container")" = 100:101:none
ok=0
for unused in $(seq 1 36); do
  [[ "$(docker inspect -f '{{.State.Running}}' "$container")" == true ]] || break
  if sudo test -S "$temp/socket/speech.sock"; then ok=1; break; fi
  sleep 2
done
[[ "$ok" == 1 ]]
[[ "$(sudo stat -c '%u:%g:%a' "$temp/socket/speech.sock")" == 100:101:600 ]]
docker run --rm -i "${flags[@]}" --user 100:101 --mount "$socket_bind,readonly" "$image" python - <<'PY'
import io
import os
import wave
from pathlib import Path
import numpy as np
from audio_ipc import AudioClient, AudioWorkerError
from speech_engine import Synthesis

assert (os.geteuid(), os.getegid()) == (100, 101)
client = AudioClient(Path(os.environ["LEX_VOICE_AUDIO_SOCKET"]))
spoken = Synthesis().synth("Quando ho la prossima udienza?", fixture=True)
with wave.open(io.BytesIO(spoken), "rb") as wav:
    source = np.frombuffer(wav.readframes(wav.getnframes()), dtype="<i2")
    rate = wav.getframerate()
points = np.arange(int(len(source) * 16000 / rate)) * rate / 16000
data = np.interp(points, np.arange(len(source)), source).astype("<i2")
media = io.BytesIO()
with wave.open(media, "wb") as wav:
    wav.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
    wav.writeframes(data.tobytes())
assert "udienza" in client.transcribe(media.getvalue()).casefold()
reply = client.synthesize("Udienza dimostrativa, il diciotto gennaio alle dieci e trenta.")
assert len(reply) > 1024 and reply[:4] == b"RIFF"
try:
    client.transcribe(b"not audio")
except AudioWorkerError:
    pass
else:
    raise AssertionError("Invalid fixture audio was not rejected")
PY
docker run --rm -i "${flags[@]}" --user 101:102 --mount "$socket_bind,readonly" "$image" python - <<'PY'
import os
import socket
assert (os.geteuid(), os.getegid()) == (101, 102)
with socket.socket(socket.AF_UNIX) as probe:
    try:
        probe.connect(os.environ["LEX_VOICE_AUDIO_SOCKET"])
    except PermissionError:
        pass
    else:
        raise AssertionError("Unenrolled process could reach the private socket")
PY
echo 'LEX_PRIVATE_WORKER_EXACT_UID_STT_TTS_AND_SOCKET_ISOLATION_OK'
