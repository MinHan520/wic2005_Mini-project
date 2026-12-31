#!/usr/bin/env bash
# Curveball test: re-creates both unrecorded edits, fixes them through the
# pipeline, then re-creates them and shows the new check catching them.
#
# Run in the course container on a clean, running network:
#   bash tests/test_curveball.sh 2>&1 | tee docs/curveball/05-auto-check.txt
set -u
cd "$(dirname "$0")/.." || exit 1

OUT=docs/curveball/fix-run
CCTV_IP=10.77.30.21
CCTV_MAC=02:77:30:00:00:21
FAILED=0
mkdir -p "$OUT"

step() { echo; echo "=== $* ==="; }
pass() { echo "PASS  $*"; }
fail() { echo "FAIL  $*"; FAILED=1; }
# want <expected exit code> <actual exit code> <description>
want() { if [ "$2" = "$1" ]; then pass "$3 (exit $2)"; else fail "$3 (exit $2, expected $1)"; fi; }

investigate() { python3 tools/investigate.py "$OUT/$1" --no-verify > "$OUT/$1.txt" 2>&1; }

make_edits() {
  ovs-ofctl -O OpenFlow13 add-flow s2 \
    "cookie=0x7700000000000abc,table=0,priority=100,in_port=2,actions=output:1" || return 1
  ovs-ofctl -O OpenFlow13 add-flow s4 \
    "cookie=0x0,table=1,priority=300,dl_vlan=1010,dl_dst=$CCTV_MAC,actions=pop_vlan,output:21" || return 1
}

use_leak() {                        # send 3 frames from st2 (start-up) to cctv1
  local pid
  pid=$(pgrep -f "mininet:st2$" | head -1)
  [ -n "$pid" ] || { echo "host st2 is not running"; return 1; }
  mnexec -a "$pid" ip neigh replace "$CCTV_IP" lladdr "$CCTV_MAC" dev st2-eth0
  mnexec -a "$pid" ip route replace "$CCTV_IP/32" dev st2-eth0
  mnexec -a "$pid" ping -c 3 -W 1 "$CCTV_IP" | tail -2
  mnexec -a "$pid" ip route del "$CCTV_IP/32" dev st2-eth0
  mnexec -a "$pid" ip neigh del "$CCTV_IP" dev st2-eth0
}

echo "Curveball test  $(date '+%Y-%m-%d %H:%M:%S %Z')"

# The watcher and the auto-fix can overwrite the edits before we inspect them.
pkill -f "[f]ailover_watch.py"
pkill -f "[m]onitor/monitor.py"

step "0. The network is clean before the edits"
investigate 0-before; rc=$?
if [ "$rc" != 0 ]; then
  cat "$OUT/0-before.txt"
  echo "STOP: the network is not clean (exit $rc). Run make rebuild, then try again."
  exit 1
fi
pass "live rules match the intent"

step "1. Make both edits outside the pipeline, and use the s4 rule"
make_edits || { echo "STOP: could not add the edits"; exit 1; }
use_leak || fail "could not send test frames from st2"

step "2. The old check on its own"
python3 pipeline/net.py verify > "$OUT/2-old-verify.txt" 2>&1; rc=$?
tail -1 "$OUT/2-old-verify.txt"
want 0 "$rc" "old verify misses the leak"

step "3. The investigation finds both edits"
investigate 3-edits; rc=$?
sed -n '/^## 2/,/^## 5/p' "$OUT/3-edits.txt" | grep -v '^## 5'
want 3 "$rc" "tenant leak found"
grep -q "LABEL CHANGED" "$OUT/3-edits.txt" && pass "s2 label edit named" || fail "s2 label edit not named"
grep -q "UNRECORDED RULE" "$OUT/3-edits.txt" && pass "s4 rule named" || fail "s4 rule not named"

step "4. Fix through the pipeline (make reverse, then make verify)"
make reverse 2>&1 | tee "$OUT/4-reverse.txt"
want 0 "${PIPESTATUS[0]}" "pipeline restored the intent"
make verify > "$OUT/4-verify.txt" 2>&1; rc=$?
grep -E "difference\(s\)|cross-tenant path|^VERIFY" "$OUT/4-verify.txt"
want 0 "$rc" "audit and all IP tests pass after the fix"

step "5. Re-create both edits: the new check must catch them"
make_edits || fail "could not re-create the edits"
make verify > "$OUT/5-new-verify.txt" 2>&1; rc=$?
grep -E "CHANGED|UNRECORDED|cross-tenant|Error" "$OUT/5-new-verify.txt"
if [ "$rc" != 0 ] && grep -q "UNRECORDED RULE" "$OUT/5-new-verify.txt"; then
  pass "make verify now fails and names the rule"
else
  fail "make verify did not catch the edits (exit $rc)"
fi

step "6. Clean up through the pipeline"
make reverse > "$OUT/6-reverse.txt" 2>&1
investigate 6-clean; want 0 "$?" "network matches the intent again"

echo
if [ "$FAILED" = 0 ]; then echo "CURVEBALL TEST PASSED"; else echo "CURVEBALL TEST FAILED"; fi
echo "The failover watcher and monitor were stopped: run make watch and make monitor to restart them."
exit "$FAILED"
