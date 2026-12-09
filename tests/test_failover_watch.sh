#!/usr/bin/env bash
# Exercise the C3 watcher against the repository's fake controller.

set -Eeuo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

TERAS_API="http://127.0.0.1:8080"
export TERAS_API
mkdir -p logs

FAKE_PID=""
WATCH_PID=""

cleanup() {
    local result=$?
    trap - EXIT
    for pid in "$WATCH_PID" "$FAKE_PID"; do
        if [ -n "$pid" ]; then
            kill -TERM "$pid" 2>/dev/null || true
            wait "$pid" 2>/dev/null || true
        fi
    done
    exit "$result"
}
trap cleanup EXIT

if curl -sf "$TERAS_API/stats/switches" >/dev/null 2>&1; then
    echo "ERROR: Controller API already responds at $TERAS_API."
    echo "Stop Ryu or another service on port 8080 before running this offline test."
    exit 1
fi

python3 tests/fake_controller.py >logs/fake-controller-c3.log 2>&1 &
FAKE_PID=$!
for _ in {1..50}; do
    if ! kill -0 "$FAKE_PID" 2>/dev/null; then
        cat logs/fake-controller-c3.log
        echo "ERROR: fake controller failed to start."
        exit 1
    fi
    if curl -sf "$TERAS_API/stats/switches" >/dev/null 2>&1; then
        break
    fi
    sleep 0.1
done
if ! curl -sf "$TERAS_API/stats/switches" >/dev/null 2>&1; then
    echo "ERROR: fake controller did not become ready at $TERAS_API."
    exit 1
fi

python3 pipeline/net.py apply
python3 tools/failover_watch.py --interval 0.1 >logs/failover-watch-test.log 2>&1 &
WATCH_PID=$!

wait_for_log() {
    local text="$1"
    for _ in {1..100}; do
        grep -F "$text" logs/failover-watch-test.log >/dev/null && return 0
        if ! kill -0 "$WATCH_PID" 2>/dev/null; then
            cat logs/failover-watch-test.log
            echo "ERROR: failover watcher exited unexpectedly."
            return 1
        fi
        sleep 0.1
    done
    cat logs/failover-watch-test.log
    echo "ERROR: timed out waiting for '$text'."
    return 1
}

check_output_port() {
    local expected="$1"
    curl -sf "$TERAS_API/stats/flow/3" |
        python3 -c 'import json,sys; data=json.load(sys.stdin)["3"]; sys.exit(0 if any(f.get("match", {}).get("dl_dst") == "02:77:10:00:00:12" and "OUTPUT:'"$expected"'" in f.get("actions", []) for f in data) else 1)'
}

wait_for_log "PATH observed=primary"
curl -sf -X POST "$TERAS_API/fake/link" \
    -H 'Content-Type: application/json' \
    -d '{"dpid":3,"port":1,"up":false}' >/dev/null
wait_for_log "APPLIED path=backup"
check_output_port 2 || {
    echo "ERROR: backup flow on s3 does not output through port 2."
    exit 1
}

curl -sf -X POST "$TERAS_API/fake/link" \
    -H 'Content-Type: application/json' \
    -d '{"dpid":3,"port":1,"up":true}' >/dev/null
wait_for_log "APPLIED path=primary"
check_output_port 1 || {
    echo "ERROR: restored flow on s3 does not output through port 1."
    exit 1
}

echo "C3 WATCHER TEST PASSED: backup selected on failure and primary restored."
