#!/bin/bash
# CI: a backup brings back chats and files, also those that belong to root.
# Needs a running app (make up).
set -euo pipefail

sql() { docker exec realopen-postgres psql -U realopen -d realopen -Atc "$1"; }
in_app() { docker exec realopen-backend sh -c "$1"; }

sql "INSERT INTO conversations (id, title) VALUES (gen_random_uuid(), 'saved chat')"
in_app 'mkdir -p /app/data/documents/ci && echo saved > /app/data/documents/ci/note.txt
        chmod 600 /app/data/documents/ci/note.txt && echo secret-key > /app/data/state/groq_api_key'
mkdir -p data/sandboxes/ci && echo project > data/sandboxes/ci/main.py

make backup
file=$(ls backups/realopen-*.tar.gz)
if tar tzf "$file" | grep -E "api_key|tool_secrets"; then
    echo "The backup holds keys" >&2
    exit 1
fi

sql "DELETE FROM conversations"
in_app 'rm -r /app/data/documents/ci; echo later > /app/data/documents/later.txt'
rm -r data/sandboxes/ci
echo yes | make restore FILE="$file"

[[ "$(sql "SELECT title FROM conversations")" == "saved chat" ]]
curl -fsS --retry 30 --retry-delay 2 --retry-all-errors http://localhost/api/health
[[ "$(in_app 'cat /app/data/documents/ci/note.txt')" == saved ]]
[[ "$(in_app 'cat /app/data/state/groq_api_key')" == secret-key ]]
in_app 'test ! -e /app/data/documents/later.txt && touch /app/data/documents/new.txt'
[[ "$(cat data/sandboxes/ci/main.py)" == project && -w data/sandboxes/ci ]]
[[ ! -e data/.restoring ]]
ls backups/before-restore-*.tar.gz
echo "Backup and restore work"
