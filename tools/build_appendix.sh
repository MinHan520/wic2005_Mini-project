#!/usr/bin/env bash
# Collects the group's real evidence into ONE file for the report appendix,
# with a checklist showing which marking criterion is still missing evidence.
# Run from the repo root on the Mac:   bash tools/build_appendix.sh
# Output: results/appendix.md  (git-ignored - do NOT commit it).
set -u
cd "$(git rev-parse --show-toplevel)" || exit 1
OUT=results/appendix.md
MAXL=${MAXL:-80}
REPO_URL=$(git config --get remote.origin.url | sed -e 's#git@github.com:#https://github.com/#' -e 's#\.git$##')
mkdir -p results
: > "$OUT"
say() { printf '%s\n' "$*" >> "$OUT"; }
added() { git log --diff-filter=A --format='%ad %h' --date=short -- "$1" | tail -1; }

# status <glob...>: FOUND if a non-empty file matches, EMPTY if only empty ones, else MISSING
status() {
  s=MISSING; first=
  for f in $*; do
    [ -f "$f" ] || continue
    if [ -s "$f" ]; then s=FOUND; first=$f; break; else s=EMPTY; first=$f; fi
  done
  echo "$s${first:+ ($first)}"
}

show() {
  f=$1; title=$2
  [ -f "$f" ] || return 0
  n=$(wc -l < "$f" | tr -d ' ')
  say ""; say "### $title"; say ""
  if [ ! -s "$f" ]; then say "> WARNING: \`$f\` is EMPTY - fix before submitting."; return 0; fi
  a=$(added "$f"); say "Source: \`$f\` · $n lines · first committed ${a:-NOT COMMITTED YET}"
  say ""; say '~~~~'
  if [ "$n" -gt "$MAXL" ]; then
    head -60 "$f" >> "$OUT"; say "... [$((n-75)) lines cut - full file in the repo: $f] ..."; tail -15 "$f" >> "$OUT"
  else cat "$f" >> "$OUT"; fi
  [ -n "$(tail -c1 "$f")" ] && say ""
  say '~~~~'
}
showall() {
  found=0
  for f in $1; do [ -f "$f" ] && { show "$f" "$f"; found=1; }; done
  [ $found = 1 ] || { say ""; say "> MISSING: nothing matches \`$1\` - $2"; }
}

# ---------- criteria checklist: criterion | evidence globs ----------
CRIT='C1 YANG rejects bad intent|docs/evidence/c1-bad-intent.txt
C1 decision record (ADR-001)|docs/adr/001-*.md
C2 topology built from intent|docs/evidence/c2-*
C2 tenants isolated (36 tests)|docs/evidence/state-pre-curveball/06-verify.txt
C2 decision record (ADR-002)|docs/adr/002-*.md
C3 failover two ways - timings|docs/evidence/c3-results-instrumented.txt evidence/c3-results-instrumented.txt
C3 RSTP run log|docs/evidence/c3-rstp* evidence/c3-rstp*
C3 decision record (ADR-004)|docs/adr/004-*.md
C4 rebuild with one command|docs/evidence/c4-01-*
C4 plan before apply|docs/evidence/c4-02-*
C4 apply via API|docs/evidence/c4-03-*
C4 re-run changes nothing|docs/evidence/c4-05-*
C4 manual change detected|docs/evidence/c4-06-*
C4 decision record (ADR-003)|docs/adr/003-*.md
C5 monitor + auto-fix log|docs/evidence/c5-autofix.txt docs/evidence/c5-*.log
C5 measurements (csv)|docs/evidence/c5-*.csv
C5 decision record (ADR-005)|docs/adr/005-*.md
C6 threat model|docs/threat-model.md
C6 protection demo (port security)|docs/evidence/c6-port-security.txt
C6 secret hook demo|docs/evidence/c6-secret-hook*
C6 decision record (ADR-006)|docs/adr/006-*.md
State BEFORE curveball|docs/evidence/state-pre-curveball/summary.txt
CB baseline (clean)|docs/curveball/00-baseline/report.md
CB before edits|docs/curveball/01-before-edits/report.md
CB sealed fingerprint|docs/curveball/sealed-sha256.txt
CB cause: after edits|docs/curveball/02-after-edits/report.md
CB what plan saw|docs/curveball/02-plan-after-edits.txt
CB options compared (ADR-007)|docs/adr/007-*.md
CB fix through pipeline|docs/curveball/03-deploy-fix.txt
CB checked after fix|docs/curveball/04-after-fix/report.md
CB auto-check catches recreated edits|docs/curveball/05-auto-check.txt
CB engineer edits revealed|docs/curveball/sealed-edits.txt
State AFTER curveball|docs/evidence/state-post-curveball/summary.txt'

