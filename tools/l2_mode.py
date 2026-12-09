#!/usr/bin/env python3
"""Temporarily use OVS VLAN learning and RSTP instead of pipeline flows.

Run as root while the Teras Hub Mininet topology is active. Stop with Ctrl+C;
the pipeline's intent-driven OpenFlow rules are restored before exit.
"""

import argparse
import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from pipeline import net


def run(*args):
    subprocess.run(args, check=True)


def port_name(switch, port):
    return f"{switch}-eth{port}"


def configured_ports(intent):
    ports = {switch["name"]: set() for switch in intent["switch"]}
    host_ports = []
    link_ports = []
    tenants = {tenant["name"]: tenant for tenant in intent["tenant"]}

    for host in intent["host"]:
        name = port_name(host["switch"], host["port"])
        ports[host["switch"]].add(name)
        host_ports.append((name, tenants[host["tenant"]]["tag"]))

    for link in intent["link"]:
        a = port_name(link["a"], link["a-port"])
        b = port_name(link["b"], link["b-port"])
        ports[link["a"]].add(a)
        ports[link["b"]].add(b)
        link_ports.extend(((a, link["purpose"]), (b, link["purpose"])))

    return ports, host_ports, link_ports, sorted(
        tenant["tag"] for tenant in intent["tenant"]
    )


def verify_topology_ports(ports):
    for switch, expected in ports.items():
        actual = set(
            subprocess.run(
                ["ovs-vsctl", "list-ports", switch],
                check=True,
                capture_output=True,
                text=True,
            ).stdout.splitlines()
        )
        missing = expected - actual
        if missing:
            raise RuntimeError(
                f"{switch} is missing expected Mininet ports: "
                + ", ".join(sorted(missing))
            )


def activate(intent, host_ports, link_ports, tags):
    tag_list = ",".join(str(tag) for tag in tags)
    for switch in intent["switch"]:
        name = switch["name"]
        priority = "4096" if name == "s1" else "32768"
        run(
            "ovs-vsctl",
            "set",
            "Bridge",
            name,
            "rstp_enable=true",
            "stp_enable=false",
            f"other_config:rstp-priority={priority}",
        )
        run("ovs-ofctl", "-O", "OpenFlow13", "del-flows", name)

    for port, tag in host_ports:
        run("ovs-vsctl", "clear", "Port", port, "trunks", "vlan_mode")
        run("ovs-vsctl", "set", "Port", port, f"tag={tag}")
        run(
            "ovs-vsctl",
            "set",
            "Port",
            port,
            "other_config:rstp-port-admin-edge=true",
        )

    for port, purpose in link_ports:
        path_cost = "10" if purpose == "primary" else "100"
        run("ovs-vsctl", "clear", "Port", port, "tag")
        run(
            "ovs-vsctl",
            "set",
            "Port",
            port,
            "vlan_mode=trunk",
            f"trunks={tag_list}",
            f"other_config:rstp-port-path-cost={path_cost}",
            "other_config:rstp-port-admin-edge=false",
        )

    for switch in intent["switch"]:
        run(
            "ovs-ofctl",
            "-O",
            "OpenFlow13",
            "add-flow",
            switch["name"],
            "priority=0,actions=NORMAL",
        )


def restore(intent, host_ports, link_ports):
    errors = []

    def attempt(*args):
        try:
            run(*args)
        except (OSError, subprocess.CalledProcessError) as error:
            print(f"RESTORE ERROR: {' '.join(args)}: {error}", file=sys.stderr)
            errors.append(error)

    for switch in intent["switch"]:
        name = switch["name"]
        attempt("ovs-ofctl", "-O", "OpenFlow13", "del-flows", name)
        attempt(
            "ovs-vsctl",
            "set",
            "Bridge",
            name,
            "rstp_enable=false",
            "stp_enable=false",
        )
        attempt("ovs-vsctl", "remove", "Bridge", name, "other_config", "rstp-priority")

    for port, _tag in host_ports:
        attempt("ovs-vsctl", "clear", "Port", port, "tag", "trunks", "vlan_mode")
        attempt("ovs-vsctl", "remove", "Port", port, "other_config", "rstp-port-admin-edge")

    for port, _purpose in link_ports:
        attempt("ovs-vsctl", "clear", "Port", port, "tag", "trunks", "vlan_mode")
        attempt("ovs-vsctl", "remove", "Port", port, "other_config", "rstp-port-path-cost")
        attempt("ovs-vsctl", "remove", "Port", port, "other_config", "rstp-port-admin-edge")

    apply_error = None
    for attempt_number in range(1, 4):
        try:
            result = net.apply(intent, fix_drift=True, quiet=True)
        except (SystemExit, ValueError) as error:
            apply_error = error
        else:
            if result == 0:
                apply_error = None
                break
            apply_error = RuntimeError(f"pipeline apply returned {result}")

        if attempt_number < 3:
            print(
                f"RESTORE WARNING: pipeline apply failed; retrying "
                f"({attempt_number}/3): {apply_error}",
                file=sys.stderr,
            )
            time.sleep(1)

    if apply_error is not None:
        print(
            f"RESTORE ERROR: pipeline apply failed after 3 attempts: {apply_error}",
            file=sys.stderr,
        )
        errors.append(apply_error)

    return not errors


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()

    if os.geteuid() != 0:
        print("ERROR: Run this mode as root (inside the course container, you are root).")
        return 1

    intent = net.check(quiet=True)
    if intent is None:
        return 1

    print("Checking controller and switch connections before changing mode...", flush=True)
    try:
        connected = set(net.api("GET", "/stats/switches") or [])
    except (SystemExit, ValueError) as error:
        print(f"ERROR: cannot reach the controller before changing switch state: {error}")
        return 1
    missing_switches = sorted(
        {switch["dpid"] for switch in intent["switch"]} - connected
    )
    if missing_switches:
        print(
            "ERROR: all switches must be connected before changing mode; missing "
            + ", ".join(str(dpid) for dpid in missing_switches)
        )
        return 1

    ports, host_ports, link_ports, tags = configured_ports(intent)
    try:
        verify_topology_ports(ports)
    except (OSError, subprocess.CalledProcessError, RuntimeError) as error:
        print(f"ERROR: cannot use the running Mininet topology: {error}", file=sys.stderr)
        return 1

    stop = threading.Event()
    signal.signal(signal.SIGINT, lambda _signum, _frame: stop.set())
    signal.signal(signal.SIGTERM, lambda _signum, _frame: stop.set())

    print(
        "WARNING: replacing switch flows with NORMAL; "
        "the pipeline rules will be restored on exit.",
        flush=True,
    )
    result = 0
    try:
        activate(intent, host_ports, link_ports, tags)
        print("L2/RSTP MODE ACTIVE; press Ctrl+C to restore pipeline mode.", flush=True)
        stop.wait()
    except (OSError, subprocess.CalledProcessError) as error:
        print(f"ERROR: failed to configure VLAN/RSTP mode: {error}", file=sys.stderr)
        result = 1
    finally:
        print("Restoring pipeline mode...", flush=True)
        if not restore(intent, host_ports, link_ports):
            result = 1
    return result


if __name__ == "__main__":
    sys.exit(main())
