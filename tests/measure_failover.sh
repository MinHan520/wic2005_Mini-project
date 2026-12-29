#!/usr/bin/env bash
# Compare data-plane recovery time for the OpenFlow watcher and OVS RSTP.

set -Eeuo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

if [ "$(id -u)" -ne 0 ]; then
    echo "ERROR: Run this test as root inside the course container."
    exit 1
fi

SAMPLES="${1:-3}"
TIMEOUT_SECONDS="${2:-60}"

if ! [[ "$SAMPLES" =~ ^[1-9][0-9]*$ ]] || ! [[ "$TIMEOUT_SECONDS" =~ ^[1-9][0-9]*$ ]]; then
    echo "Usage: $0 [positive-sample-count] [positive-timeout-seconds]"
    exit 2
fi

if ! command -v ovs-ofctl >/dev/null || ! command -v ovs-vsctl >/dev/null; then
    echo "ERROR: Open vSwitch tools are required."
    exit 1
fi

mkdir -p logs
WATCH_PID=""
L2_PID=""
RESTORE_WATCHER=0

if [ -z "${TERAS_API:-}" ]; then
    if getent ahostsv4 host.docker.internal >/dev/null 2>&1; then
        TERAS_API="http://host.docker.internal:8080"
    else
        TERAS_API="http://127.0.0.1:8080"
    fi
fi
export TERAS_API

stop_existing_watchers() {
    local pids pid
    pids="$(pgrep -f '[t]ools/failover_watch.py' || true)"
    [ -n "$pids" ] || return 0

    RESTORE_WATCHER=1
    for pid in $pids; do
        kill -TERM "$pid" 2>/dev/null || true
    done
    for pid in $pids; do
        local stopped=0
        for _ in {1..50}; do
            if ! kill -0 "$pid" 2>/dev/null; then
                stopped=1
                break
            fi
            sleep 0.1
        done
        if [ "$stopped" -ne 1 ]; then
            echo "ERROR: existing watcher process $pid did not stop."
            return 1
        fi
    done
}

set_primary_links() {
    ip link set dev s3-eth1 "$1"
    ip link set dev s1-eth1 "$1"
}

wait_for_ping() {
    local deadline=$((SECONDS + TIMEOUT_SECONDS))
    while (( SECONDS < deadline )); do
        if tools/mx st1 ping -n -c 1 -W 1 10.77.10.12 >/dev/null 2>&1; then
            return 0
        fi
        sleep 0.1
    done
    return 1
}

wait_for_primary_flows() {
    local deadline=$((SECONDS + TIMEOUT_SECONDS))
    while (( SECONDS < deadline )); do
        if ovs-ofctl -O OpenFlow13 dump-flows s3 |
                grep -E 'dl_vlan=1010,dl_dst=02:77:10:00:00:12 actions=.*output:1([,]|$)' >/dev/null &&
            ovs-ofctl -O OpenFlow13 dump-flows s4 |
                grep -E 'dl_vlan=1010,dl_dst=02:77:10:00:00:11 actions=.*output:1([,]|$)' >/dev/null; then
            return 0
        fi
        sleep 0.1
    done
    return 1
}

stop_process() {
    local pid="$1"
    [ -n "$pid" ] || return 0
    kill -TERM "$pid" 2>/dev/null || true
    wait "$pid" 2>/dev/null || true
}

apply_with_retry() {
    local attempt output
    for attempt in 1 2 3; do
        if output="$(make apply 2>&1)"; then
            printf '%s\n' "$output"
            return 0
        fi
        printf '%s\n' "$output"
        if [ "$attempt" -lt 3 ]; then
            echo "WARNING: controller apply failed; retrying ($attempt/3)."
            sleep 1
        fi
    done
    echo "ERROR: controller apply failed after 3 attempts."
    return 1
}

cleanup() {
    local result=$?
    trap - EXIT

    set_primary_links up || true
    stop_process "$L2_PID"
    stop_process "$WATCH_PID"
    L2_PID=""
    WATCH_PID=""
    apply_with_retry || result=1
    if [ "$RESTORE_WATCHER" -eq 1 ]; then
        nohup python3 tools/failover_watch.py >logs/failover.log 2>&1 &
        local restart_pid=$!
        local ready=0
        for _ in {1..50}; do
            if grep -q 'C3 watcher started' logs/failover.log; then
                ready=1
                break
            fi
            if ! kill -0 "$restart_pid" 2>/dev/null; then
                break
            fi
            sleep 0.1
        done
        if [ "$ready" -ne 1 ]; then
            echo "ERROR: could not restart the failover watcher."
            result=1
        fi
    fi
    exit "$result"
}
trap cleanup EXIT

