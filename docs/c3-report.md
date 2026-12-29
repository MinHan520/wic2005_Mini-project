# C3 — Failover: Report Section

**Owner:** Saad Ahmed Pathan  
**Area:** C3 — one job, two ways (failover)

## 1. Objective and scope

C3 requires one network job to be implemented in two ways and compared using
evidence. My job was failover in the Teras Hub topology. The two primary
s3-to-core uplinks, s3-s1 and s3-s2, provide an alternative path if the primary
link fails. The comparison was:

1. **Controller-driven OpenFlow failover:** an OpenFlow watcher polls controller
   port state and reapplies the appropriate intent-generated forwarding flows.
2. **Traditional VLAN/RSTP switching:** OVS is temporarily configured with
   VLANs and RSTP to provide distributed layer-2 reconvergence without the
   failover watcher.

The work was limited to C3. Network intent and the pipeline are owned by C1/C4;
the Mininet topology is owned by C2. C3 uses those components and does not claim
ownership of them.

## 2. Design and implementation

### 2.1 OpenFlow watcher

The [OpenFlow failover watcher](../tools/failover_watch.py) reads the intent,
polls the controller through the existing pipeline API, determines the live
preferred path, and applies the pipeline flows when the plan contains changes.
Its normal polling interval is configurable. The pipeline's `ignore_drift=True`
behaviour allows C3 to apply intended managed flows without treating unrelated
manual flows as a reason to stop.

The intended path logic uses the primary uplinks unless a primary leaf uplink
is down and backup uplinks are available. The leaves switch to backup together;
this avoids an inconsistent pair of directions that could leave traffic using
the failed core path.

The watcher was integrated into `make rebuild` and can be run/tested separately.
The implementation is intentionally a detector and path-change trigger; it does
not replace the existing intent renderer or define a second set of forwarding
policy.

### 2.2 Traditional VLAN/RSTP mode

[l2_mode.py](../tools/l2_mode.py) provides a reversible comparison mode:

- host ports are configured with tenant VLAN tags;
- inter-switch ports are trunks carrying the tenant VLANs;
- RSTP is enabled;
- primary and backup link path costs favour the primary path;
- switch flows are replaced with `NORMAL`;
- exit restores RSTP/bridge settings and reapplies pipeline flows.

This mode is not the permanent Teras Hub forwarding implementation. It is a
temporary C3 experimental baseline so that controller-driven OpenFlow failover
can be compared with a traditional VLAN/RSTP alternative. Restoration is
important: after RSTP testing, the normal pipeline must be recovered rather than
leaving switches in `NORMAL` forwarding mode.

### 2.3 Offline and live tests

[test_failover_watch.sh](../tests/test_failover_watch.sh) starts the repository
fake controller and verifies the OpenFlow watcher:

- primary path is observed;
- a fake s3 primary uplink failure selects backup and changes s3's output to
  port 2;
- restoring the uplink selects primary and changes s3's output back to port 1.

[measure_failover.sh](../tests/measure_failover.sh) is the live comparison
harness. It:

1. establishes primary flow or RSTP mode;
2. confirms baseline ping connectivity;
3. cuts s3-s1 and s1-s3 primary interfaces;
4. measures time to a successful one-packet ping;
5. restores the link;
6. waits for primary flows/pipeline restoration;
7. runs the other method and cleans up.

The measurement uses `st1` to `st2`, and reports each run as
`RESULT mode=... sample=... recovery_ms=...`.

## 3. Measurement method and results

The 17 December 2026 clean run completed three samples for both methods:

| Method | Recovery samples (ms) | Median (ms) |
|---|---|---|
| OpenFlow watcher | 1175, 1155, 1185 | 1175 |
| OVS VLAN + RSTP | 1172, 1197, 1184 | 1184 |

Both methods recovered in all three samples. RSTP's median was 9 ms higher.
This difference is not evidence that OpenFlow is reliably faster:

- each ping probe is limited to a one-second timeout;
- the script records when a one-packet ping succeeds, so the result has coarse
  resolution and can include scheduling/polling effects;
- only three samples were collected;
- a single run may not represent different controller load or RSTP state.

Raw evidence is preserved in
[c3-results-instrumented.txt](evidence/c3-results-instrumented.txt), and the
RSTP startup/restoration log is in
[c3-rstp.log](evidence/c3-rstp.log). The run completed cleanup and `make verify`
passed 36/36.

## 4. Alternative analysis

### OpenFlow watcher

Advantages:

- uses the existing intent and pipeline, so forwarding changes remain aligned
  with Teras Hub's managed desired state;
