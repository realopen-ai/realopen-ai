#!/usr/bin/env bash
# The tunnel's port asks for a password and the usual one does not. Needs a running
# nginx container of the app (make up). Opens nothing to the internet.
#
#     bash scripts/test-linux-tunnel.sh [container]
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
container=${1:-realopen-nginx}
folder=${TUNNEL_FOLDER:-data/tunnel}

ask() { # PORT PATH [curl options]: status of the answer
    docker exec "$container" curl -s -o /dev/null -w '%{http_code}' "${@:3}" "http://127.0.0.1:$1$2"
}
expect() { # WANTED WHAT PORT PATH [curl options]
    local got
    got=$(ask "${@:3}")
    [[ "$got" == "$1" ]] || { echo "$2: $got instead of $1" >&2; exit 1; }
    echo "ok: $2 ($got)"
}
reload() { docker exec "$container" nginx -s reload 2>/dev/null; sleep 2; }
socket=(-H 'Connection: Upgrade' -H 'Upgrade: websocket' --max-time 3)

rm -f "$folder"/{users,cookie.map,cookie.token}
reload
expect 200 "this computer needs no password" 80 /
expect 403 "no password was made yet" 8081 / -u realopen:x

password=$(python3 -c 'import secrets; print(secrets.token_urlsafe(18))')
printf %s "$password" | docker exec -i "$container" mkpasswd -m sha512 | python3 -c '
import pathlib, sys
sys.path.insert(0, "scripts")
import tunnel
tunnel.write_sign_in(pathlib.Path(sys.argv[1]), sys.stdin.read().strip())' "$folder"
reload
cookie=$(sed -n 's/^default \(.*\);$/\1/p' "$folder/cookie.token")
expect 200 "this computer still needs none" 80 /
for path in / /index.html /api/health /health /metrics /ws/voice /api/sandboxes/x/terminal /api/chat/stream; do
    expect 401 "$path without a password" 8081 "$path"
    expect 401 "$path with a wrong password" 8081 "$path" -u realopen:wrong
    expect 401 "$path with a wrong cookie" 8081 "$path" -b realopen_tunnel=yes
done
expect 401 "a socket without a password" 8081 /ws/voice "${socket[@]}"
expect 200 "the page with the password" 8081 / -u "realopen:$password"
expect 200 "the app with the password" 8081 /api/health -u "realopen:$password"
expect 200 "the app with the cookie" 8081 /api/health -b "realopen_tunnel=$cookie"

headers() { docker exec "$container" curl -s -o /dev/null -D - "$@"; }
headers -u "realopen:$password" http://127.0.0.1:8081/ | grep -qi "^set-cookie: realopen_tunnel=$cookie;.*HttpOnly; Secure"
for address in http://127.0.0.1:8081/ http://127.0.0.1/; do
    if headers "$address" | grep -qi set-cookie; then
        echo "$address gives the cookie without a password" >&2
        exit 1
    fi
done
echo "ok: only the right password gives the cookie"
