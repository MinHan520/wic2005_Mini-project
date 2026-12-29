#!/usr/bin/env bash
# Records the whole network state for the report, under one label.
# Run INSIDE the course container from /lab, after `make rebuild`:
#     bash tools/capture_state.sh pre-curveball
#     bash tools/capture_state.sh post-curveball
# Output: docs/evidence/state-<label>/  (one file per check + summary.txt)
# NEVER run this while unrecorded curveball edits are live - it applies the
# intent and would wipe them. Use tools/investigate.py for that.
set -u
LABEL=${1:?usage: bash tools/capture_state.sh pre-curveball|post-curveball}
cd "$(dirname "$0")/.." || exit 1
OUT=docs/evidence/state-$LABEL
mkdir -p "$OUT"
SUM=$OUT/summary.txt
{
  echo "State capture: $LABEL"
  echo "Date: $(date '+%Y-%m-%d %H:%M:%S %Z')"
  ref=$(sed 's#ref: ##' .git/HEAD 2>/dev/null); echo "Commit: $(cat ".git/$ref" 2>/dev/null || grep " $ref$" .git/packed-refs 2>/dev/null | cut -c1-40 || echo "$ref")"
  echo "TERAS_API=${TERAS_API:-unset}"
  echo
  printf '%-28s %-6s %-9s %s\n' STEP EXIT RESULT EXPECTED
} > "$SUM"

# run <file> <expected exit code> <what it proves> <command...>
run() {
  f=$1; want=$2; why=$3; shift 3
  echo; echo "=== $f: $*"
  { echo "\$ $*"; echo "# $(date '+%H:%M:%S')  proves: $why"; echo; } > "$OUT/$f.txt"
  "$@" 2>&1 | tee -a "$OUT/$f.txt"
  rc=${PIPESTATUS[0]}
  echo "# exit code: $rc" >> "$OUT/$f.txt"
  if [ "$want" = any ] || [ "$rc" = "$want" ]; then r=PASS; else r=FAIL; fi
  printf '%-28s %-6s %-9s %s\n' "$f" "$rc" "$r" "exit $want - $why" >> "$SUM"
}
# Same, but only if the test script exists in this repo.
runif() { if [ -f "$5" ]; then run "$@"; else
  printf '%-28s %-6s %-9s %s\n' "$1" - SKIPPED "$5 not in repo" >> "$SUM"; fi; }

flows() { for s in s1 s2 s3 s4; do echo "== $s"; ovs-ofctl -O OpenFlow13 dump-flows "$s"; done; }

run   01-controller      0 "C4 controller API reachable"            curl -sf "${TERAS_API:-http://127.0.0.1:8080}/stats/switches"
run   02-check           0 "C1 intent passes YANG + rules"          python3 pipeline/net.py check
runif 03-bad-intent      0 "C1 all bad intents rejected"            bash tests/test_bad_intent.sh
run   04-plan            0 "C4 live = intent (0 changes, no drift)" python3 pipeline/net.py plan
run   05-apply-again     0 "C4 re-running changes nothing"          python3 pipeline/net.py apply
run   06-verify          0 "C2/C4 36/36 reach + isolation"          python3 pipeline/net.py verify
run   07-flow-tables     0 "C4 every rule has cookie 0x77"          flows
runif 08-investigate     0 "Curveball check: 0 diffs, 0 leaks"      python3 tools/investigate.py "$OUT/investigate" --no-verify
# These change the network on purpose and put it back:
runif 09-backup-path     0 "C3 failover keeps 36/36 on backup"      bash tests/test_backup_path.sh
runif 10-port-security   0 "C6 spoofed ARP dropped"                 bash tests/test_port_security.sh
runif 11-curveball-check 0 "Curveball auto-check catches edits"     bash tests/test_curveball.sh
# Prove everything was restored:
run   12-plan-final      0 "network back to intent after tests"     python3 pipeline/net.py plan
run   13-verify-final    0 "36/36 at the end"                       python3 pipeline/net.py verify

echo; cat "$SUM"
grep -q " FAIL " "$SUM" && { echo; echo "Some steps FAILED - read $OUT/<step>.txt before using this as evidence."; exit 1; }
exit 0
