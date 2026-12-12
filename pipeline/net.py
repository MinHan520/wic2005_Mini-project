#!/usr/bin/env python3
"""Teras Hub change pipeline:  check -> plan -> apply -> verify

    python3 pipeline/net.py check  [intent.yaml]   validate intent (YANG + extra rules)
    python3 pipeline/net.py render                 print the flows the intent turns into
    python3 pipeline/net.py wait                   wait until every switch is connected
    python3 pipeline/net.py plan                   show what would change (no changes made)
    python3 pipeline/net.py apply [--fix-drift]    push the changes through the controller API
    sudo python3 pipeline/net.py verify            run reachability / isolation tests in Mininet

Exit codes: 0 ok, 1 bad intent / error, 2 manual change (drift) found, 3 verify failed.
"""
import argparse
import hashlib
import ipaddress
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INTENT = os.path.join(ROOT, "intent", "teras-hub.yaml")
YANG = os.path.join(ROOT, "yang", "teras-hub.yang")
LOGS = os.path.join(ROOT, "logs")
API = os.environ.get("TERAS_API", "http://127.0.0.1:8080")   # controller REST API

MANAGED = 0x77 << 56            # top byte of every cookie the pipeline writes
TOP_BYTE = 0xFF << 56
ALL_BITS = 0xFFFFFFFFFFFFFFFF
VID_PRESENT = 0x1000            # OpenFlow 1.3: "this packet has a VLAN tag" bit
MULTICAST = "01:00:00:00:00:00/01:00:00:00:00:00"   # broadcast + IPv6 multicast (ARP, ND)


# =====================================================================
# C1  CHECK: YANG model first, then rules YANG cannot express
# =====================================================================
def load_intent(path):
    with open(path) as f:
        return yaml.safe_load(f)


def yang_errors(doc):
    """Run yanglint on the intent converted to JSON (RFC 7951 format)."""
    data = {"teras-hub:network": doc.get("network", {})}
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as tmp:
        json.dump(data, tmp)
    try:
        r = subprocess.run(["yanglint", YANG, tmp.name], capture_output=True, text=True)
    except FileNotFoundError:
        return ["yanglint not installed (apt install libyang2-tools or libyang-tools)"]
    finally:
        os.unlink(tmp.name)
    if r.returncode == 0:
        return []
    lines = [l.strip() for l in (r.stderr + r.stdout).splitlines() if l.strip()]
    return [l for l in lines if "Failed to parse input data file" not in l] or ["yanglint failed"]


def rule_errors(net):
    """Business rules for Teras Hub that are awkward to write in YANG."""
    errs = []
    tenants = {t["name"]: t for t in net["tenant"]}
    switches = {s["name"]: s for s in net["switch"]}

    for must_have in ("startup", "research", "building"):
        if must_have not in tenants:
            errs.append(f"tenant '{must_have}' is required by the client and cannot be removed")
    if "startup" in tenants and "research" in tenants:
        a, b = tenants["startup"], tenants["research"]
        if a["ipv4-prefix"] != b["ipv4-prefix"] or a["ipv6-prefix"] != b["ipv6-prefix"]:
            errs.append("startup and research must keep the SAME addresses (client requirement)")

    for h in net.get("host", []):
        t, s = tenants[h["tenant"]], switches[h["switch"]]
        if ipaddress.ip_address(h["ipv4"]) not in ipaddress.ip_network(t["ipv4-prefix"]):
            errs.append(f"host {h['name']}: {h['ipv4']} is outside tenant {t['name']} {t['ipv4-prefix']}")
        if ipaddress.ip_address(h["ipv6"]) not in ipaddress.ip_network(t["ipv6-prefix"]):
            errs.append(f"host {h['name']}: {h['ipv6']} is outside tenant {t['name']} {t['ipv6-prefix']}")
        if s["role"] != "leaf":
            errs.append(f"host {h['name']}: hosts may only attach to leaf switches, not {s['name']}")
        elif h["port"] in (s["uplink-primary"], s["uplink-backup"]):
            errs.append(f"host {h['name']}: port {h['port']} on {s['name']} is an uplink")

    for s in net["switch"]:
        if s["role"] != "leaf":
            continue
        for key in ("uplink-primary", "uplink-backup"):
            port = s[key]
            if not any((l["a"] == s["name"] and l["a-port"] == port) or
                       (l["b"] == s["name"] and l["b-port"] == port) for l in net["link"]):
                errs.append(f"switch {s['name']}: {key} port {port} has no link in the intent")
    return errs