measure_one() {
    local mode="$1"
    local sample="$2"
    local started recovered elapsed

    echo
    echo "[$mode] sample $sample/$SAMPLES: establishing primary-path baseline"
    set_primary_links up

    if [ "$mode" = "openflow" ]; then
        if ! wait_for_primary_flows; then
            echo "ERROR: primary-path flows were not active before the sample."
            return 1
        fi
        python3 tools/failover_watch.py --interval 0.2 >"logs/failover-measure.log" 2>&1 &
        WATCH_PID=$!
        ready=0
        for _ in {1..50}; do
            if grep -q 'PATH observed=primary' logs/failover-measure.log 2>/dev/null; then
                ready=1
                break
            fi
            if ! kill -0 "$WATCH_PID" 2>/dev/null; then
                cat logs/failover-measure.log
                echo "ERROR: failover watcher exited unexpectedly."
                return 1
            fi
            sleep 0.1
        done
        if [ "$ready" -ne 1 ]; then
            cat logs/failover-measure.log
            echo "ERROR: watcher did not confirm the primary path."
            return 1
        fi
    else
        rm -f "logs/l2-measure.log"
        echo "L2/RSTP harness: TERAS_API=${TERAS_API:-<unset>} logs/l2-measure.log" > "logs/l2-measure.log"
        python3 tools/l2_mode.py >>"logs/l2-measure.log" 2>&1 &
        L2_PID=$!
        echo "L2/RSTP harness pid=$L2_PID" >> "logs/l2-measure.log"
        for _ in {1..600}; do
            grep -q 'L2/RSTP MODE ACTIVE' logs/l2-measure.log 2>/dev/null && break
            if ! kill -0 "$L2_PID" 2>/dev/null; then
                cat logs/l2-measure.log
                echo "ERROR: L2/RSTP mode exited unexpectedly."
                return 1
            fi
            sleep 0.1
        done
        if ! grep -q 'L2/RSTP MODE ACTIVE' logs/l2-measure.log 2>/dev/null; then
            cat logs/l2-measure.log
            echo "L2/RSTP harness diagnostics:"
            ps -o pid=,stat=,cmd= -p "$L2_PID" 2>/dev/null || echo "process $L2_PID is not running"
            echo "ERROR: L2/RSTP mode did not become active."
            return 1
        fi
    fi

    if ! wait_for_ping; then
        echo "ERROR: baseline connectivity failed in $mode mode."
        return 1
    fi

    echo "Cutting the primary s3-s1 link..."
    set_primary_links down
    started="$(date +%s%3N)"
    if ! wait_for_ping; then
        echo "ERROR: no recovery within ${TIMEOUT_SECONDS}s in $mode mode."
        return 1
    fi
    recovered="$(date +%s%3N)"
    elapsed=$((recovered - started))
    echo "RESULT mode=$mode sample=$sample recovery_ms=$elapsed"

    set_primary_links up
    if [ "$mode" = "openflow" ]; then
        if ! wait_for_primary_flows; then
            echo "ERROR: watcher did not restore primary-path flows."
            return 1
        fi
        stop_process "$WATCH_PID"
        WATCH_PID=""
    else
        stop_process "$L2_PID"
        L2_PID=""
        if ! wait_for_primary_flows; then
            echo "ERROR: pipeline primary-path flows were not restored after RSTP."
            return 1
        fi
    fi
    if ! wait_for_ping; then
        echo "ERROR: connectivity did not recover after restoring the primary link."
        return 1
    fi
}

echo "C3 failover comparison: recovery is the time until a one-packet ping succeeds."
echo "Resolution is limited by the 1-second ping timeout and polling interval."
echo "Raw service logs: logs/failover-measure.log and logs/l2-measure.log"

stop_existing_watchers
make controller
apply_with_retry
for ((sample = 1; sample <= SAMPLES; sample++)); do
    measure_one openflow "$sample"
done

for ((sample = 1; sample <= SAMPLES; sample++)); do
    measure_one rstp "$sample"
done

echo
echo "C3 measurements complete. Record each RESULT line and compare the sample distributions."
