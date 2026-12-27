#!/usr/bin/env python3
"""Fake Ryu/OS-Ken ofctl_rest API for testing the pipeline WITHOUT Mininet.

    python3 tests/fake_controller.py            # listens on 127.0.0.1:8080

Extra endpoint to simulate someone changing a switch by hand:
    curl -X POST localhost:8080/fake/manual -d '{"dpid":3,"priority":500,"match":{"in_port":11},"actions":[]}'
    curl -X POST localhost:8080/fake/link -d '{"dpid":3,"port":1,"up":false}'
"""
import json
import os
import re
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

SWITCHES = [1, 2, 3, 4]
FLOWS = {d: [] for d in SWITCHES}
DOWN = set()                         # (dpid, port) pairs that are down


def ryu_match(m):
    """Return the match the way Ryu's REST API prints it, when os_ken is installed
    (FAKE_RYU_FORMAT=1); otherwise as given."""
    if not os.environ.get("FAKE_RYU_FORMAT"):
        return m
    from os_ken.lib import ofctl_v1_3 as ofctl
    from os_ken.ofproto import ofproto_v1_3 as ofp, ofproto_v1_3_parser as parser

    class DP:
        ofproto, ofproto_parser, id = ofp, parser, 0
    return ofctl.match_to_str(ofctl.to_match(DP(), m))


def act_str(a):                      # same text format Ryu prints for OF1.3
    t = a["type"]
    if t == "OUTPUT":
        return f"OUTPUT:{a['port']}"
    if t == "GOTO_TABLE":
        return f"GOTO_TABLE:{a['table_id']}"
    if t == "PUSH_VLAN":
        return f"PUSH_VLAN:{a['ethertype']}"
    if t == "SET_FIELD":
        return f"SET_FIELD: {{{a['field']}:{a['value']}}}"
    return t


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def reply(self, obj=None):
        body = b"" if obj is None else json.dumps(obj).encode()
        self.send_response(200)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        for fl in FLOWS.values():         # pretend traffic: classify flows count bytes
            for f in fl:
                if f["table_id"] == 0 and f["priority"] == 100 and any(a.startswith("PUSH_VLAN") for a in f["actions"]):
                    f["byte_count"] += 1500 * 40
                    f["packet_count"] += 40
        if self.path == "/stats/switches":
            return self.reply(SWITCHES)
        m = re.match(r"/stats/portdesc/(\d+)$", self.path)
        if m:
            d = int(m.group(1))
            return self.reply({str(d): [{"port_no": p, "name": f"s{d}-eth{p}", "config": 0,
                                         "state": 1 if (d, p) in DOWN else 0} for p in (1, 2)]})
        m = re.match(r"/stats/flow/(\d+)$", self.path)
        if m:
            d = int(m.group(1))
            out = [dict({k: v for k, v in f.items() if k != "added"},
                        duration_sec=int(time.time() - f["added"])) for f in FLOWS.get(d, [])]
            return self.reply({str(d): out})
        self.send_response(404)
        self.end_headers()

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        d = body.get("dpid")
        if self.path in ("/stats/flowentry/add", "/fake/manual"):
            FLOWS[d] = [f for f in FLOWS[d] if not (f["table_id"] == body.get("table_id", 0) and
                        f["priority"] == body.get("priority", 0) and f["match"] == ryu_match(body.get("match", {})))]
            FLOWS[d].append({"cookie": body.get("cookie", 0), "table_id": body.get("table_id", 0),
                             "packet_count": 0, "byte_count": 0, "added": time.time(),
                             "priority": body.get("priority", 0), "match": ryu_match(body.get("match", {})),
                             "actions": [act_str(a) for a in body.get("actions", [])]})
        elif self.path == "/stats/flowentry/delete":
            mask = body.get("cookie_mask", 0)
            FLOWS[d] = [f for f in FLOWS[d] if (f["cookie"] & mask) != (body.get("cookie", 0) & mask)]
        elif self.path == "/fake/recookie":   # {"dpid":3,"cookie":old,"new":new} - relabel a flow
            for f in FLOWS[d]:
                if f["cookie"] == body["cookie"]:
                    f["cookie"] = body["new"]
        elif self.path == "/fake/link":   # {"dpid":3,"port":1,"up":false}
            (DOWN.discard if body["up"] else DOWN.add)((d, body["port"]))
        elif self.path == "/fake/edit":   # change the output port of an existing flow, keep cookie
            for f in FLOWS[d]:
                if f["cookie"] == body["cookie"]:
                    f["actions"] = [act_str(a) for a in body["actions"]]
        return self.reply()


if __name__ == "__main__":
    HTTPServer(("127.0.0.1", 8080), H).serve_forever()
