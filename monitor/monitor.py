#!/usr/bin/env python3
"""C5 Monitoring + auto-fix for Teras Hub

    sudo python3 monitor/monitor.py        # dashboard on http://localhost:9000

Measurements (every 2 s):
  1. Traffic per tenant (kbit/s)  - from the byte counters of each host's port flow
  2. Round-trip time per tenant   - one ping between two hosts of the same tenant
  3. Health: which path is active, uplinks up/down, pipeline flows missing / manual changes

Auto-fix: if pipeline flows are MISSING or CHANGED, re-apply the intent. Limits:
  - the problem must be seen in 2 polls in a row (no racing with a running deploy)
  - at most 3 fixes per 10 minutes and 30 s between fixes
  - manual flows are never deleted - only reported (a person decides)
  - after a fix, the plan must be clean and no tenant may have lost its ping;
    otherwise auto-fix PAUSES and raises an alert
"""
import collections
import csv
import html
import json
import os
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "pipeline"))
import net as pipeline  # noqa: E402

POLL = 2.0
HOST = os.environ.get("MON_HOST", "0.0.0.0")
PORT = int(os.environ.get("MON_PORT", "9000"))
MAX_FIXES, WINDOW, COOLDOWN = 3, 600, 30

history = collections.defaultdict(lambda: collections.deque(maxlen=90))   # metric -> values
events = collections.deque(maxlen=40)
state = {"path": "?", "links": {}, "plan": {}, "autofix": "armed", "updated": "-"}
lock = threading.Lock()


def log(msg, level="INFO"):
    line = f"{time.strftime('%H:%M:%S')}  {level:5}  {msg}"
    print(line, flush=True)
    events.appendleft((level, line))


# ---------------------------------------------------------------- measurements
def port_owner(net):
    """(dpid, port) -> tenant, for every host port."""
    sw = {s["name"]: s["dpid"] for s in net["switch"]}
    return {(sw[h["switch"]], h["port"]): h["tenant"] for h in net["host"]}


def tenant_bytes(net):
    owner, total = port_owner(net), collections.Counter()
    for s in net["switch"]:
        if s["role"] != "leaf":
            continue
        for f in pipeline.live_flows(s["dpid"]):
            port = (f.get("match") or {}).get("in_port")
            if f.get("table_id") == 0 and (s["dpid"], port) in owner and f.get("actions"):
                total[owner[(s["dpid"], port)]] += f.get("byte_count", 0)
    return total


def probe_pairs(net):
    """Per tenant: two of its hosts, on different leaves when possible."""
    pairs = {}
    for t in net["tenant"]:
        hs = [h for h in net["host"] if h["tenant"] == t["name"]]
        if len(hs) < 2:
            continue
        far = [h for h in hs[1:] if h["switch"] != hs[0]["switch"]]
        pairs[t["name"]] = (hs[0]["name"], (far or hs[1:])[0]["ipv4"])
    return pairs


def rtt_ms(src, ip):
    pid = subprocess.run(["pgrep", "-f", f"mininet:{src}$"], capture_output=True, text=True).stdout.split()
    if not pid:
        return None
    r = subprocess.run(["mnexec", "-a", pid[0], "ping", "-c", "1", "-W", "1", ip],
                       capture_output=True, text=True)
    for part in r.stdout.split():
        if part.startswith("time="):
            return float(part[5:])
    return None


def link_states(net):
    out = {}
    for s in net["switch"]:
        if s["role"] == "leaf":
            for key in ("uplink-primary", "uplink-backup"):
                out[f"{s['name']} {key.split('-')[1]}"] = pipeline.port_up(s["dpid"], s[key])
    return out


# ---------------------------------------------------------------- auto-fix
fix_times, seen_bad = collections.deque(), [0]


def maybe_fix(net, plan, rtts):
    broken = len(plan["add"]) + len(plan["replace"]) + len(plan["remove"])
    if plan["drift"]:
        log(f"{len(plan['drift'])} manual flow(s) found - NOT auto-removed, review with: make plan", "ALERT")
    if broken == 0 or plan["missing_switches"]:
        seen_bad[0] = 0
        return
    seen_bad[0] += 1
    if state["autofix"] == "paused" or seen_bad[0] < 2:
        return
    now = time.time()
    while fix_times and now - fix_times[0] > WINDOW:
        fix_times.popleft()
    if len(fix_times) >= MAX_FIXES:
        state["autofix"] = "paused"
        log(f"auto-fix limit reached ({MAX_FIXES} in {WINDOW // 60} min) - paused, needs a person", "ALERT")
        return
    if fix_times and now - fix_times[-1] < COOLDOWN:
        return
    fix_times.append(now)
    log(f"auto-fix: {broken} pipeline flow(s) missing/changed -> re-applying intent", "FIX")
    rc = pipeline.apply(net, fix_drift=False, quiet=True, ignore_drift=True)
    after = pipeline.make_plan(net)
    left = len(after["add"]) + len(after["replace"]) + len(after["remove"])
    worse = [t for t, before in rtts.items()
             if before is not None and rtt_ms(*probe_pairs(net)[t]) is None]
    if rc != 0 or left or worse:
        state["autofix"] = "paused"
        log(f"auto-fix did not help (rc={rc}, left={left}, lost ping={worse}) - paused", "ALERT")
    else:
        log("auto-fix done: plan clean, probes OK", "FIX")
    seen_bad[0] = 0


