# wic2005_Mini-project
## Teras Hub Network (WIC2005 Mini-Project)

### Rebuild everything from scratch
make rebuild

### Address block
- Owner (lowest student ID): SAAD AHMED PATHAN (22114077/1)
- IPv4 10.77.0.0/16
- IPv6 fd00:4077::/32

### Team and ownership
| Member | Matric Number | Area |
|---|---|---|
| Min Han (Leader) | 23005016 | C1 Intent + schema, C4 Pipeline |
| Adith | 23061484 | C2 Underlay and tenants |
| Huang Jie | 23004939 | C3 One job two ways (failover) |
| Saad | 22114077 | C5 Monitoring + auto-fix, C6 Security |

### Step 5 — Install tools & start the controller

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
> Don't use `sudo` with `brew`.

**2. Run Ryu in Docker** (Ryu breaks on Python ≥ 3.10, so we use Python 3.9)

Terminal 1 — keep it running:
```bash
docker run -it --rm --name ryu -p 8080:8080 -p 6653:6653 python:3.9 bash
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

### Step 6 — Connect Mininet to the controller

You need **3 terminals**:

| Terminal | Prompt | Used for |
|---|---|---|
| ① Ryu | `root@<id>:/#` | Controller from Step 5 — leave it running |
| ② Mininet | `root@<id>:/lab#` → `mininet>` | The network |
| ③ Your machine | `...%` or `$` | `curl` checks |

**1. Start the course container** (terminal ②, from the project folder)
```bash
docker run -it --rm --privileged -v "${PWD}:/lab" -w /lab firdaussahran/netlab-mininet:1.0
```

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
