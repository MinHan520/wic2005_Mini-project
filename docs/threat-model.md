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

## AI-era threats
AI makes attacks cheaper and faster rather than new. These are the same kinds of
threat as T1-T7, but done by automated tools or aimed at AI tools we might use.
No new controls were built for A1-A6: this section checks how the protections
built for T2-T6 hold up against AI-driven attacks, and where they do not.

| # | AI-era threat | How it would hit Teras Hub | What we already have | Status |
|---|---|---|---|---|
| A1 | AI agents that scan and exploit on their own [1] | An agent finds Ryu's REST API (no login) and posts flows that merge tenants within seconds | API and OpenFlow port on 127.0.0.1 only (T4); drift is reported (T6) | **Partly**: other machines blocked (`docs/evidence/c6-api-before-after.txt`); anything on the same laptop, including an AI agent, can still reach Ryu, which has no login |
| A2 | Automated scanners harvesting leaked secrets [2] | A token committed to our public repo is used before we notice | Pre-commit secret hook (T3); GitHub push protection as second layer | **Mostly**: hook tested (`docs/evidence/c6-secret-hook.txt`); only in clones with `make hooks`, skippable with `--no-verify`; push protection not tested |
| A3 | Code written by AI assistants [2][3] | Pasted AI code hard-codes a token, publishes Ryu on 0.0.0.0, or installs a package name the AI made up that an attacker has registered | Hook catches secrets; README pins versions (setuptools 67.6.1, eventlet 0.30.2); YANG + `plan` show every change before `apply` | **Partly**: no check against made-up packages, no review for insecure code |
| A4 | Prompt injection into AI ops tools [4] | Text hidden in a log, hostname or intent comment tells an AI assistant to change a tenant tag or run `apply --fix-drift` | Every change must pass YANG (`unique tag`), `plan` before `apply`, and 36 isolation tests; auto-fix only re-applies the approved intent | **Partly, by design**: a harmful tag change is rejected whoever wrote it (`tests/bad-intent/01-duplicate-tag.yaml`), but not tested with a real AI agent; a valid but harmful change still passes YANG, so a person must review the plan |
| A5 | Automated attacks that learn the monitor's rules | (a) Delete flows 4 times on purpose to pause auto-fix, then do the real attack; (b) flap a flow for under 2 s so it is never fixed | Pause raises an ALERT and needs a person; manual-flow ALERT never stops | **Not protected**: known weakness, seen in our own limit demo (`docs/evidence/c5-autofix.txt`) |
| A6 | AI-made spoofing tools | ARP spoofing (T2) or IPv6 neighbour spoofing (T7) become easy to craft | ARP guard (T2) | **Partly**: IPv4 ARP guard tested; IPv6 (T7) and IPv4 data-packet source not covered |

## Known limits
- Port security checks the source MAC and the IP inside ARP, not the source IP of
  IPv4 data packets, so one-way spoofed packets can still be sent.
- A spoofed source MAC gets no answer even with port security off, because leaf
  table 1 has no flow for an unknown MAC; port security's own value is the ARP guard.
- The controller REST API has no login; binding it to 127.0.0.1 limits who can reach it,
  but other containers on the same Docker host can still reach Ryu at 172.17.0.2.
- The secret hook runs per clone (`make hooks`) and can be skipped with
  `git commit --no-verify`; GitHub push protection is the second layer.

## References
1. Anthropic (2025). Disrupting the first reported AI-orchestrated cyber espionage campaign. https://www.anthropic.com/news/disrupting-AI-espionage
2. GitGuardian (2026). The State of Secrets Sprawl 2026 (industry report). https://blog.gitguardian.com/the-state-of-secrets-sprawl-2026/
3. Spracklen, J. et al. (2025). We Have a Package for You! A Comprehensive Analysis of Package Hallucinations by Code Generating LLMs. USENIX Security. arXiv:2406.10279
4. OWASP GenAI Security Project (2025). LLM01:2025 Prompt Injection. https://genai.owasp.org/llmrisk/llm01-prompt-injection/