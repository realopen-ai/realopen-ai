#!/usr/bin/env bash
# Runs in an empty Ubuntu/Debian container (see .github/workflows/setup.yml):
# installs the app as a normal user, starts it, cuts the power, starts it again.
set -euo pipefail

if [[ $EUID -eq 0 ]]; then
    export DEBIAN_FRONTEND=noninteractive
    apt-get update -qq
    apt-get install -y -qq sudo git curl procps >/dev/null
    useradd --create-home --shell /bin/bash friend
    echo "friend ALL=(ALL) NOPASSWD:ALL" >/etc/sudoers.d/friend
    git config --system --add safe.directory '*'
    exec sudo -u friend -H bash /source/scripts/test-clean-linux.sh
fi

cd
git clone -q /source realopen-ai
cd realopen-ai
url=http://127.0.0.1:8000

start() {
    bash scripts/start-native.sh "$@" &
    launcher=$!
    for _ in $(seq 1200); do
        if curl -fsS "$url/api/health" >/dev/null 2>&1 && [[ -f data/native/run.json ]]; then
            return
        fi
        kill -0 "$launcher" 2>/dev/null || break
        sleep 2
    done
    echo "The app did not start" >&2
    tail -n 40 data/logs/native/*.log >&2 || true
    exit 1
}

ended() {
    for _ in $(seq 60); do
        pgrep -f "$PWD/data/postgres/native" >/dev/null || return 0
        sleep 1
    done
    echo "The database still runs after $1" >&2
    exit 1
}

start
curl -fsS "$url/" | grep -q "<div id=\"root\""
curl -fsS "$url/api/setup/hardware"
echo

echo "== Power cut"
kill -9 "$launcher"
pkill -9 -u friend postgres || true
pkill -9 -u friend -f "uvicorn|host-runtime-server|valkey-server|redis-server|ollama" || true
sleep 2
test -f data/postgres/native/postmaster.pid
start --no-install

echo "== Closed terminal window"
kill -HUP "$launcher"
wait "$launcher" || true
ended "closing the terminal"

echo "== Ctrl+C"
start --no-install
kill -INT "$launcher" || true
bash scripts/start-native.sh stop
wait "$launcher" || true
ended "stopping"
echo "== All good"
