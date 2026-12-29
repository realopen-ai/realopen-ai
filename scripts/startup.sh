#!/bin/bash
set -euo pipefail

# =============================================================================
# RealOpen-AI — Startup Script
#
# This script performs necessary startup tasks for RealOpen-AI, including:
#   - Starting the Ollama server if it's not already running
#
# Usage:
#   ./scripts/start.sh
# =============================================================================

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
CYAN='\033[0;36m'
NC='\033[0m' # No Color

info()  { echo -e "${BLUE}[INFO]${NC}  $*"; }
ok()    { echo -e "${GREEN}[OK]${NC}    $*"; }
warn()  { echo -e "${YELLOW}[WARN]${NC}  $*"; }
error() { echo -e "${RED}[ERROR]${NC} $*" >&2; }

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export HF_HOME="${HF_HOME:-${PROJECT_ROOT}/data/huggingface}"

# Create .env file if it doesn't exist
create_env_file() {
    local env_file="${PROJECT_ROOT}/.env"

    if [[ -f "$env_file" ]]; then
        ok ".env file already exists"
        return 0
    fi

    cp "$PROJECT_ROOT/.env.example" "$env_file"
    # The example names one profile; use the one of this computer.
    local profile=""
    if bash "$PROJECT_ROOT/scripts/detect-hardware.sh" > /dev/null; then
        profile=$(python3 -c "import json,sys; print(json.load(open(sys.argv[1]))['recommended_profile'])" \
            "$PROJECT_ROOT/data/hardware.json" 2>/dev/null || true)
    fi
    if [[ -n "$profile" ]]; then
        sed -i.bak "s/^HARDWARE_PROFILE=.*/HARDWARE_PROFILE=${profile}/" "$env_file"
        rm -f "$env_file.bak"
    fi
    ok "Created .env from .env.example${profile:+ (profile: $profile)}"
}

# SearXNG signs with it. Every installation has its own.
create_search_key() {
    local env_file="${PROJECT_ROOT}/.env"
    grep -qE '^SEARXNG_SECRET=.+' "$env_file" && return 0
    # The file may end without a line break.
    [[ -z "$(tail -c 1 "$env_file")" ]] || echo >> "$env_file"
    echo "SEARXNG_SECRET=$(python3 -c 'import secrets; print(secrets.token_hex(32))')" >> "$env_file"
}

# Start Ollama Service
start_ollama() {
    if curl -s http://localhost:11434/api/version &> /dev/null; then
        ok "Ollama server is running"
        return 0
    fi

    info "Starting Ollama server..."

    if [[ "$OSTYPE" == "darwin"* ]]; then
        if pgrep -x "Ollama" &> /dev/null; then
            ok "Ollama app is running"
        else
            nohup ollama serve > /dev/null 2>&1 &
            sleep 2
        fi
    else
        nohup ollama serve > /dev/null 2>&1 &
        sleep 2
    fi

    if curl -s http://localhost:11434/api/version &> /dev/null; then
        ok "Ollama server is running"
    else
        warn "Ollama server may still be starting. You can start it manually with: ollama serve"
    fi
}

# Its code is read once, at the start: the file with its number is as old as that.
host_runtime_is_outdated() {
    [[ -f "$1" && -n "$(find "${PROJECT_ROOT}/scripts" "${PROJECT_ROOT}/backend/app" \
        "${PROJECT_ROOT}/profiles.yml" "${PROJECT_ROOT}/backend/poetry.lock" \
        -type f \( -name '*.py' -o -name '*.yml' -o -name '*.lock' \) -newer "$1" -print 2>/dev/null | head -n 1)" ]]
}

host_runtime_is_alive() {
    local pid
    pid="$(cat "$1" 2>/dev/null)" || return 1
    # The number may belong to another program by now. Without -ww, Linux cuts long lines.
    [[ "$pid" =~ ^[0-9]+$ && "$(ps -ww -p "$pid" -o command= 2>/dev/null)" == *host-runtime-server.py* ]]
}

stop_host_runtime() {
    host_runtime_is_alive "$1" || return 1
    local pid
    pid="$(cat "$1")"
    kill "$pid" 2>/dev/null || return 1
    for _ in {1..60}; do
        kill -0 "$pid" 2>/dev/null || return 0
        sleep 0.5
    done
    return 1
}

