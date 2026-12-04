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

Option A — Linux / course container (Ubuntu)
bash
sudo apt update
sudo apt install -y libyang2-tools curl     # older images: libyang-tools
pip install pyyaml pyang                    # add --break-system-packages if pip refuses
yanglint --version                          # expect: yanglint 2.x

Start the controller (same one as Week 4 lab):

bash
ryu-manager ryu.app.ofctl_rest              # or: osken-manager os_ken.app.ofctl_rest
Option B — macOS (no apt)

1. Install tools with Homebrew (install Homebrew first from https://brew.sh if brew is not found)

bash
brew install libyang                        # gives yanglint (curl is already on macOS)
python3 -m venv .venv && source .venv/bin/activate
pip install pyyaml pyang
yanglint --version                          # newer version (e.g. 6.x) is OK

Don't use sudo with brew.

2. Run Ryu in Docker (Ryu breaks on Python ≥ 3.10, so we use Python 3.9)

Terminal 1 — keep it running:

bash
docker run -it --rm --name ryu -p 8080:8080 -p 6653:6653 python:3.9 bash

Inside the container:

bash
pip install "setuptools==67.6.1" wheel
pip install --no-build-isolation ryu
pip install eventlet==0.30.2                # newer eventlet crashes Ryu
ryu-manager ryu.app.ofctl_rest

Ready when you see: wsgi starting up on http://0.0.0.0:8080