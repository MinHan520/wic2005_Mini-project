#!/usr/bin/env python3
"""Curveball investigation: find EVERY switch rule that differs from what the
intent renders, show when it appeared and whether it was used, and prove
whether any host can now reach another tenant or the building - through the
REAL switch rules, not by trusting cookies or IP tests.

    python3 tools/investigate.py docs/curveball/02-investigation
    python3 tools/investigate.py OUTDIR --no-verify      # skip the Mininet curl tests

Writes OUTDIR/report.md (for the report) and OUTDIR/findings.json.
Exit code: 0 = matches intent, 2 = unrecorded rules found, 3 = access leak found.

It knows nothing about any particular edit: it compares the live rules with the
intent rule by rule (table, priority, full match, actions, cookie) and simulates
frames from every host through the live rules of every switch.
"""
import copy
import io
import json
import os
import sys
import time
from contextlib import redirect_stdout

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pipeline"))
import net as pipeline  # noqa: E402

BROADCAST = "ff:ff:ff:ff:ff:ff"


# ------------------------------------------------------------------ normalise
def act_str(a):
    """Our rendered action dicts -> the text the controller prints."""
    t = a["type"]
    if t == "OUTPUT":
        return f"OUTPUT:{a['port']}"
    if t == "GOTO_TABLE":
        return f"GOTO_TABLE:{a['table_id']}"
    if t == "PUSH_VLAN":
        return f"PUSH_VLAN:{a['ethertype']}"
    if t == "SET_FIELD":
        return f"SET_FIELD:{{{a['field']}:{a['value']}}}"
    return t


def canon_actions(actions):
    out = [act_str(a) if isinstance(a, dict) else str(a) for a in (actions or [])]
    return sorted(s.replace(" ", "") for s in out)


def canon_val(key, v):
    s = str(v).strip().lower()
    if key in ("dl_vlan", "vlan_vid") and "/" not in s:
        n = int(s, 0)
        return str(n & 0xFFF if n > 0xFFF else n)
    if key in ("in_port", "dl_type", "eth_type", "table_id"):
        try:
            return str(int(s, 0))
        except ValueError:
            return s
    return s


ALIAS = {"eth_src": "dl_src", "eth_dst": "dl_dst", "eth_type": "dl_type", "vlan_vid": "dl_vlan"}


def canon_match(m):
    return tuple(sorted((ALIAS.get(k, k), canon_val(ALIAS.get(k, k), v)) for k, v in (m or {}).items()))


def key_of(table, prio, match):
    return (int(table or 0), int(prio or 0), canon_match(match))


# ------------------------------------------------------------------ compare
def compare(net, path):
    desired = pipeline.render(net, path)
    want = {}
    for f in desired:
        want[(f["dpid"],) + key_of(f["table_id"], f["priority"], f["match"])] = f
    seen, findings, live_all = set(), [], {}
    for s in net["switch"]:
        d = s["dpid"]
        live = pipeline.live_flows(d)
        live_all[d] = live
        for lf in live:
            k = (d,) + key_of(lf.get("table_id"), lf.get("priority"), lf.get("match"))
            f = want.get(k)
            info = {"switch": s["name"], "dpid": d, "table": lf.get("table_id"), "priority": lf.get("priority"),
                    "match": lf.get("match"), "actions": lf.get("actions"), "cookie": hex(lf.get("cookie", 0)),
                    "cookie_looks_like_pipeline": (lf.get("cookie", 0) >> 56) == 0x77,
                    "installed_seconds_ago": lf.get("duration_sec"), "packets": lf.get("packet_count"),
                    "bytes": lf.get("byte_count")}
            if f is None:
                findings.append(dict(info, kind="UNRECORDED RULE",
                                     meaning="rule exists on the switch but the intent never produces it"))
                continue
            seen.add(k)
            same_actions = canon_actions(lf.get("actions")) == canon_actions(f["actions"])
            same_cookie = lf.get("cookie", 0) == f["cookie"]
            if not same_actions:
                findings.append(dict(info, kind="BEHAVIOUR CHANGED", expected_actions=canon_actions(f["actions"]),
                                     expected_cookie=hex(f["cookie"]),
                                     meaning="same match as an intent rule but different actions"))
            elif not same_cookie:
                findings.append(dict(info, kind="LABEL CHANGED", expected_cookie=hex(f["cookie"]),
                                     meaning="same match and actions as the intent; only the cookie/label differs"))
    for k, f in want.items():
        if k not in seen:
            findings.append({"switch": next(s["name"] for s in net["switch"] if s["dpid"] == f["dpid"]),
                             "dpid": f["dpid"], "table": f["table_id"], "priority": f["priority"],
                             "match": f["match"], "actions": canon_actions(f["actions"]),
                             "cookie": hex(f["cookie"]), "kind": "MISSING",
                             "meaning": "the intent produces this rule but the switch does not have it"})
    return findings, live_all