start_host_runtime() {
    local url="http://127.0.0.1:8766"
    local log_file="${PROJECT_ROOT}/data/host-runtime.log"
    local pid_file="${PROJECT_ROOT}/data/host-runtime.pid"
    local health_response=""

    host_runtime_is_running() {
        health_response="$(curl -fsS "${url}/health" 2>/dev/null)" || return 1
        HEALTH_RESPONSE="${health_response}" python3 - <<'PY'
import json
import os
import sys

try:
    health = json.loads(os.environ["HEALTH_RESPONSE"])
except (json.JSONDecodeError, KeyError):
    sys.exit(1)

if isinstance(health, dict) and "docker" in health:
    sys.exit(0)
sys.exit(1)
PY
    }

    # Ends early when the process has ended.
    wait_for_host_runtime() {
        local tries
        for ((tries = 0; tries < $1; tries++)); do
            host_runtime_is_running && return 0
            sleep 0.5
            host_runtime_is_alive "$pid_file" || return 1
        done
        return 1
    }

    if host_runtime_is_running; then
        if ! host_runtime_is_outdated "$pid_file"; then
            ok "Host runtime is running"
            return 0
        fi
        info "Restarting the host runtime after an update..."
        if ! stop_host_runtime "$pid_file"; then
            warn "The host runtime still runs the version from before the update. Stop it, then try again."
            return 0
        fi
    elif host_runtime_is_alive "$pid_file"; then
        # A second one could not use the port, and its number would replace the
        # number of the first, which nothing could stop any more.
        if ! host_runtime_is_outdated "$pid_file"; then
            info "The host runtime is still starting..."
            if wait_for_host_runtime 120; then
                ok "Host runtime is running"
                return 0
            fi
        fi
        info "Restarting the host runtime, which does not answer..."
        if host_runtime_is_alive "$pid_file" && ! stop_host_runtime "$pid_file"; then
            warn "The host runtime neither answers nor stops. End the process $(cat "$pid_file"), then try again."
            return 0
        fi
    fi
    if ! command -v poetry &> /dev/null; then
        warn "Poetry is unavailable; host runtime was not started"
        return 0
    fi

    info "Starting host runtime (voice acceleration and coding sandboxes)..."
    (
        cd "${PROJECT_ROOT}/backend"
        nohup poetry run python ../scripts/host-runtime-server.py \
            > "${log_file}" 2>&1 &
        echo $! > "${pid_file}"
    )
    if wait_for_host_runtime 20; then
        ok "Host runtime is running"
        return 0
    fi
    if host_runtime_is_alive "$pid_file"; then
        # A slow computer needs longer; the app works without it meanwhile.
        info "The host runtime is still starting. Voice and coding sandboxes follow once it is ready."
        return 0
    fi
    warn "Host runtime did not start. Run 'make voice-install', then 'make'. See ${log_file}"
}

# Docker Engine on Linux does not lead containers to 127.0.0.1 of the computer,
# as Docker Desktop does.
start_docker_relay() {
    [[ "$OSTYPE" == "linux"* ]] || return 0
    local system
    system=$(docker info --format '{{.OperatingSystem}}' 2>/dev/null) || return 0
    [[ "$system" != "Docker Desktop" ]] || return 0
    # Ends by itself when an earlier one still runs.
    nohup python3 "${PROJECT_ROOT}/scripts/docker-host-relay.py" \
        >> "${PROJECT_ROOT}/data/docker-relay.log" 2>&1 &
    info "Leading containers to Ollama and the host runtime (log: data/docker-relay.log)"
}

ensure_sandbox_image() {
    if ! command -v docker &> /dev/null; then
        warn "Docker is unavailable; coding sandboxes will be disabled"
        return 0
    fi
    if docker image inspect realopenai-sandbox:latest &> /dev/null; then
        ok "Sandbox runtime image is available"
        return 0
    fi
    info "Building the sandbox runtime image (first run only)..."
    if docker build -t realopenai-sandbox:latest "${PROJECT_ROOT}/sandbox"; then
        ok "Sandbox runtime image built"
    else
        warn "Sandbox image build failed; run 'make sandbox-build' to retry"
    fi
}

prepare_search_images() {
    info "Preparing search provider images (containers stay stopped until enabled)..."
    if ! python3 "${PROJECT_ROOT}/scripts/search_runtime.py"; then
        warn "Search images could not be prepared. Check Docker/network access and rerun make startup."
    fi
}

main() {
    if [[ "${1:-}" == "stop" ]]; then
        # It would keep its memory and the port that the native version needs.
        local pid_file="${PROJECT_ROOT}/data/host-runtime.pid"
        if [[ -f "$pid_file" ]] && stop_host_runtime "$pid_file"; then
            ok "Host runtime stopped"
        fi
        return 0
    fi
    python3 "${PROJECT_ROOT}/scripts/migrate-storage.py" --check
    # Docker on Linux creates missing folders as root, and the host runtime cannot write there.
    mkdir -p "${PROJECT_ROOT}"/data/{huggingface,models,sandboxes,uploads,state,cache}
    mkdir -p "${PROJECT_ROOT}"/data/{postgres,valkey,native,searxng,tunnel}
    mkdir -p "${PROJECT_ROOT}/data/monitoring/grafana" "${PROJECT_ROOT}/data/monitoring/victoria-metrics"
    create_env_file
    create_search_key
    start_ollama
    prepare_search_images
    ensure_sandbox_image
    start_host_runtime
    start_docker_relay
}

main "$@"