# ---------------------------------------------------------------- main loop
def loop(net):
    os.makedirs(os.path.join(ROOT, "logs"), exist_ok=True)
    csv_path = os.path.join(ROOT, "logs", "monitor.csv")
    tenants = [t["name"] for t in net["tenant"]]
    with open(csv_path, "a", newline="") as fh:
        w = csv.writer(fh)
        if fh.tell() == 0:
            w.writerow(["time"] + [f"{t}_kbps" for t in tenants] + [f"{t}_rtt_ms" for t in tenants] +
                       ["path", "missing_or_changed", "manual", "autofix"])
        prev, prev_t = None, None
        while True:
            try:
                now = time.time()
                b = tenant_bytes(net)
                kbps = {t: 0.0 for t in tenants}
                if prev is not None:
                    kbps = {t: max(0, b[t] - prev[t]) * 8 / 1000 / (now - prev_t) for t in tenants}
                prev, prev_t = b, now
                rtts = {t: rtt_ms(*pair) for t, pair in probe_pairs(net).items()}
                plan = pipeline.make_plan(net)
                with lock:
                    for t in tenants:
                        history[f"{t} traffic (kbit/s)"].append(kbps[t])
                        if t in rtts:
                            history[f"{t} ping (ms)"].append(rtts[t])
                    state.update(path=plan["path"], links=link_states(net), updated=time.strftime("%H:%M:%S"),
                                 plan={k: len(plan[k]) for k in ("add", "replace", "remove", "drift")})
                for t, v in rtts.items():
                    if v is None:
                        log(f"tenant {t}: ping between its hosts FAILED", "WARN")
                maybe_fix(net, plan, rtts)
                w.writerow([time.strftime("%Y-%m-%d %H:%M:%S")] + [f"{kbps[t]:.1f}" for t in tenants] +
                           [rtts.get(t, "") if rtts.get(t) is not None else "loss" for t in tenants] +
                           [plan["path"], len(plan["add"]) + len(plan["replace"]) + len(plan["remove"]),
                            len(plan["drift"]), state["autofix"]])
                fh.flush()
            except SystemExit as e:
                log(str(e), "ALERT")
            time.sleep(POLL)


# ---------------------------------------------------------------- dashboard
def spark(values, w=260, h=48):
    pts = [v for v in values]
    if not pts:
        return ""
    real = [v for v in pts if v is not None]
    hi = max(real) if real else 1
    hi = hi or 1
    step = w / max(len(pts) - 1, 1)
    xy = [(i * step, h - 4 - (v / hi) * (h - 8)) for i, v in enumerate(pts) if v is not None]
    gaps = "".join(f'<rect x="{i * step - 2:.0f}" y="0" width="4" height="{h}" fill="#e5484d"/>'
                   for i, v in enumerate(pts) if v is None)
    line = " ".join(f"{x:.0f},{y:.0f}" for x, y in xy)
    return (f'<svg width="{w}" height="{h}">{gaps}<polyline points="{line}" fill="none" '
            f'stroke="#3e63dd" stroke-width="2"/></svg>')


def page():
    with lock:
        rows = "".join(
            f"<tr><td>{html.escape(k)}</td><td><b>{'LOSS' if v[-1] is None else f'{v[-1]:.1f}'}</b></td>"
            f"<td>{spark(list(v))}</td></tr>" for k, v in sorted(history.items()) if v)
        links = "".join(f"<td style='color:{'#1a7f37' if up else '#e5484d'}'>{k}: {'UP' if up else 'DOWN'}</td>"
                        for k, up in state["links"].items())
        p = state["plan"]
        ev = "".join(f"<div class='{lvl}'>{html.escape(l)}</div>" for lvl, l in events)
        return f"""<!doctype html><meta http-equiv="refresh" content="2"><title>Teras Hub monitor</title>
<style>body{{font-family:sans-serif;margin:24px}}td{{padding:4px 12px}}.ALERT{{color:#e5484d}}
.FIX{{color:#1a7f37}}.WARN{{color:#b35900}}</style>
<h2>Teras Hub network - updated {state['updated']}</h2>
<p>Active path: <b>{state['path']}</b> &nbsp; Auto-fix: <b>{state['autofix']}</b> &nbsp;
Pipeline flows missing/changed: <b>{p.get('add', 0) + p.get('replace', 0) + p.get('remove', 0)}</b> &nbsp;
Manual flows: <b>{p.get('drift', 0)}</b></p>
<table><tr>{links}</tr></table>
<h3>Measurements (last 3 min, red = ping lost)</h3><table>{rows}</table>
<h3>Events</h3>{ev}"""


def metrics():
    with lock:
        out = []
        for k, v in history.items():
            if v and v[-1] is not None:
                name = "teras_" + k.split(" (")[0].replace(" ", "_")
                out.append(f"{name} {v[-1]}")
        out.append(f"teras_manual_flows {state['plan'].get('drift', 0)}")
        out.append(f"teras_path_backup {1 if state['path'] == 'backup' else 0}")
        return "\n".join(out) + "\n"


class Web(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        body, ctype = (metrics(), "text/plain") if self.path == "/metrics" else (page(), "text/html")
        if self.path == "/state":
            body, ctype = json.dumps(state), "application/json"
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.end_headers()
        self.wfile.write(body.encode())


def main():
    net = pipeline.check(quiet=True)
    if net is None:
        return 1
    threading.Thread(target=loop, args=(net,), daemon=True).start()
    log(f"monitor started - dashboard http://localhost:{PORT}  (metrics at /metrics)")
    ThreadingHTTPServer((HOST, PORT), Web).serve_forever()


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        pass
