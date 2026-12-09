# ADR-004: Failover method for Teras Hub

- **Status:** Proposed; implementation and verification complete, decision
  pending review
- **Date:** 2026-12-09
- **Owner:** Saad

## Context

Teras Hub has two leaf-to-core paths. C3 must compare controller-driven
OpenFlow failover with traditional VLAN switching using RSTP. Both approaches
must preserve tenant VLAN separation and restore connectivity when the primary
link fails.

## Options

1. **OpenFlow watcher:** poll the controller's port state and reapply the
   intent-rendered flows with the existing pipeline. This keeps policy and
   forwarding changes in the intent pipeline, but recovery depends on polling
   and controller/API availability.
2. **OVS VLAN learning with RSTP:** configure access/trunk VLANs and let OVS
   handle loop prevention and reconvergence. This is distributed and does not
   need the watcher for link recovery, but the path selection and convergence
   behavior are controlled by spanning-tree state rather than the intent.

## Measurement and decision

Before measuring, the watcher can be exercised without Mininet by running
`bash tests/test_failover_watch.sh` in an environment with `yanglint` and an
unused port 8080. It uses the fake controller and verifies that s3's flow
changes to output port 2 on failure, then returns to port 1.

Run `bash tests/measure_failover.sh` inside the course container with the
Mininet topology active. It pauses and restarts any existing C3 watcher around
the comparison so it cannot overwrite RSTP's temporary flows. It uses
`host.docker.internal` for the controller API when available; set `TERAS_API`
explicitly if your setup differs. The script records the time from cutting the
primary s3-s1 link until a one-packet ping from `st1` to `st2` succeeds. The
2026-12-09 course-container run completed all six samples and exited cleanly.
The measurement is coarse because each probe has a one-second timeout.

| Method | Recovery samples (ms) | Connectivity after recovery |
|---|---|---|
| OpenFlow watcher | 1133, 1137, 1150 (median 1137) | 3/3 probes recovered |
| OVS VLAN + RSTP | 13, 15, 11 (median 13) | 3/3 probes recovered |

In this run, RSTP's median recovery was 1124 ms lower than OpenFlow's. The
observed ranges were 11-15 ms for RSTP and 1133-1150 ms for OpenFlow. This
suggests faster RSTP recovery in this topology and setup, but only three samples
were collected per method; it is not evidence that the same difference will
hold under other loads or topologies. A lost one-packet probe can add roughly
one second because of its timeout. The script completed its cleanup, the final
pipeline apply reported no remaining changes, and `make verify` passed all 36
checks.

Choose based on recovery performance and operational needs, including
controller dependence and keeping policy in the intent pipeline, before
changing the status to **Accepted**.

## Consequences

- `tools/failover_watch.py` uses the existing intent and pipeline for
  OpenFlow-based failover.
- `tools/l2_mode.py` provides a temporary VLAN/RSTP comparison mode and
  restores the intent-driven pipeline rules on exit.
- Measurements must be collected on the course Mininet/Ryu setup; offline
  controller tests do not represent dataplane convergence time.
