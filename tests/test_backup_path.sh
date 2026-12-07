#!/usr/bin/env bash
# C2: Verify primary/backup path failover and recovery.
# Uses the existing C1/C4 pipeline; does not implement a failover watcher.

set -Eeuo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

if [ "$(id -u)" -ne 0 ]; then
    echo "ERROR: Run this test as root (inside the course container, you are already root)."
    exit 1
fi

PRIMARY_CUT=0

cleanup() {
    local result=$?
    trap - EXIT

    if [ "$PRIMARY_CUT" -eq 1 ]; then
        echo
        echo "CLEANUP: Restoring primary links..."

        ip link set dev s3-eth1 up || true
        ip link set dev s1-eth1 up || true
        sleep 2

        if make apply; then
            echo "CLEANUP: Pipeline reapplied after link restoration."
        else
            echo "WARNING: Could not reapply primary flows."
            result=1
        fi
    fi

    exit "$result"
}
trap cleanup EXIT

check_flow() {
    local switch="$1"
    local vlan="$2"
    local destination="$3"
    local output_port="$4"

    if ! ovs-ofctl -O OpenFlow13 dump-flows "$switch" |
        grep -E "dl_vlan=$vlan,dl_dst=$destination actions=.*output:$output_port([,]|$)" >/dev/null; then
        echo "ERROR: Expected forwarding rule missing on $switch (VLAN $vlan, port $output_port)."
        return 1
    fi
}

apply_and_expect() {
    local expected="$1"
    local output

    output="$(make apply 2>&1)" || {
        printf '%s\n' "$output"
        return 1
    }

    printf '%s\n' "$output"

    if ! grep -F "path=$expected" <<< "$output" >/dev/null; then
        echo "ERROR: Expected path=$expected."
        return 1
    fi
}

echo "======================================"
echo " C2 BACKUP PATH TEST"
echo "======================================"

echo
echo "[1/5] Checking primary-path connectivity..."
make verify

echo
echo "[2/5] Cutting the primary connection..."
PRIMARY_CUT=1
ip link set dev s3-eth1 down
ip link set dev s1-eth1 down
sleep 2

echo
echo "[3/5] Applying and checking backup-path flows..."
apply_and_expect backup

# Startup traffic from s3 to st2 must use s3 port 2.
check_flow s3 1010 02:77:10:00:00:12 2

# Return traffic from s4 to st1 must use s4 port 2.
check_flow s4 1010 02:77:10:00:00:11 2

echo "BACKUP FLOWS OK: both leaves forward through port 2."

echo
echo "[4/5] Verifying connectivity and tenant isolation over backup..."
make verify

echo
echo "[5/5] Restoring the primary connection..."
ip link set dev s3-eth1 up
ip link set dev s1-eth1 up
sleep 2

PRIMARY_CUT=0

apply_and_expect primary

check_flow s3 1010 02:77:10:00:00:12 1
check_flow s4 1010 02:77:10:00:00:11 1

echo "PRIMARY FLOWS OK: both leaves forward through port 1."

make verify

echo
echo "======================================"
echo " BACKUP PATH TEST PASSED"
echo "======================================"