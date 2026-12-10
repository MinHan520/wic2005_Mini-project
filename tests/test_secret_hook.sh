#!/usr/bin/env bash
# C6 demo: a commit containing a token must be blocked; a clean commit must pass.
cd "$(dirname "$0")/.." || exit 1
git config core.hooksPath tools/hooks
printf 'CONTROLLER_TOKEN = "ghp_%s"\n' "abcdefghijklmnopqrstuvwxyz0123456789" > leak-test.py
git add leak-test.py
if git commit -q -m "test: should be blocked" ; then
  echo "FAIL: commit with a token was accepted"; git reset -q --soft HEAD~1; rc=1
else
  echo "PASS: commit with a token was blocked"; rc=0
fi
git reset -q leak-test.py; rm -f leak-test.py
exit $rc
