# ADR-001: One YAML intent file validated by our own YANG model
Date: 2026-11-30   Owner: Min Han   Part: C1   Status: Accepted

## 1. Decision and why it matters to Teras Hub
The whole desired network lives in intent/teras-hub.yaml and is checked against
yang/teras-hub.yang before any change. Teras Hub wants the next engineer to change
the network safely; a wrong tag or address would merge tenants or expose the
building systems (CCTV, door access).

## 2. Options considered
- A: YAML intent + our YANG model, validated with yanglint, plus a few Python rules
- B: YAML intent + JSON Schema only
- C: No schema; Python asserts inside the deploy script

## 3. Choice and evidence
Chose A. YANG is the course's modelling language (Week 8) and expresses our key
rules directly: unique tag, unique MAC, address pattern 10.77.x, leafref for
tenant names, a must rule for building isolation. Evidence: tests/test_bad_intent.sh
rejects all 6 bad files (docs/evidence/c1-bad-intent.txt, commit 5458822).
Rules YANG cannot express cleanly (host IP inside its tenant prefix) are in Python.

## 4. Costs and what would make us change
- Cost: two layers to maintain (YANG + Python rules); yanglint must be installed.
- Revisit if: more than ~5 rules end up in Python, or we move to devices that
  accept YANG directly over NETCONF/RESTCONF (then reuse the model there).