def check(path=INTENT, quiet=False):
    try:
        doc = load_intent(path)
    except (OSError, yaml.YAMLError) as e:
        errs = [f"cannot read {path}: {e}"]
    else:
        errs = yang_errors(doc) or rule_errors(doc["network"])   # rules only run on YANG-valid data
    if errs:
        print(f"CHECK FAILED  {os.path.relpath(path, ROOT)}")
        for e in errs:
            print(f"  - {e}")
        return None
    if not quiet:
        print(f"CHECK OK  {os.path.relpath(path, ROOT)}")
    return doc["network"]


# =====================================================================
# RENDER: intent -> OpenFlow 1.3 flows (in the controller REST format)
# =====================================================================
def cookie_of(flow):
    """Same flow -> same cookie, every run. That is what makes apply idempotent."""
    body = json.dumps({k: flow[k] for k in ("dpid", "table_id", "priority", "match", "actions")},
                      sort_keys=True)
    return MANAGED | int(hashlib.sha256(body.encode()).hexdigest()[:14], 16)


def render(net, path="primary"):
    """path = "primary" or "backup": which uplink every leaf uses (C3 failover)."""
    flows = []

    def add(dpid, table, prio, match, actions):
        f = {"dpid": dpid, "table_id": table, "priority": prio, "match": match, "actions": actions}
        f["cookie"] = cookie_of(f)
        flows.append(f)

    tenants = {t["name"]: t for t in net["tenant"]}
    hosts = net.get("host", [])
    port_security = net.get("security", {}).get("port-security", True)     # C6
    for s in net["switch"]:
        d = s["dpid"]
        if s["role"] == "core":
            # A core switch is a plain wire between its leaf-facing ports.
            ports = sorted([l["a-port"] for l in net["link"] if l["a"] == s["name"]] +
                           [l["b-port"] for l in net["link"] if l["b"] == s["name"]])
            for p in ports:
                add(d, 0, 100, {"in_port": p},
                    [{"type": "OUTPUT", "port": q} for q in ports if q != p])
            add(d, 0, 0, {}, [])                                   # anything else: drop
            continue

        up = s["uplink-backup"] if path == "backup" else s["uplink-primary"]
        local = [h for h in hosts if h["switch"] == s["name"]]

        # Table 0 - classify: which tenant does this packet belong to?
        for h in local:
            vid = tenants[h["tenant"]]["tag"] | VID_PRESENT
            tag_it = [{"type": "PUSH_VLAN", "ethertype": 0x8100},
                      {"type": "SET_FIELD", "field": "vlan_vid", "value": vid},
                      {"type": "GOTO_TABLE", "table_id": 1}]
            if port_security:
                # C6: only the host's own MAC is accepted on its port, and its ARP
                # messages must carry its own IPv4 address (stops ARP spoofing).
                add(d, 0, 110, {"in_port": h["port"], "dl_src": h["mac"], "dl_type": 0x0806,
                                "arp_spa": h["ipv4"]}, tag_it)
                add(d, 0, 105, {"in_port": h["port"], "dl_type": 0x0806}, [])
                add(d, 0, 100, {"in_port": h["port"], "dl_src": h["mac"]}, tag_it)
            else:
                add(d, 0, 100, {"in_port": h["port"]}, tag_it)
        for u in (s["uplink-primary"], s["uplink-backup"]):
            add(d, 0, 100, {"in_port": u}, [{"type": "GOTO_TABLE", "table_id": 1}])
        add(d, 0, 0, {}, [])

        # Table 1 - forward ONLY inside the packet's own tenant
        for tname in sorted({h["tenant"] for h in local}):
            tag = tenants[tname]["tag"]
            members = [h for h in hosts if h["tenant"] == tname]
            for h in members:
                if h["switch"] == s["name"]:
                    acts = [{"type": "POP_VLAN"}, {"type": "OUTPUT", "port": h["port"]}]
                else:
                    acts = [{"type": "OUTPUT", "port": up}]
                add(d, 1, 200, {"dl_vlan": tag, "dl_dst": h["mac"]}, acts)
            acts = [{"type": "OUTPUT", "port": up}] if any(h["switch"] != s["name"] for h in members) else []
            acts += [{"type": "POP_VLAN"}] + [{"type": "OUTPUT", "port": h["port"]}
                                              for h in members if h["switch"] == s["name"]]
            add(d, 1, 100, {"dl_vlan": tag, "dl_dst": MULTICAST}, acts)
        add(d, 1, 0, {}, [])
    return flows


