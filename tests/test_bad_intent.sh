#!/usr/bin/env bash
# Every file in tests/bad-intent/ MUST be rejected by the check step.
cd "$(dirname "$0")/.." || exit 1
fail=0
for f in tests/bad-intent/*.yaml; do
  if python3 pipeline/net.py check "$f" > /tmp/bad.out 2>&1; then
    echo "FAIL  $f was ACCEPTED (should be rejected)"; fail=1
  else
    echo "PASS  $f rejected: $(sed -n 2p /tmp/bad.out | sed 's/^ *- //' | cut -c1-110)"
  fi
done
python3 pipeline/net.py check > /dev/null || { echo "FAIL  the real intent is rejected"; fail=1; }
[ $fail -eq 0 ] && echo "ALL BAD-INTENT TESTS PASSED"
exit $fail
