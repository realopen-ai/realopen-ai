#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
if grep -qi microsoft /proc/version 2>/dev/null && [[ "$ROOT" == /mnt/* ]]; then
    # PostgreSQL refuses a data folder whose permissions it cannot set.
    cat >&2 <<EOF
RealOpen-AI is in a Windows folder ($ROOT), where its database cannot run.
Put it in the Linux home folder instead. In the Ubuntu terminal:

    cd ~ && git clone https://github.com/realopen-ai/realopen-ai.git
    cd realopen-ai && bash scripts/start-native.sh
EOF
    exit 1
fi
if command -v apt-get >/dev/null 2>&1 && command -v python3 >/dev/null 2>&1 &&
    ! python3 -c 'import ensurepip' >/dev/null 2>&1; then
    # Ubuntu and Debian ship Python without the part that creates environments.
    sudo apt-get -o Acquire::Retries=3 update
    sudo env DEBIAN_FRONTEND=noninteractive apt-get -o Acquire::Retries=3 install -y python3-venv
fi
if command -v python3.12 >/dev/null 2>&1; then
    exec python3.12 "$ROOT/scripts/run-native.py" "$@"
fi
if ! command -v python3 >/dev/null 2>&1; then
    if [[ "$(uname -s)" == Darwin ]]; then
        if ! command -v brew >/dev/null 2>&1; then
            /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
        fi
        "$(command -v brew || echo /opt/homebrew/bin/brew)" install python@3.12
        export PATH="/opt/homebrew/opt/python@3.12/bin:/usr/local/opt/python@3.12/bin:$PATH"
    elif command -v apt-get >/dev/null 2>&1; then
        sudo apt-get -o Acquire::Retries=3 update
        sudo env DEBIAN_FRONTEND=noninteractive apt-get -o Acquire::Retries=3 install -y python3 python3-venv
    else
        echo "Install Python 3.11+ first, then rerun this script." >&2
        exit 1
    fi
fi
exec python3 "$ROOT/scripts/run-native.py" "$@"