# =====================================================================
# C4  CONTROLLER API (Ryu / OS-Ken ofctl_rest)
# =====================================================================
def api(method, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(API + path, data=data, method=method,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            text = r.read().decode()
    except (urllib.error.URLError, OSError) as e:
        sys.exit(f"ERROR: controller API {API} not reachable ({e}). Is the controller running?")
    return json.loads(text) if text.strip() else None


def live_flows(dpid):
    return api("GET", f"/stats/flow/{dpid}").get(str(dpid), [])


def outputs_of(actions):
    """Output ports + goto tables, readable from both our dicts and the API's strings."""
    sig = []
    for a in actions:
        if isinstance(a, dict):
            if a["type"] == "OUTPUT":
                sig.append(f"OUTPUT:{a['port']}")
            elif a["type"] == "GOTO_TABLE":
                sig.append(f"GOTO_TABLE:{a['table_id']}")
        elif isinstance(a, str) and a.split(":")[0] in ("OUTPUT", "GOTO_TABLE"):
            sig.append(a.replace(" ", ""))
    return sorted(sig)


def port_up(dpid, port):
    for p in api("GET", f"/stats/portdesc/{dpid}").get(str(dpid), []):
        if p.get("port_no") == port:
            return not (p.get("state", 0) & 1 or p.get("config", 0) & 1)   # LINK_DOWN / PORT_DOWN
    return False


def live_path(net):
    """C3: use the backup uplinks on EVERY leaf if any primary uplink is down.
    All leaves switch together, otherwise return traffic would use the broken core."""
    leaves = [s for s in net["switch"] if s["role"] == "leaf"]
    primary_ok = all(port_up(s["dpid"], s["uplink-primary"]) for s in leaves)
    backup_ok = all(port_up(s["dpid"], s["uplink-backup"]) for s in leaves)
    return "backup" if (not primary_ok and backup_ok) else "primary"


def make_plan(net, path=None):
    want = sorted({s["dpid"] for s in net["switch"]})
    connected = set(api("GET", "/stats/switches") or [])
    plan = {"add": [], "remove": [], "replace": [], "drift": [],
            "missing_switches": [d for d in want if d not in connected]}
    plan["path"] = path or (live_path(net) if not plan["missing_switches"] else "primary")
    desired = {f["cookie"]: f for f in render(net, plan["path"])}
    seen = set()
    for dpid in want:
        if dpid not in connected:
            continue
        for lf in live_flows(dpid):
            c = lf.get("cookie", 0)
            entry = {"dpid": dpid, "cookie": c, "table_id": lf.get("table_id"),
                     "priority": lf.get("priority"), "match": lf.get("match"),
                     "actions": lf.get("actions")}
            f = desired.get(c)
            if f and f["dpid"] == dpid:
                seen.add(c)
                same = (f["table_id"], f["priority"], outputs_of(f["actions"])) == \
                       (lf.get("table_id"), lf.get("priority"), outputs_of(lf.get("actions", [])))
                if not same:
                    plan["replace"].append(f)          # someone edited our flow by hand
            elif c & TOP_BYTE == MANAGED:
                plan["remove"].append(entry)           # ours, but no longer in the intent
            else:
                plan["drift"].append(entry)            # not written by the pipeline
    plan["add"] = [f for c, f in desired.items() if c not in seen and f["dpid"] in connected]
    return plan


def show_plan(plan):
    n = sum(len(plan[k]) for k in ("add", "remove", "replace"))
    print(f"PLAN  path={plan['path']}  +{len(plan['add'])} add   -{len(plan['remove'])} remove   "
          f"~{len(plan['replace'])} replace   !{len(plan['drift'])} manual   ({n} changes)")
    for f in plan["add"]:
        print(f"  + s{f['dpid']} t{f['table_id']} p{f['priority']} {json.dumps(f['match'])} -> {outputs_of(f['actions']) or ['DROP']}")
    for f in plan["remove"]:
        print(f"  - s{f['dpid']} t{f['table_id']} p{f['priority']} cookie={f['cookie']:#x}")
    for f in plan["replace"]:
        print(f"  ~ s{f['dpid']} t{f['table_id']} p{f['priority']} {json.dumps(f['match'])} (changed by hand, will restore)")
    for f in plan["drift"]:
        print(f"  ! MANUAL CHANGE on s{f['dpid']}: t{f['table_id']} p{f['priority']} "
              f"match={json.dumps(f['match'])} actions={f['actions']} cookie={f['cookie']:#x}")
    for d in plan["missing_switches"]:
        print(f"  ? switch dpid {d} is not connected to the controller")
    os.makedirs(LOGS, exist_ok=True)
    with open(os.path.join(LOGS, "last-plan.json"), "w") as fh:
        json.dump(plan, fh, indent=1)
    return n


def delete_cookie(dpid, cookie):
    api("POST", "/stats/flowentry/delete",
        {"dpid": dpid, "cookie": cookie, "cookie_mask": ALL_BITS, "table_id": 255})


def apply(net, fix_drift, quiet=False, path=None, ignore_drift=False):
    """ignore_drift=True (used by the C3 watcher and C5 auto-fix): leave manual
    flows untouched and apply everything else."""
    plan = make_plan(net, path)
    if not quiet:
        show_plan(plan)
    if plan["missing_switches"]:
        print("APPLY STOPPED: not all switches are connected")
        return 1
    if plan["drift"] and not (fix_drift or ignore_drift):
        print("APPLY STOPPED: manual changes found. Review them, then run with --fix-drift")
        return 2
    if ignore_drift and not fix_drift:
        plan["drift"] = []
    # Add first: a new flow with the same match + priority REPLACES the old one in the
    # switch, so traffic is never left without a rule (matters for C3 failover time).
    for f in plan["replace"] + plan["add"]:
        api("POST", "/stats/flowentry/add", f)
    for f in plan["drift"] + plan["remove"]:
        delete_cookie(f["dpid"], f["cookie"])
    after = make_plan(net, plan["path"])         # prove it: a second plan must be empty
    left = sum(len(after[k]) for k in ("add", "remove", "replace") + (() if ignore_drift else ("drift",)))
    if not quiet or left:
        print(f"APPLY DONE  path={plan['path']}  remaining changes after apply: {left}")
    return 0 if left == 0 else 1


# =====================================================================
# VERIFY: tests generated from the intent, run inside Mininet hosts
# =====================================================================
def in_host(host, cmd):
    pid = subprocess.run(["pgrep", "-f", f"mininet:{host}$"], capture_output=True, text=True).stdout.split()
    if not pid:
        sys.exit(f"ERROR: Mininet host {host} not found. Is the topology running (make up)? Run verify with sudo.")
    return subprocess.run(["mnexec", "-a", pid[0]] + cmd, capture_output=True, text=True)


def fetch_id(src, ip):
    url = f"http://[{ip}]/id" if ":" in ip else f"http://{ip}/id"
    r = in_host(src, ["curl", "-s", "-m", "1", url])
    return r.stdout.strip() if r.returncode == 0 else None


def verify(net):
    hosts = net["host"]
    results, fails = [], 0
    # Warm-up: let ARP / IPv6 neighbour discovery finish first. Without it the very
    # first IPv6 test can take longer than curl's 1 s limit (seen on 2026-12-12).
    for src in hosts:
        for dst in hosts:
            if dst is not src and dst["tenant"] == src["tenant"]:
                in_host(src["name"], ["ping", "-c", "1", "-W", "1", dst["ipv6"]])
    for src in hosts:
        same = [h for h in hosts if h["tenant"] == src["tenant"]]
        own_ips = {h["ipv4"] for h in same} | {h["ipv6"] for h in same}
        tried = set()
        for dst in hosts:
            if dst is src:
                continue
            for fam in ("ipv4", "ipv6"):
                ip = dst[fam]
                if dst["tenant"] == src["tenant"]:
                    expect, kind = dst["name"], "reach"
                elif ip in own_ips or (src["name"], ip) in tried:
                    continue                    # shared address: covered by the same-tenant test
                else:
                    expect, kind = None, "blocked"
                tried.add((src["name"], ip))
                got = fetch_id(src["name"], ip)
                ok = got == expect
                fails += not ok
                line = (f"{'PASS' if ok else 'FAIL'}  {kind:7}  {src['name']:5} -> {ip:18} "
                        f"expect={expect or 'no answer'}  got={got or 'no answer'}")
                print(line)
                results.append(line)
    os.makedirs(LOGS, exist_ok=True)
    with open(os.path.join(LOGS, "last-verify.txt"), "w") as fh:
        fh.write("\n".join(results) + "\n")
    print(f"VERIFY {'OK' if not fails else 'FAILED'}  {len(results) - fails}/{len(results)} tests passed")
    return 0 if not fails else 3


def wait(net, timeout=40):
    want = {s["dpid"] for s in net["switch"]}
    for _ in range(timeout):
        try:
            with urllib.request.urlopen(API + "/stats/switches", timeout=2) as r:
                if want <= set(json.loads(r.read() or b"[]")):
                    print(f"WAIT OK  all {len(want)} switches connected")
                    return 0
        except (urllib.error.URLError, OSError, ValueError):
            pass
        time.sleep(1)
    print("WAIT FAILED  switches did not connect in time")
    return 1


def main():
    p = argparse.ArgumentParser(description="Teras Hub pipeline")
    p.add_argument("step", choices=["check", "render", "wait", "plan", "apply", "verify"])
    p.add_argument("intent", nargs="?", default=INTENT)
    p.add_argument("--fix-drift", action="store_true", help="remove manual flows during apply")
    p.add_argument("--path", choices=["primary", "backup"], default="primary", help="for render only")
    a = p.parse_args()

    net = check(a.intent, quiet=a.step != "check")   # every step starts with check
    if net is None:
        return 1
    if a.step == "check":
        return 0
    if a.step == "render":
        for f in render(net, a.path):
            print(json.dumps(f))
        return 0
    if a.step == "wait":
        return wait(net)
    if a.step == "plan":
        plan = make_plan(net)
        show_plan(plan)
        return 2 if plan["drift"] else (1 if plan["missing_switches"] else 0)
    if a.step == "apply":
        return apply(net, a.fix_drift)
    return verify(net)


if __name__ == "__main__":
    sys.exit(main())
