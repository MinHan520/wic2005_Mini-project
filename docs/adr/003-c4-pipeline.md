# ADR-003: Cookie-based plan/apply through the controller REST API
Date: 2026-12-13   Owner: Min Han   Part: C4   Status: Accepted

## 1. Decision and why it matters to Teras Hub
Every change to the network runs check -> plan -> apply -> verify, and only
through the Ryu controller's REST API (ofctl_rest). Each flow the pipeline writes
carries a cookie: 0x77 in the top byte plus a hash of the flow. Teras Hub wants
the next engineer to change the network safely: changes must be checked before
they land, repeatable without side effects, and hand edits must not go unnoticed.

## 2. Options considered
- A: Desired-state diff by cookie, applied through the controller REST API (chosen)
- B: Delete all flows and re-add everything on every run
- C: A shell script of ovs-ofctl commands run on the switches

## 3. Choice and evidence
Chose A. B empties every switch on each run (a traffic gap on every change) and
cannot show what changed. C talks to the switches directly, which the brief
forbids ("apply via API, never by hand"), and cannot detect drift.

Evidence (docs/evidence/):
- Rebuild from the repo with one command: make rebuild -> VERIFY OK 36/36 in
  about 9 s (c4-01-rebuild.txt).
- Plan before apply: "+47 add", while switch s3 still had no flows
  (c4-02-plan-before-apply.txt).
- Apply via API: all flows carry cookie=0x77..., written through
  POST /stats/flowentry/add (c4-03-apply.txt).
- Verify: 36/36 reachability and isolation tests, IPv4 + IPv6 (c4-04-verify.txt).
- Idempotent: second apply and plan show "(0 changes)" (c4-05-idempotent.txt).
- Manual change detected: a hand-added flow (cookie 0x0) was reported as
  "MANUAL CHANGE", plan exited with code 2, apply stopped until --fix-drift was
  given, then 36/36 again (c4-06-drift.txt).
- Hand-edited pipeline flow: changed to drop on s1, st1 lost st2; plan showed
  "~ replace (changed by hand, will restore)"; apply restored it and st1 reached
  st2 again (c4-07-restore.txt).
- Real change: uplinks swapped to core2 by editing the intent; make deploy ran
  check -> plan -> apply -> verify. The plan changed only the 16 forwarding flows
  that point at an uplink (+8 / -8 of 47); traffic left leaf1 on port 2 (core2)
  and verify passed 36/36. Swapped back the same way, 36/36 (c4-08-deploy-change.txt).
- Problem found and fixed: the first rebuild passed 35/36 - the first IPv6 test
  timed out during neighbour discovery. verify now pings same-tenant hosts first;
  every run since is 36/36 (c4-00-first-rebuild-ipv6-timing.txt).

## 4. Costs and what would make us change
- Drift check compares cookie, table, priority and output ports. A hand edit that
  changes only a match field is caught by verify, not by plan.
- The controller REST API has no login; anyone who can reach port 8080 can change
  flows. Drift detection reveals such changes; ADR-006 limits who can reach it.
- verify tests reachability and isolation, not performance.
- Revisit if we move to Containerlab/FRR devices: RESTCONF/NETCONF with a
  candidate datastore and commit/rollback would replace cookies.
