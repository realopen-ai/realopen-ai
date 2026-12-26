#!/usr/bin/env bash
# Run by hand from .github/workflows/setup.yml: installs speech on Linux as the
# setup wizard does, lets the app say a sentence and write down what it heard.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."

bash scripts/start-native.sh setup
python=$(ls "$PWD"/data/native/envs/*/backend/bin/python)
(
    cd backend
    REALOPEN_RUNTIME=native REALOPEN_DATA_DIR="$PWD/../data" REALOPEN_STATE_DIR="$PWD/../data/state" \
        HF_HOME="$PWD/../data/huggingface" "$python" -m app.services.voice.model_installer --profile cpu_medium
    REALOPEN_DATA_DIR="$PWD/../data" "$python" - <<'PY'
from app.services.dependencies.pip_persistence import activate_persistent_site_packages

activate_persistent_site_packages()
from transformers import AutoProcessor  # noqa: E402,F401
from qwen_asr import Qwen3ASRModel  # noqa: E402,F401
PY
)

bash scripts/start-native.sh --no-install &
launcher=$!
trap 'kill "$launcher" 2>/dev/null; tail -n 60 data/logs/native/host-runtime.log' EXIT
for _ in $(seq 120); do
    [[ -f data/native/run.json ]] && break
    kill -0 "$launcher"
    sleep 2
done

runtime=http://127.0.0.1:8766
time curl -fsS --max-time 300 -H "Content-Type: application/json" -o said.pcm \
    -d '{"text": "The library opens at nine in the morning and closes in the evening."}' "$runtime/v1/tts"
ffmpeg -loglevel error -y -f s16le -ar 24000 -ac 1 -i said.pcm -f s16le -ar 16000 -ac 1 heard.pcm
time curl -fsS --max-time 300 --data-binary @heard.pcm -H "Content-Type: application/octet-stream" \
    "$runtime/v1/asr?language=English" | tee heard.json
echo
for word in library opens nine morning closes evening; do
    grep -qi "$word" heard.json || { echo "Not understood: $word" >&2; exit 1; }
done
curl -fsS http://127.0.0.1:8000/api/setup/status
echo
