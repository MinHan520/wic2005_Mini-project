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
primary s3-s1 link until a one-packet ping from `st1` to `st2` succeeds. A clean
2026-12-17 course-container run completed all six samples and exited cleanly.
The measurement is coarse because each probe has a one-second timeout.

| Method | Recovery samples (ms) | Median (ms) | Connectivity after recovery |
|---|---|---|---|
| OpenFlow watcher | 1175, 1155, 1185 | 1175 | 3/3 probes recovered |
| OVS VLAN + RSTP | 1172, 1197, 1184 | 1184 | 3/3 probes recovered |

RSTP's median was 9 ms higher than OpenFlow's in this run. The methods are
effectively tied within this measurement's one-second ping timeout; the 9 ms
difference is far below the resolution needed to claim a real performance
winner. The script completed cleanup and `make verify` passed all 36 checks.

**Decision: for Teras Hub, we choose the OpenFlow watcher.** We do not choose it
because this run proves substantially faster recovery: the medians are nearly
the same. We choose it because it keeps forwarding policy in the existing intent
pipeline and the project can show, plan and verify path changes through the
controller.

The cost is controller and polling dependence: the watcher can only react after
its API/port-state checks and is affected by controller availability. RSTP has
comparable observed recovery and distributed operation, but is less directly tied
to the intended-state pipeline. We would reconsider if larger repeated runs show
RSTP consistently faster or more stable.

## Consequences

- `tools/failover_watch.py` uses the existing intent and pipeline for
  OpenFlow-based failover.
- `tools/l2_mode.py` provides a temporary VLAN/RSTP comparison mode and
  restores the intent-driven pipeline rules on exit.
- Measurements must be collected on the course Mininet/Ryu setup; offline
  controller tests do not represent dataplane convergence time.