# ------------------------------------------------------------------ simulate
def field_ok(key, want, pkt):
    """Does packet field match a rule field? Returns True / False / None (cannot tell)."""
    if key == "in_port":
        return int(want) == pkt["in_port"]
    if key in ("dl_src", "dl_dst"):
        if "/" in want:
            val, mask = want.split("/")
            v = int(val.replace(":", ""), 16)
            m = int(mask.replace(":", ""), 16)
            return (int(pkt[key].replace(":", ""), 16) & m) == (v & m)
        return want == pkt[key]
    if key == "dl_vlan":
        tci = (pkt["vlan"] | 0x1000) if pkt["vlan"] is not None else 0
        if "/" in want:
            val, mask = (int(x, 0) for x in want.split("/"))
            return (tci & mask) == (val & mask)
        return pkt["vlan"] is not None and pkt["vlan"] == int(want)
    if key == "dl_type":
        return int(want) == pkt["dl_type"]
    if key == "arp_spa":
        return pkt.get("arp_spa") == want if pkt["dl_type"] == 0x0806 else False
    return None                     # field we do not model (nw_dst, tp_dst, ...)


def rule_matches(rule_match, pkt):
    uncertain = False
    for k, v in canon_match(rule_match):
        ok = field_ok(k, v, pkt)
        if ok is False:
            return False, False
        if ok is None:
            uncertain = True
    return True, uncertain


def run_switch(net, live_all, dpid, pkt, hops, trail, results, uncertain_flag):
    """Push pkt through one switch's live tables; follow links to other switches."""
    if hops > 8:
        return
    sw = next(s for s in net["switch"] if s["dpid"] == dpid)
    flows = live_all[dpid]
    table = 0
    while True:
        cands = [f for f in flows if int(f.get("table_id", 0)) == table]
        cands.sort(key=lambda f: -int(f.get("priority", 0)))
        hit = None
        for f in cands:
            ok, unc = rule_matches(f.get("match"), pkt)
            if ok:
                hit = f
                if unc:
                    uncertain_flag[0] = True
                break
        if hit is None:
            return                                   # table miss = drop
        step = f"{sw['name']} t{table} p{hit.get('priority')} cookie {hex(hit.get('cookie', 0))}"
        trail = trail + [step]
        goto = None
        for a in hit.get("actions") or []:
            a = str(a).replace(" ", "")
            if a.startswith("GOTO_TABLE:"):
                goto = int(a.split(":")[1])
            elif a.startswith("PUSH_VLAN"):
                pkt = dict(pkt, vlan=0)
            elif a.startswith("POP_VLAN"):
                pkt = dict(pkt, vlan=None)
            elif a.startswith("SET_FIELD:"):
                body = a[len("SET_FIELD:"):].strip("{}")
                fld, val = body.split(":", 1)
                fld = ALIAS.get(fld, fld)
                if fld == "dl_vlan":
                    pkt = dict(pkt, vlan=int(val) & 0xFFF)
                elif fld in ("dl_src", "dl_dst"):
                    pkt = dict(pkt, **{fld: val})
            elif a.startswith("OUTPUT:"):
                port = a.split(":")[1]
                ports = all_ports(net, sw) if port in ("FLOOD", "ALL", "NORMAL") else \
                    ([pkt["in_port"]] if port == "IN_PORT" else ([int(port)] if port.isdigit() else []))
                if port in ("FLOOD", "ALL", "NORMAL"):
                    uncertain_flag[0] = True
                for p in ports:
                    if p == pkt["in_port"] and port != "IN_PORT":
                        continue                     # OpenFlow never sends back out the ingress port
                    emit(net, live_all, sw, p, copy.deepcopy(pkt), hops, trail, results, uncertain_flag)
        if goto is None:
            return
        table = goto


def all_ports(net, sw):
    ports = [h["port"] for h in net["host"] if h["switch"] == sw["name"]]
    ports += [l["a-port"] for l in net["link"] if l["a"] == sw["name"]]
    ports += [l["b-port"] for l in net["link"] if l["b"] == sw["name"]]
    return ports


def emit(net, live_all, sw, port, pkt, hops, trail, results, uncertain_flag):
    for h in net["host"]:
        if h["switch"] == sw["name"] and h["port"] == port:
            results.append((h["name"], trail + [f"-> {h['name']}"]))
            return
    for l in net["link"]:
        if l["a"] == sw["name"] and l["a-port"] == port:
            nxt, nport = l["b"], l["b-port"]
            break
        if l["b"] == sw["name"] and l["b-port"] == port:
            nxt, nport = l["a"], l["a-port"]
            break
    else:
        results.append((f"unknown port {sw['name']}:{port}", trail))
        return
    ndpid = next(s["dpid"] for s in net["switch"] if s["name"] == nxt)
    run_switch(net, live_all, ndpid, dict(pkt, in_port=nport), hops + 1, trail, results, uncertain_flag)


