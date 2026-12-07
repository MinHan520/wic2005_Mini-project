
#!/usr/bin/env python3

import ipaddress
import os
import shlex
import sys
import time
from pathlib import Path

import yaml

from mininet.net import Mininet
from mininet.node import OVSSwitch, RemoteController
from mininet.topo import Topo


# ============================================================
# Load network intent
# ============================================================

PROJECT_ROOT = Path(__file__).resolve().parent.parent
INTENT_FILE = PROJECT_ROOT / 'intent' / 'teras-hub.yaml'


def load_intent():

    if not INTENT_FILE.is_file():
        raise FileNotFoundError(
            f'Network intent not found: {INTENT_FILE}'
        )

    with open(INTENT_FILE, 'r', encoding='utf-8') as f:
        config = yaml.safe_load(f)

    if not isinstance(config, dict) or 'network' not in config:
        raise ValueError('Invalid network intent YAML')

    network = config['network']

    for section in ('tenant', 'switch', 'link', 'host'):
        if not isinstance(network.get(section), list):
            raise ValueError(
                f'Network intent must contain a list: {section}'
            )

    return network


# ============================================================
# Network topology
# ============================================================

class TerasTopo(Topo):

    def __init__(self, intent):

        self.intent = intent
        super().__init__()

    def build(self):

        switches = {}
        tenants = {
            tenant['name']: tenant
            for tenant in self.intent['tenant']
        }

        # ----------------------------------------------------
        # Create switches
        # ----------------------------------------------------

        for switch in self.intent['switch']:

            name = switch['name']
            dpid = f"{int(switch['dpid']):016x}"

            switches[name] = self.addSwitch(
                name,
                dpid=dpid,
                protocols='OpenFlow13',
                failMode='secure'
            )

        # ----------------------------------------------------
        # Create inter-switch links
        # ----------------------------------------------------

        for link in self.intent['link']:

            a = link['a']
            b = link['b']

            if a not in switches or b not in switches:
                raise ValueError(
                    f"Link references unknown switch: {a} - {b}"
                )

            self.addLink(
                switches[a],
                switches[b],
                port1=int(link['a-port']),
                port2=int(link['b-port'])
            )

        # ----------------------------------------------------
        # Create hosts and attach them to switches
        # ----------------------------------------------------

        for host in self.intent['host']:

            name = host['name']
            tenant_name = host['tenant']
            switch_name = host['switch']

            if tenant_name not in tenants:
                raise ValueError(
                    f"Host {name} references unknown tenant "
                    f"{tenant_name}"
                )

            if switch_name not in switches:
                raise ValueError(
                    f"Host {name} references unknown switch "
                    f"{switch_name}"
                )

            tenant = tenants[tenant_name]

            # Obtain subnet prefix lengths from tenant configuration.
            ipv4_network = ipaddress.ip_network(
                tenant['ipv4-prefix']
            )

            ipv6_network = ipaddress.ip_network(
                tenant['ipv6-prefix']
            )

            # Validate host addresses and add their subnet masks.
            ipv4 = ipaddress.ip_address(host['ipv4'])
            ipv6 = ipaddress.ip_address(host['ipv6'])

            if ipv4 not in ipv4_network:
                raise ValueError(
                    f"{name}: IPv4 address {ipv4} is outside "
                    f"{ipv4_network}"
                )

            if ipv6 not in ipv6_network:
                raise ValueError(
                    f"{name}: IPv6 address {ipv6} is outside "
                    f"{ipv6_network}"
                )

            node = self.addHost(
                name,
                mac=host['mac'],
                ip=f'{ipv4}/{ipv4_network.prefixlen}'
            )

            # Host port is connected to the configured switch port.
            self.addLink(
                node,
                switches[switch_name],
                port2=int(host['port'])
            )

        print(
            f"Topology loaded: "
            f"{len(switches)} switches, "
            f"{len(self.intent['host'])} hosts, "
            f"{len(self.intent['link'])} links"
        )


# ============================================================
# HTTP identity service
# The pipeline's verify command requests GET /id from hosts.
# ============================================================

ID_SERVER = r'''
import socket
import sys

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


HOSTNAME = sys.argv[1]


class Handler(BaseHTTPRequestHandler):

    def do_GET(self):

        if self.path != "/id":
            self.send_error(404)
            return

        body = HOSTNAME.encode()

        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format, *args):
        pass


class DualStackServer(ThreadingHTTPServer):
    address_family = socket.AF_INET6

    def server_bind(self):

        self.socket.setsockopt(
            socket.IPPROTO_IPV6,
            socket.IPV6_V6ONLY,
            0
        )

        super().server_bind()


server = DualStackServer(("::", 80), Handler)
server.serve_forever()
'''


def start_identity_services(net, intent):

    # Mininet hosts share the filesystem.
    server_file = '/tmp/teras_id_server.py'

    with open(server_file, 'w', encoding='utf-8') as f:
        f.write(ID_SERVER)

    tenants = {
        tenant['name']: tenant
        for tenant in intent['tenant']
    }

    for host_config in intent['host']:

        name = host_config['name']
        tenant = tenants[host_config['tenant']]

        host = net.get(name)
        interface = host.defaultIntf().name

        ipv6_network = ipaddress.ip_network(
            tenant['ipv6-prefix']
        )

        ipv6 = ipaddress.ip_address(host_config['ipv6'])

        # Configure IPv6 directly from the YAML intent.
        host.cmd(
            f'ip -6 addr add {ipv6}/{ipv6_network.prefixlen} '
            f'dev {interface}'
        )

        # Start HTTP identity service on port 80.
        command = (
            f'python3 {server_file} {shlex.quote(name)} '
            f'> /tmp/teras_id_{name}.log 2>&1 &'
        )

        host.cmd(command)

    print(
        f"Identity services started on "
        f"{len(intent['host'])} hosts"
    )


# ============================================================
# Main
# ============================================================

def main():

    if os.geteuid() != 0:
        sys.exit('ERROR: Run this topology with sudo.')

    controller_ip = os.environ.get(
        'TERAS_CTRL_IP',
        '127.0.0.1'
    )

    controller_port = 6653

    try:
        intent = load_intent()
    except Exception as error:
        sys.exit(f'ERROR loading network intent: {error}')

    print('Starting Teras Hub topology...')
    print(f'Network intent: {INTENT_FILE}')
    print(f'Connecting to Ryu at {controller_ip}:{controller_port}')

    topo = TerasTopo(intent)

    net = Mininet(
        topo=topo,
        controller=None,
        switch=OVSSwitch,
        autoSetMacs=False,
        autoStaticArp=False
    )

    net.addController(
        'c0',
        controller=RemoteController,
        ip=controller_ip,
        port=controller_port
    )

    try:

        net.start()

        print('Mininet network started')

        start_identity_services(net, intent)

        print('Teras Hub topology is running.')
        print('Press Ctrl+C to stop.')

        while True:
            time.sleep(1)

    except KeyboardInterrupt:
        print('\nStopping Teras Hub topology...')

    finally:
        net.stop()
        print('Teras Hub topology stopped.')


if __name__ == '__main__':
    main()
