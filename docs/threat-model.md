# Teras Hub threat list (C6)

Damage is rated for Teras Hub: 3 tenants (start-up, research,
building systems with CCTV and door access) on one shared network.
Status is updated as protections are built and tested.

| # | Threat | Type | Example | Damage if it happens | Protection | Status |
|---|---|---|---|---|---|---|
| T1 | Tenant reaches building systems | Attacker | Start-up user scans 10.77.30.0/24 to view CCTV or open doors | **Critical**: physical security of the whole building | Tenant tags + default drop (C2); YANG forces `isolated: true` for building (C1) | Built (C2,C1) |
| T2 | MAC / ARP spoofing inside a tenant | Attacker | st1 pretends to be another host to intercept its traffic | **High**: one tenant's data stolen | Port security: own MAC only, own IP in ARP (`security/port-security` in intent) | Built + demo: ARP spoof dropped at leaf1, ARP-guard n_packets=4; with port security off the same spoof got a reply (`docs/evidence/c6-port-security.txt`, `c6-port-security-off.txt`) |
| T3 | Leaked token or password in Git | Leaked password | Controller or GitHub token pushed to the repo | **Critical**: anyone with the token can change the network or repo | Pre-commit secret hook + `.gitignore` for `.env`, `*.token` | Built + tested (`docs/evidence/c6-secret-hook.txt`) |
| T4 | Open controller API and OpenFlow port | Attacker | Ryu container published on `0.0.0.0:8080` and `0.0.0.0:6653`: any machine on the same Wi-Fi can `POST /stats/flowentry/add` or connect a fake switch | **Critical**: full control of every flow | Publish ports on 127.0.0.1 only | Built + tested: before, the API answered on the laptop's Wi-Fi IP; after, Wi-Fi IP refused, localhost works, 36/36 (`docs/evidence/c6-api-before-after.txt`) |
| T5 | Wrong intent merges tenants | Mistake | Research given tag 1010 | **High**: start-up and research data mixed | YANG `unique tag`; bad-intent tests (C1) | Built + tested: 6 bad-intent files all rejected (`docs/evidence/c1-bad-intent.txt`) |
| T6 | Hand change on a switch | Mistake | Engineer adds a flow with `ovs-ofctl` | **Medium**: silent policy hole | Drift detection (`plan` exit code 2, C4); monitor alert (C5) | Built + demo: `plan` reports drift (`docs/evidence/c4-06-drift.txt`); monitor shows "Manual flows: 1" + ALERT and does not remove it (`docs/evidence/c5-autofix.txt`, `c5-manual-flow.png`) |
| T7 | IPv6 neighbour spoofing | Attacker | Fake IPv6 neighbour adverts | **High**: like T2, for IPv6 | Not covered | **Open**: future work |

## Known limits
- Port security checks the source MAC and the IP inside ARP, not the source IP of
  IPv4 data packets, so one-way spoofed packets can still be sent.
- A spoofed source MAC gets no answer even with port security off, because leaf
  table 1 has no flow for an unknown MAC; port security's own value is the ARP guard.
- The controller REST API has no login; binding it to 127.0.0.1 limits who can reach it,
  but other containers on the same Docker host can still reach Ryu at 172.17.0.2.
- The secret hook runs per clone (`make hooks`) and can be skipped with
  `git commit --no-verify`; GitHub push protection is the second layer.