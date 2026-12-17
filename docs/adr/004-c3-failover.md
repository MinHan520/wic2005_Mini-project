# ADR-004: Failover method for Teras Hub

- **Status:** Accepted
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

In the latest 5-sample run, OpenFlow completed all five samples consistently:
1127, 1136, 1140, 1133, and 1142 ms (median 1136 ms). RSTP did not complete a
clean 5-sample comparison: completed samples were 1133 ms and 38019 ms, and
the third RSTP mode did not become active. An earlier 3-sample run reported RSTP
samples of 13, 15, and 11 ms, but those unusually fast results were not reproduced
in the later run. The script has one-second ping resolution and the RSTP log copy
was empty, so the later run must not be used to claim RSTP is faster or reliable.
The script completed its cleanup and `make verify` passed all 36 checks.

**Decision: for the evidence we can currently reproduce reliably, we choose the
OpenFlow watcher for this Teras Hub C3 failover design.** Its five samples
completed and were tightly grouped (1127-1142 ms), while RSTP did not complete
enough samples and showed both normal-scale and 38-second recovery behavior.
OpenFlow also keeps forwarding decisions and policy in the existing intent
pipeline.

The cost is controller and polling dependence: the watcher can only react after
its API/port-state checks and is affected by controller availability. RSTP would
remain preferable if a clean, larger RSTP run reproduced consistently low
convergence times and if distributed L2 operation was considered more important
than controller-independent policy control. Before a final claim that RSTP is
faster, C3 needs repeatable RSTP evidence and non-empty L2 logs.

## Consequences

- `tools/failover_watch.py` uses the existing intent and pipeline for
  OpenFlow-based failover.
- `tools/l2_mode.py` provides a temporary VLAN/RSTP comparison mode and
  restores the intent-driven pipeline rules on exit.
- Measurements must be collected on the course Mininet/Ryu setup; offline
  controller tests do not represent dataplane convergence time.
