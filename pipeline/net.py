#!/usr/bin/env python3
"""Teras Hub pipeline.

Implemented here: `check` (C1). plan / apply / verify / render / wait (C4)
come from the starter zip and are not in this file yet.
"""
import ipaddress
import json
import os
import subprocess
import sys
import tempfile

import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INTENT = os.path.join(ROOT, "intent", "teras-hub.yaml")
YANG = os.path.join(ROOT, "yang", "teras-hub.yang")
REQUIRED_TENANTS = ("startup", "research", "building")


def load_intent(path=INTENT):
    with open(path) as f:
        return yaml.safe_load(f) or {}


def yang_errors(doc):
    """Run yanglint on the intent converted to JSON (RFC 7951 format)."""
    data = {"teras-hub:network": doc.get("network", {})}
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as tmp:
        json.dump(data, tmp)
    try:
        r = subprocess.run(["yanglint", YANG, tmp.name], capture_output=True, text=True)
    finally:
        os.unlink(tmp.name)
    if r.returncode == 0:
        return []
    lines = [l.strip() for l in (r.stderr + r.stdout).splitlines() if l.strip()]
    return lines or [f"yanglint failed (exit {r.returncode})"]


def rule_errors(net):
    """Business rules for Teras Hub that are awkward to write in YANG."""
    errs = []
    tenants = {t["name"]: t for t in net.get("tenant", [])}
    switches = {s["name"]: s for s in net.get("switch", [])}

    # startup, research and building must all exist (client: cannot remove them)
    for name in REQUIRED_TENANTS:
        if name not in tenants:
            errs.append(f"tenant {name} is required by the client and cannot be removed")

    # startup and research must keep the SAME prefixes
    if "startup" in tenants and "research" in tenants:
        for key in ("ipv4-prefix", "ipv6-prefix"):
            a, b = tenants["startup"][key], tenants["research"][key]
            if ipaddress.ip_network(a, strict=False) != ipaddress.ip_network(b, strict=False):
                errs.append(f"startup and research must share {key} ({a} != {b})")

    # each host IP must be inside its own tenant's prefix
    for h in net.get("host", []):
        t = tenants.get(h["tenant"])
        if not t:
            continue
        for key, pkey in (("ipv4", "ipv4-prefix"), ("ipv6", "ipv6-prefix")):
            if ipaddress.ip_address(h[key]) not in ipaddress.ip_network(t[pkey], strict=False):
                errs.append(f"host {h['name']}: {h[key]} is outside tenant {t['name']} {t[pkey]}")

    # hosts only on leaf switches, never on an uplink port
    for h in net.get("host", []):
        s = switches.get(h["switch"])
        if not s:
            continue
        if s["role"] != "leaf":
            errs.append(f"host {h['name']}: switch {s['name']} is a core switch, hosts go on leaves")
        elif h["port"] in (s.get("uplink-primary"), s.get("uplink-backup")):
            errs.append(f"host {h['name']}: port {h['port']} on {s['name']} is an uplink port")

    # every uplink port named on a leaf must have a link
    linked = set()
    for l in net.get("link", []):
        linked.add((l["a"], l["a-port"]))
        linked.add((l["b"], l["b-port"]))
    for s in switches.values():
        if s["role"] != "leaf":
            continue
        for key in ("uplink-primary", "uplink-backup"):
            if (s["name"], s[key]) not in linked:
                errs.append(f"switch {s['name']}: {key} port {s[key]} has no link")
    return errs


def check(path=INTENT, quiet=False):
    try:
        doc = load_intent(path)
    except (OSError, yaml.YAMLError) as e:
        print(f"CHECK FAILED  {path}\n  {e}")
        return 1
    errs = yang_errors(doc) or rule_errors(doc["network"])   # rules only run on YANG-valid data
    rel = os.path.relpath(path, ROOT)
    if errs:
        print(f"CHECK FAILED  {rel}")
        for e in errs:
            print(f"  {e}")
        return 1
    if not quiet:
        print(f"CHECK OK  {rel}")
    return 0


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print("usage: net.py check [intent.yaml]")
        return 0
    cmd, rest = argv[0], argv[1:]
    if cmd == "check":
        return check(os.path.abspath(rest[0]) if rest else INTENT)
    print(f"net.py: '{cmd}' is not implemented yet (comes from the starter zip)")
    return 64


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
