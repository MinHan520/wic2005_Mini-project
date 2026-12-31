# wic2005_Mini-project
## Teras Hub Network (WIC2005 Mini-Project)

### Rebuild everything from scratch
Start Ryu first (Step 1), then inside the course container (Step 3):
```bash
apt-get update && apt-get install -y make   # once per new course container
make setup      # once per new course container
make rebuild    # check -> controller check -> Mininet -> apply -> failover watcher -> verify
```
Daily change workflow after editing `intent/teras-hub.yaml`: `make deploy`

### Address block
- Owner (lowest student ID): SAAD AHMED PATHAN (22114077/1)
- IPv4 10.77.0.0/16
- IPv6 fd00:4077::/32

### Team and ownership
| Member | Matric Number | Area |
|---|---|---|
| Min Han (Leader) | 23005016 | C1 Intent + schema, C4 Pipeline |
| Huang Jie | 23004939 | C2 Underlay and tenants |
| Saad | 22114077 | C3 One job two ways (failover) |
| Adith | 23061484 | C5 Monitoring + auto-fix, C6 Security |

### Working rules
- Meetings: WhatsApp group daily; online call when a part is ready to integrate; notes in `docs/meetings.md`
- Disputes: area owner proposes; majority vote; tie -> leader decides; recorded in an ADR
- `git pull` before you start, every time
- Small commits: one file or one feature each, message says what and why
- Commit on the day you do the work (no back-dating); commit each ADR on the day the decision is made
- Only Min edits `pipeline/`, `intent/`, `yang/` - ask him (or open a pull request) for changes there
- Never commit passwords or tokens (run `make hooks` once - it blocks them)

---

### Curveball: two changes without a record

**Problem.** Two switch rules were changed by hand, outside the pipeline, with no record:

| Switch | Change | Effect | Decision |
|---|---|---|---|
| s2 (core2) | Fake label (cookie) on an existing rule | Traffic unchanged, origin hidden | Keep the rule, restore its label |
| s4 (leaf2) | New rule: start-up frames (tag 1010) for `cctv1` go out of port 21 | Start-up can send to the CCTV camera | Reverse it |

**Cause.** The controller preserves manual rules, and our checks missed the problem: `plan` trusted the label,
and `verify` only checked who answers. The leak was one-way, so all 36 tests still passed.

**Options compared.** (A) remove the rules once, (B) audit the live rules in every `verify`, (C) log every
installed rule, (D) delete unknown rules automatically. We chose **B**: see
[ADR-007](docs/adr/007-curveball-unrecorded-changes.md).

**Fix.** `make verify` now also compares every live rule with the intent and traces who can reach whom. It fails
if a rule differs or a tenant can reach another tenant. `make reverse` restores the intent through the controller API.

**Proof** (real network, 2026-12-31, full output in [05-auto-check.txt](docs/curveball/05-auto-check.txt)):

| Step | Result | Evidence |
|---|---|---|
| 1. Clean network | 0 differences, 0 leaks | [report](docs/curveball/fix-run/0-before/report.md) |
| 2. Both edits made, old check | 36/36 passed, leak missed | [output](docs/curveball/fix-run/2-old-verify.txt) |
| 3. Investigation tool | Both edits found, 1 leak: st2 -> cctv1, 3 packets | [report](docs/curveball/fix-run/3-edits/report.md) |
| 3b. C5 monitor during the leak | startup traffic spikes to ~33 kbit/s (07:04–07:05) while other tenants stay ~0.8; manual flow flagged (manual=1), never auto-removed | [csv](docs/curveball/monitor-attack.csv), [dashboard](docs/curveball/monitor-attack.png) |
| 4. Fixed through the pipeline | 0 differences, 0 leaks, 36/36 passed | [fix](docs/curveball/fix-run/4-reverse.txt), [verify](docs/curveball/fix-run/4-verify.txt) |
| 5. Both edits made again | `make verify` **fails** and names both rules | [output](docs/curveball/fix-run/5-new-verify.txt) |
| 6. Cleaned up | Network matches the intent | [report](docs/curveball/fix-run/6-clean/report.md) |

Run it again on a running network: `make test-curveball`

---

### Step 1 — Install tools & start the controller

**Why**
- `yanglint` (libyang) = standard YANG validator → checks our models/data are valid.
- `ryu.app.ofctl_rest` = REST API on port 8080 → our pipeline applies changes **via API, never by hand**.

Pick the section for your machine 👇

---

#### Option A — Linux / course container (Ubuntu)

```bash
sudo apt update
sudo apt install -y libyang2-tools curl     # older images: libyang-tools
pip install pyyaml pyang                    # add --break-system-packages if pip refuses
yanglint --version                          # expect: yanglint 2.x
```

Start the controller (same one as Week 4 lab):
```bash
ryu-manager ryu.app.ofctl_rest              # or: osken-manager os_ken.app.ofctl_rest
```

---

#### Option B — macOS (no `apt`)