- path selection is visible and controlled through code/controller state;
- policy and path changes can be planned/applied consistently with C4;
- the fake-controller test gives an offline functional check.

Costs and limitations:

- recovery depends on controller and API availability;
- it depends on polling and may miss or delay fast transient failures;
- failure detection and recovery can depend on API timing;
- a controller outage may prevent the watcher from applying the backup path even
  if the switches can otherwise forward.

### VLAN/RSTP

Advantages:

- forwarding reconvergence is distributed;
- it does not require the OpenFlow failover watcher to detect the failure and
  push a new path;
- it is an established traditional layer-2 switching approach.

Costs and limitations:

- forwarding is controlled through bridge/port/VLAN/RSTP state rather than the
  intent pipeline;
- temporary C3 configuration must be restored safely;
- RSTP behaviour may vary with topology, timer state and repeated experiments;
- VLAN and RSTP configuration must remain consistent with tenant separation.

## 5. Troubleshooting and challenges

### Environment and setup

Windows PowerShell mount syntax initially caused a Docker bind-mount error
(`empty section between colons`). Using the resolved project path and Docker
bind-mount syntax corrected container startup. Docker Desktop's engine, Linux
mount/file sharing and Ryu availability also needed to be running before the
course container could be tested.

Shell scripts checked out from Windows initially had CRLF-related issues in the
Linux container. Shell files were normalized and `.gitattributes` was added so
shell scripts remain LF formatted.

### Controller and API addressing

The course container can reach Ryu through `host.docker.internal`, but direct
execution of `l2_mode.py` without `TERAS_API` was attempted against
`127.0.0.1:8080` and failed with connection refused. Measurements and RSTP
diagnostics used:

```bash
export TERAS_API=http://host.docker.internal:8080
```

This was an environment/addressing issue, not evidence that RSTP itself was
unable to activate.

### Mininet and pipeline state

At one stage `make verify` reported hosts missing because `make up` had not been
run. Another 24/36 result occurred with the topology running but forwarding
flows absent: only tenant-isolation checks passed. Running `make apply` and
then `make verify` restored the pipeline and reached 36/36. C3 measurements
therefore began only after a healthy, applied topology.

### RSTP repeated startup and logs

Several measurement attempts had intermittent RSTP readiness failures or empty
`logs/l2-measure.log` files. Foreground and repeated direct background tests
showed that `l2_mode.py` can activate and restore correctly. The measurement
run's repeated lifecycle was therefore isolated and diagnosed separately.

The L2 harness was instrumented to record `TERAS_API`, process PID and startup
output. The later clean run activated RSTP for all three samples and preserved
the startup/restoration log. Failed/interrupted runs were not used as successful
C3 evidence.

### Measurement interpretation

An earlier RSTP run showed much faster-looking values, but later repeated runs
did not consistently reproduce them and one run was incomplete. The ADR/report
uses the completed, clean 17 December run rather than selecting the fastest
result or mixing failed and successful runs.

## 6. Decision

For Teras Hub, the project chose the **OpenFlow watcher**.

The reason is not that the clean run proved a large speed advantage: the
medians differed by only 9 ms and were effectively tied for the coarse
measurement method. The choice is primarily architectural:

- it keeps C3 forwarding changes associated with the existing intent/pipeline;
- path changes can be represented, planned and verified with C4;
- the OpenFlow option gives the next network engineer centralized policy and
  state through the controller;
- RSTP remains a valid traditional comparison and could be reconsidered if
  larger tests show clear operational or reliability benefits.

The selected option has a known cost: it depends on controller/API availability
and polling. RSTP distributes reconvergence and would avoid an active
controller/poller for the failover mechanism, but Teras Hub would then need
strong VLAN/RSTP state and restore discipline.

## 7. C3 completion and submission evidence

C3 is complete as an implementation and comparison:

- two failover implementations;
- OpenFlow fake-controller test;
- live six-sample measurement harness;
- clean 3-sample results for both methods;
- reversible RSTP mode and pipeline restoration;
- ADR-004 with alternatives, evidence, choice and costs;
- post-measurement `make verify` 36/36.

For the report/presentation, the C3 owner should cite:

- [ADR-004](adr/004-c3-failover.md);
- [c3-results-instrumented.txt](evidence/c3-results-instrumented.txt);
- [c3-rstp.log](evidence/c3-rstp.log);
- [failover_watch.py](../tools/failover_watch.py);
- [l2_mode.py](../tools/l2_mode.py);
- [measure_failover.sh](../tests/measure_failover.sh).

The final report should state both measurements and their limitation; avoid
claiming that a 9 ms difference proves OpenFlow is faster.
