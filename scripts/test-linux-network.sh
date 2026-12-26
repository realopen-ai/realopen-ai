#!/bin/bash
# CI: the page is reachable from this computer only, until the app is told otherwise.
# Needs a running app (make up).
set -euo pipefail

address=$(hostname -I | awk '{print $1}')
page() { curl -s -o /dev/null -m 5 -w '%{http_code}' "http://$1/" || true; }
expect() {
    for _ in {1..30}; do
        [[ "$(page localhost)" == 200 && "$(page "$address")" == "$1" ]] && return 0
        sleep 1
    done
    echo "Expected $1 from the network address, got $(page "$address")" >&2
    make network
    return 1
}

expect 000
curl -fsS -X PUT -H 'content-type: application/json' -d '{"open": true}' \
    http://localhost/api/network-access
expect 200
make network | tee network.txt
grep -q "http://$address" network.txt
make network-off
expect 000
echo "Network access opens and closes"