**1. Install tools with Homebrew** (install Homebrew first from https://brew.sh if `brew` is not found)
```bash
brew install libyang                        # gives yanglint (curl is already on macOS)
python3 -m venv .venv && source .venv/bin/activate
pip install pyyaml pyang
yanglint --version                          # newer version (e.g. 6.x) is OK
```
> Don't use `sudo` with `brew`. `.venv/` is in `.gitignore` - never commit it.

**2. Run Ryu in Docker** (Ryu breaks on Python ≥ 3.10, so we use Python 3.9)

Terminal 1 — keep it running:
```bash
docker run -it --rm --name ryu -p 127.0.0.1:8080:8080 -p 127.0.0.1:6653:6653 python:3.9 bash
```
Inside the container:
```bash
pip install "setuptools==67.6.1" wheel
pip install --no-build-isolation ryu
pip install eventlet==0.30.2                # newer eventlet crashes Ryu
ryu-manager ryu.app.ofctl_rest
```
Ready when you see: `wsgi starting up on http://0.0.0.0:8080`

---

#### Check it works (any OS, new terminal)

```bash
curl -s localhost:8080/stats/switches
```
- Expect: `[]` → controller is up, no switches connected yet.
- On macOS, a `%` after the output is just zsh — ignore it.

---

### Step 2 — Connect Mininet to the controller

You need **3 terminals**:

| Terminal | Prompt | Used for |
|---|---|---|
| ① Ryu | `root@<id>:/#` | Controller from Step 1 — leave it running |
| ② Mininet | `root@<id>:/lab#` → `mininet>` | The network |
| ③ Your machine | `...%` or `$` | `curl` checks, `git` |

**1. Start the course container** (terminal ②, from the project folder)
```bash
docker run -it --rm --privileged -p 9000:9000 -v "${PWD}:/lab" -w /lab firdaussahran/netlab-mininet:1.0
```
> `-p 9000:9000` lets you open the C5 dashboard at http://localhost:9000 on your Mac.

**2. Start Mininet, pointing at Ryu** (terminal ②, you are root — no `sudo`)
```bash
mn --topo single,3 --mac --switch ovsk,protocols=OpenFlow13 \
   --controller remote,ip=host.docker.internal,port=6653
```
> Linux users running Ryu directly on the host (no Docker): use `ip=127.0.0.1` from the host, or your host's Docker bridge IP from inside the container.

**3. Check** (terminal ③)
```bash
curl -s localhost:8080/stats/switches     # expect: [1]
curl -s localhost:8080/stats/flow/1       # expect: {"1": []}
```
- `[1]` → switch s1 is connected to Ryu ✅
- `{"1": []}` → no flow rules yet ✅ (normal — our pipeline adds them via the API)
- `pingall` fails at this point — expected, no forwarding rules yet.

**Stop:** `exit` at `mininet>`, then `exit` again to leave the container.

---

### Step 3 — Prepare the course container (every time you start it)

The course container is started with `--rm`, so installed tools are lost on exit.
In terminal ② (prompt `root@...:/lab#`):
```bash
apt-get update && apt-get install -y make   # the course image has no make
make setup
```
Expect:
```text
yanglint: yanglint ...
pyyaml:   6.x
Controller IP for Mininet: 192.168.65.254     (your number may differ)
Controller API OK at http://host.docker.internal:8080
```
- The Makefile finds Ryu through `host.docker.internal` automatically (no exports needed).
- If yanglint can't be installed in the container, run `make check` on your Mac instead (Option B tools).

### Step 4 — Run the Teras Hub network

Needs Ryu running (Step 1) and terminal ② inside the course container:
```bash
make rebuild
```
Expected last line: `VERIFY OK  36/36 tests passed`.

Useful commands:
```bash
make plan                                   # what would change (exit 2 = manual change found)
make deploy                                 # check -> plan -> apply -> verify
make audit                                  # compare live rules with the intent, find tenant leaks
make reverse                                # remove hand-made rules (read logs/audit/report.md first)
make test-curveball                         # re-create both unrecorded edits, fix them, catch them again
tools/mx st1 curl -s 10.77.10.12/id         # run a command inside Mininet host st1 -> "st2"
ovs-ofctl -O OpenFlow13 dump-flows s3       # flows on leaf1
make down                                   # stop Mininet, watcher, monitor
```

---

### Project status and who works on what next

Starter files: Min Han shares `teras-hub-starter.zip` (not in the repo). Use the **latest** copy
(its `tools/` folder must contain `container_setup.sh`). On your Mac:
```bash
cd ~/Downloads && unzip -o teras-hub-starter.zip        # gives ~/Downloads/teras-hub/
S="$HOME/Downloads/teras-hub"                           # use $S in the cp commands below
ls "$S/tools"                                           # must list container_setup.sh
```
> `S` is forgotten when the terminal closes - set it again each session.
> Copy files on the **Mac** (the container cannot see Downloads); test them in the **container**.
Each member copies **only their own files** from `$S`, tests them, and commits them one at a time.

| # | Who | Commit (files from `$S`) | Needs first | Status |
|---|---|---|---|---|
| 1 | Min Han | `README.md`, `.gitignore` | - | ✅ done |
| 2 | Min Han | `intent/teras-hub.yaml`, `yang/teras-hub.yang` | 1 | ✅ done |
| 3 | Min Han | `pipeline/net.py` | 2 | ✅ done |
| 4 | Min Han | `tests/bad-intent/*.yaml`, `tests/test_bad_intent.sh` | 3 | ✅ done |
| 5 | Min Han | `docs/adr/000-template.md`, `docs/adr/001-c1-intent-schema.md` | 4 | ✅ done |
| 6 | Min Han | `Makefile`, `tools/mx`, `tools/container_setup.sh`, `tests/fake_controller.py` | 3 | ✅ done |
| 7 | Huang Jie | `topo/teras.py` | 6 | ✅ done |
| - | Min Han + Huang Jie | **first `make rebuild` together**, fix anything that breaks | 7 | ✅ done |
| 8 | Huang Jie | `tests/test_backup_path.sh` | 7 | ✅ done |
| 9 | Saad | `tools/failover_watch.py` | 7 | ✅ done |
| 10 | Saad | `tools/l2_mode.py`, `tests/measure_failover.sh` | 9 | ✅ done |
| 11 | Adith | `tools/hooks/pre-commit`, `tests/test_secret_hook.sh` | 1 | ✅ done |
| 12 | Adith | `monitor/monitor.py` | 7 | ✅ done |
| 13 | Adith | `tests/test_port_security.sh` | 7 | ✅ done |
| 14 | Min Han | `docs/adr/003-c4-pipeline.md` (with real outputs) | first rebuild | ✅ done |
| 15 | each owner | ADR-002 (Huang Jie), ADR-004 (Saad), ADR-005 + 006 (Adith) - after testing | their tests | ✅ done |


**Offline testing without Mininet (course container ②, any member):**
```bash
python3 tests/fake_controller.py &            # pretends to be Ryu with switches 1-4
TERAS_API=http://127.0.0.1:8080 python3 pipeline/net.py apply      # +47 add
TERAS_API=http://127.0.0.1:8080 python3 tools/failover_watch.py    # Saad: watcher
curl -X POST localhost:8080/fake/link -d '{"dpid":3,"port":1,"up":false}'   # cut a link -> path backup
kill %1
```
(Inside the container `127.0.0.1` is the container itself, so this does not clash with the real Ryu.)

**How to commit one file (everyone):**
```bash
# Mac terminal ③
git pull
mkdir -p <folder> && cp "$S/<folder>/<file>" <folder>/
# Course container ②: test it (see the guide for your part)
# Mac terminal ③
git add <folder>/<file>
git commit -m "C<n>: <what it does>"
git push
```

**Which terminal for what:**
| Prompt | Terminal | Use for |
|---|---|---|
| `root@...:/#` | ① Ryu | Leave it running |
| `root@...:/lab#` | ② Course container | `make ...`, `python3 ...`, tests |
| `you@Mac ... %` | ③ Mac | `git`, `cp` from the starter zip, `curl` |

> Don't run `python3`/`make setup` on the Mac - the Mac's Python may differ; the container is the same for everyone.


---

### Repo map
| Path | What | Owner |
|---|---|---|
| `intent/teras-hub.yaml` | Desired state - the ONLY place to change the network | Min Han |
| `yang/teras-hub.yang` | Schema that rejects bad intent | Min Han |
| `pipeline/net.py` | check -> plan -> apply -> verify | Min Han |
| `Makefile` | `setup`, `rebuild`, `deploy` and helpers | Min Han |
| `topo/teras.py` | Mininet topology built from the intent | Huang Jie |
| `tools/failover_watch.py`, `tools/l2_mode.py` | C3 OpenFlow failover / traditional VLAN + RSTP | Saad |
| `tools/investigate.py`, `curveball.mk`, `tests/test_curveball.sh` | Curveball: investigation tool, audit inside `make verify`, test | Min Han |
| `docs/curveball/` | Curveball evidence | all |
| `monitor/monitor.py` | C5 dashboard (port 9000) + auto-fix | Adith |
| `tools/hooks/pre-commit` | C6 secret blocking (`make hooks`) | Adith |
| `tests/` | bad-intent files, fake controller, test scripts | each owner |
| `docs/adr/` | Decision records (6+) | each owner |

### AI use
| Tool | What it did |
|---|---|
| Claude | Provided drafts and suggestions for the YANG model, pipeline, topology, failover, monitor and security scripts and the setup guide; we reviewed, ran, tested and changed them, and all results come from our own runs |
| Claude | Curveball: drafted the investigation tool, the audit check, its test and ADR-007; planned the exercise and drafted the two example edits |
| Claude | Assisted in generating presentation slides |