def reachability(net, live_all):
    """For every host, send a unicast IPv4 frame to every other host and one ARP
    broadcast; report which hosts the live rules deliver it to."""
    tenant = {h["name"]: h["tenant"] for h in net["host"]}
    leaks, rows = [], []
    for src in net["host"]:
        sdpid = next(s["dpid"] for s in net["switch"] if s["name"] == src["switch"])
        base = {"in_port": src["port"], "dl_src": src["mac"], "vlan": None}
        probes = [("ARP broadcast", dict(base, dl_dst=BROADCAST, dl_type=0x0806, arp_spa=src["ipv4"]))]
        probes += [(f"IPv4 to {d['name']}", dict(base, dl_dst=d["mac"], dl_type=0x0800))
                   for d in net["host"] if d is not src]
        for label, pkt in probes:
            results, unc = [], [False]
            run_switch(net, live_all, sdpid, pkt, 0, [], results, unc)
            for dst, trail in results:
                cross = dst in tenant and tenant[dst] != src["tenant"]
                row = {"from": src["name"], "probe": label, "reached": dst, "cross_tenant": cross,
                       "uncertain": unc[0], "path": trail}
                rows.append(row)
                if cross:
                    leaks.append(row)
    return leaks, rows


# ------------------------------------------------------------------ report
def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    out = args[0] if args else "docs/curveball/investigation"
    os.makedirs(out, exist_ok=True)
    net = pipeline.check(quiet=True)
    if net is None:
        return 1
    buf = io.StringIO()
    with redirect_stdout(buf):
        plan = pipeline.make_plan(net)
        pipeline.show_plan(plan)
    path = plan["path"]
    findings, live_all = compare(net, path)
    leaks, rows = reachability(net, live_all)
    verify_txt = "(skipped)"
    if "--no-verify" not in sys.argv:
        vbuf = io.StringIO()
        with redirect_stdout(vbuf):
            pipeline.verify(net)
        verify_txt = vbuf.getvalue()

    lines = [f"# Investigation {time.strftime('%Y-%m-%d %H:%M:%S')}", "",
             f"Active path: {path}. Rules compared on all {len(net['switch'])} switches against the intent "
             f"(table, priority, full match, actions, cookie).", "",
             "## 1. What `make plan` reports (the pipeline's own view)", "", "```text", buf.getvalue().rstrip(), "```", "",
             f"## 2. Rule-by-rule comparison with the intent: {len(findings)} difference(s)", ""]
    if findings:
        lines += ["| # | Switch | Kind | Table/prio | Match | Actions on switch | Cookie | Looks like pipeline cookie? | Installed (s ago) | Packets |",
                  "|---|---|---|---|---|---|---|---|---|---|"]
        for i, f in enumerate(findings, 1):
            lines.append(f"| {i} | {f['switch']} | {f['kind']} | t{f['table']} p{f['priority']} | "
                         f"`{json.dumps(f['match'])}` | `{f.get('actions')}` | {f['cookie']} | "
                         f"{'yes' if f.get('cookie_looks_like_pipeline') else 'no'} | "
                         f"{f.get('installed_seconds_ago', '-')} | {f.get('packets', '-')} |")
        lines += [""] + [f"- **#{i} {f['kind']}**: {f['meaning']}"
                         + (f"; intent expects actions `{f['expected_actions']}`" if "expected_actions" in f else "")
                         + (f"; intent cookie {f['expected_cookie']}" if "expected_cookie" in f else "")
                         for i, f in enumerate(findings, 1)]
    else:
        lines.append("Every rule on every switch is exactly what the intent produces.")
    lines += ["", f"## 3. Who can reach whom through the live rules: {len(leaks)} cross-tenant path(s)", ""]
    if leaks:
        lines += ["| From | Probe | Reached | Path (rules used) |", "|---|---|---|---|"]
        for r in leaks:
            lines.append(f"| {r['from']} | {r['probe']} | **{r['reached']}** | {' / '.join(r['path'])}"
                         f"{' (uncertain: rule uses fields not modelled)' if r['uncertain'] else ''} |")
    else:
        lines.append("No frame from any host reaches a host of another tenant. Building systems stay isolated.")
    lines += ["", "## 4. Was anything used?", "",
              "Packet counters on rules that differ from the intent (packets > 0 means traffic actually matched them):", ""]
    used = [f for f in findings if f.get("packets")]
    lines += [f"- {f['switch']} t{f['table']} p{f['priority']} cookie {f['cookie']}: {f['packets']} packets, "
              f"{f['bytes']} bytes, installed {f.get('installed_seconds_ago')} s ago" for f in used] or \
             ["- No differing rule has matched any traffic yet."]
    lines += ["", "## 5. make verify (IP tests from inside the hosts)", "", "```text", verify_txt.rstrip(), "```", ""]
    with open(os.path.join(out, "report.md"), "w") as fh:
        fh.write("\n".join(lines) + "\n")
    with open(os.path.join(out, "findings.json"), "w") as fh:
        json.dump({"path": path, "plan": {k: len(v) if isinstance(v, list) else v for k, v in plan.items()},
                   "findings": findings, "leaks": leaks, "reachability": rows}, fh, indent=1, default=str)
    print("\n".join(lines))
    print(f"Saved: {out}/report.md and {out}/findings.json")
    return 3 if leaks else (2 if findings else 0)


if __name__ == "__main__":
    sys.exit(main())
