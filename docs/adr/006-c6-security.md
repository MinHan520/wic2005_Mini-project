# ADR-006: Port security in the fabric + secret blocking in Git + locked controller API
Date: 2026-12-16   Owner: Adith   Part: C6   Status: Accepted

## 1. Decision and why it matters to Teras Hub
Three protections: leaf ports accept only the registered host's MAC and its own IP in ARP; a Git hook blocks commits that contain tokens or passwords; and the Ryu controller's API and OpenFlow port are published on 127.0.0.1 only. Teras Hub puts three tenants (start-up, research, building security) on one fabric, so one host pretending to be another, a leaked token, or an open controller would break the separation the whole design depends on (threats T2, T3, T4 in docs/threat-model.md).

## 2. Options considered
- Fabric: A port security rendered from the intent (chosen) / B trust hosts, rely on tenant tags only
- Secrets: A pre-commit hook (chosen) / B GitHub push protection only / C manual review
- Controller: A publish ports on 127.0.0.1 (chosen) / B add a login proxy in front of Ryu / C leave open

## 3. Choice and evidence
- Port security (tests/test_port_security.sh, docs/evidence/c6-port-security*.txt):
  - ON: ARP claiming a fake IP (10.77.10.99) from st1 dropped at leaf1, ARP-guard counter n_packets=4; normal traffic st1 -> st2 still works; make verify 36/36.
  - OFF (intent port-security: false, make deploy): the same ARP spoof got a REPLY, and st2's ARP cache was poisoned so st1 -> st2 stopped answering until the neighbour caches were flushed. This shows the protection really comes from our rule.
  - MAC spoof (02:77:10:00:00:99) got no answer in BOTH runs and the table-0 drop counter stayed 0: it is stopped by leaf table 1, which has no flow for an unknown MAC, not by port security itself.
  - YANG rejects a wrong value: port-security: "yes" -> CHECK FAILED (docs/evidence/c6-yang-bad-value.txt), so the setting cannot be half-on.
- Secret hook (tests/test_secret_hook.sh, docs/evidence/c6-secret-hook.txt): commit with a fake ghp_ token blocked with "COMMIT BLOCKED: this looks like a secret".
- Controller (docs/evidence/c6-api-before-after.txt): before, ports on 0.0.0.0 and the API answered on the laptop's Wi-Fi IP with the switch list; after, ports on 127.0.0.1 only, Wi-Fi IP refused (curl exit 7), localhost works, Mininet still reaches Ryu directly and make verify stayed 36/36.

## 4. Costs and what would make us change
- Cost: every new device must be added to the intent before it works.
- - Cost: hook is per clone (make hooks) and can be skipped with --no-verify. GitHub push protection is the backup. It also gives false positives: it had to skip its own test files and evidence, and any line that sets a word like "token" or "password" to a long value is blocked, even an example.
- Lessons: the failover watcher loads the intent once at start, so during the OFF test it kept re-applying port-security ON until we stopped it; YAML treats `yes` as a string here, which YANG then rejects.
- Not covered: source IP of IPv4 data packets is not checked (one-way spoofed packets still leave), IPv6 neighbour spoofing (T7), the controller has no login, and other containers on the same Docker host can still reach Ryu on 172.17.0.2.
- Revisit if: tenants bring their own devices (then use 802.1X instead of fixed MACs), or the controller runs on a shared server (then add TLS + a login in front of it).