say "# Appendices - Teras Hub (Group 10)"
say ""
say "All output below is copied unedited from our own runs. Repo: $REPO_URL"
say "Commit: \`$(git rev-parse --short HEAD)\` ($(git log -1 --format=%ad --date=short)) · generated $(date '+%Y-%m-%d %H:%M')"
say ""; say "## Evidence checklist"; say ""
say "| Criterion | Evidence | Status |"; say "| --- | --- | --- |"
missing=0
printf '%s\n' "$CRIT" | while IFS='|' read -r name globs; do
  st=$(status $globs)
  say "| $name | \`$(echo $globs | cut -d' ' -f1)\` | $st |"
done

say ""; say "## Appendix A - Raw logs"
say ""; say "#### A1. C1 intent + YANG";            showall "docs/evidence/c1-*"     "Min"
say ""; say "#### A2. C2 underlay + tenants";       showall "docs/evidence/c2-*"     "Huang Jie: topology build, ovs-vsctl show, tcpdump"
say ""; say "#### A3. C4 pipeline";                 showall "docs/evidence/c4-*"     "Min"
say ""; say "#### A4. C5 monitoring + auto-fix";    showall "docs/evidence/c5-*.txt docs/evidence/c5-*.log" "Adith"
say ""; say "#### A5. C6 security";                 showall "docs/evidence/c6-*.txt docs/evidence/c6-*.log" "Adith"

say ""; say "## Appendix B - Measurements"
say ""; say "#### B1. C3 failover timing";          showall "docs/evidence/c3-* evidence/c3-*" "Saad"
say ""; say "#### B2. C5 monitor samples";          showall "docs/evidence/c5-*.csv" "Adith"

say ""; say "## Appendix C - Test results: whole network before and after the curveball"
for L in pre-curveball post-curveball; do
  say ""; say "#### State: $L"
  showall "docs/evidence/state-$L/summary.txt docs/evidence/state-$L/[0-9]*.txt " \
          "run: bash tools/capture_state.sh $L"
done

say ""; say "## Appendix D - Curveball evidence (in order)"
for f in docs/curveball/00-baseline/report.md docs/curveball/01-before-edits/report.md \
         docs/curveball/sealed-sha256.txt docs/curveball/02-after-edits/report.md \
         docs/curveball/02-plan-after-edits.txt docs/curveball/03-deploy-fix.txt \
         docs/curveball/04-after-fix/report.md docs/curveball/05-auto-check.txt \
         docs/curveball/sealed-edits.txt; do
  if [ -f "$f" ]; then show "$f" "$f"; else say ""; say "> MISSING: \`$f\`"; fi
done

say ""; say "## Appendix E - Decision records (ADR index)"; say ""
say "| ADR | Title | First committed | Link |"; say "| --- | --- | --- | --- |"
for f in docs/adr/[0-9]*.md; do
  case "$f" in *000-*) continue;; esac
  t=$(grep -m1 '^#' "$f" | sed 's/^#* *//'); [ -s "$f" ] || t="**EMPTY - must be written**"
  say "| $(basename "$f" .md | cut -d- -f1) | $t | $(added "$f") | $REPO_URL/blob/main/$f |"
done

say ""; say "## Screenshots to insert as figures"
for f in docs/evidence/*.png docs/evidence/*.jpg docs/curveball/*.png; do [ -f "$f" ] && say "- \`$f\`"; done

echo "Wrote $OUT ($(wc -l < "$OUT" | tr -d ' ') lines)"
echo "Evidence still needed:"
grep -E '\| (MISSING|EMPTY)' "$OUT" | sed 's/^/  /'
grep -E 'FAIL ' docs/evidence/state-*/summary.txt 2>/dev/null | sed 's/^/  FAILED STEP: /'
true
