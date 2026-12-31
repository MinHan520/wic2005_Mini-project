# ADR-007: Audit the live switch rules in every verify

Date: [date the group decides]   Owner: Min Han   Part: Curveball   Status: Proposed

## 1. Decision and why it matters to Teras Hub

`make verify` now also compares every live rule with the intent and traces who can reach whom.
It fails if a rule differs or if a tenant can reach another tenant.

Two hand-made edits had gone in without a record. One let a start-up host send frames to the
CCTV camera, which breaks the client's rule that no tenant may reach the building systems.
Our checks missed the leak for two reasons:

- `plan` trusts the cookie label, so a rule with a fake label looked like a normal update.
- `verify` only checks who answers. The leak was one-way, so nothing answered.

## 2. Options considered

- **A. Remove the two rules and stop there.** Fast, but the same edit could return unnoticed.
- **B. Audit live rules in every verify.** Catches label edits, unknown rules and one-way leaks.
- **C. Keep a log of every rule the pipeline installs.** Shows which rules aren't ours, but not
  whether a rule opens a path between tenants.
- **D. Delete every unknown rule automatically.** Could remove an emergency fix, and destroys the
  evidence before anyone reads it.

## 3. Choice and evidence

[Group to confirm] We chose B.

- s2 edit: keep the rule and restore its label. Its match and action equal the intent.
- s4 edit: reverse it. It is not in the intent, breaks building isolation, and was used.
- Before the fix, with the leak in place: `verify` alone still reported 36/36 passed.
- Same moment, `investigate.py` (exit 3): s2 LABEL CHANGED, s4 UNRECORDED RULE with 3 packets,
  and one cross-tenant path, st2 -> cctv1.
- Fix through the pipeline (`make reverse`): 0 changes left. `make verify` then showed
  0 differences, 0 cross-tenant paths and 36/36 passed.
- Both edits re-created: `make verify` stopped with exit 3 and named both rules and the path.
- Cleaned up through the pipeline: the network matched the intent again.

Run on the course container, 2026-12-31 02:59 UTC. Output: `docs/curveball/05-auto-check.txt`
and `docs/curveball/fix-run/`. The test re-creates known edits; it is not a blind investigation.

## 4. Costs and what would make us change

- The audit runs when `verify` runs, so an edit made between runs stays hidden until the next one.
- A useful emergency rule also fails the audit until someone adds it to the intent or reverses it.
- It shows that a rule was used, but not who added it or who sent the traffic.
- We would run it on a timer if hand edits became common or more people had switch access.
