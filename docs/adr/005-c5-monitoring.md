# ADR-005: What we measure and what the auto-fix may do
Date: 2026-12-14   Owner: Adith   Part: C5   Status: Accepted

## 1. Decision and why it matters to Teras Hub
The dashboard shows (1) traffic per tenant and (2) ping time per tenant, plus link and drift health. The only automatic fix is re-applying the approved intent when pipeline flows go missing or are changed. Tenants (start-up, research, building) notice a broken network before we do unless we measure it from their side.

## 2. Options considered
- A: Own Python monitor polling the controller API + one ping per tenant, simple web page and /metrics
- B: Prometheus + Grafana containers scraping the same data
- Auto-fix options: re-apply intent (chosen) / restart switches / delete unknown flows

## 3. Choice and evidence
Chose A: runs inside the course container with no extra images; /metrics keeps B possible later. Re-applying intent only puts back changes already checked by YANG. Restarting switches would cut every tenant; deleting unknown flows could remove an engineer's deliberate fix.

Evidence (docs/evidence/c5-autofix.txt, c5-monitor.csv, screenshots c5-*.png):
- Repair: deleted start-up's VLAN 1010 flows on s3 -> 3 pipeline flows missing, start-up ping lost, auto-fix re-applied intent around 6 seconds after the delete (03:12:57 -> 03:13:03, 03:13:37 -> 03:13:43); re-plan clean, all probes OK. Research and building were not affected.
- Limit: deleted the same flows 4 times in 10 min -> fixes 1-3 worked, 4th time auto-fix paused + ALERT "limit reached (3 in 10 min) - paused, needs a person" (03:14:22); flows stayed missing until a person ran apply.
- Manual flow: added a flow by hand (cookie 0x0, priority 500) -> Manual flows: 1 + ALERT, NOT removed for ~4 min until `apply --fix-drift`; no auto-fix.
- Failover: ran the C2/C3 backup-path test with the watcher on -> 36/36 on both paths, one start-up ping WARN (11:48:17) and no auto-fix, because a single bad poll is not acted on.

## 4. Costs and what would make us change
- Limits: 2 polls in a row, max 3 fixes / 10 min, 30 seconds apart, never deletes manual flows, pauses if the plan is not clean or a tenant ping is lost after fixing.
- Cost: ping every 2 seconds is around 0.7 kbit/s per tenant (most of the idle traffic on the dashboard); polling limits repair to around 4-6 seconds, so tenants see a few seconds of loss.
- Lessons: the monitor repeats the same ALERT every poll (one manual flow gave 114 lines in 4 min); `make monitor` overwrites monitor.log on restart (the CSV is appended, so we kept it); restarting the monitor also clears a pause. Reaching Ryu via host.docker.internal timed out around 1 in 40-80 requests, so we point TERAS_API at the Ryu container directly (172.17.0.2:8080).
- Revisit if: more than 20 switches (polling gets slow -> move to streaming
  telemetry), or alerts need to reach someone off-screen (send once per new
  problem instead of every poll).