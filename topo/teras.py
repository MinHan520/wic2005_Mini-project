#!/usr/bin/env python3

import os
import shlex
import signal
import sys
import time

from mininet.net import Mininet
from mininet.node import OVSSwitch, RemoteController
from mininet.topo import Topo


# ============================================================
# Network topology
# ============================================================

class TerasTopo(Topo):

    def build(self):

        # Core switches
        s1 = self.addSwitch(
            's1',
            dpid='0000000000000001',
            protocols='OpenFlow13',
            failMode='secure'
        )

        s2 = self.addSwitch(
            's2',
            dpid='0000000000000002',
            protocols='OpenFlow13',
            failMode='secure'
        )

        # Leaf switches
        s3 = self.addSwitch(
            's3',
            dpid='0000000000000003',
            protocols='OpenFlow13',
            failMode='secure'
        )

        s4 = self.addSwitch(
            's4',
            dpid='0000000000000004',
            protocols='OpenFlow13',
            failMode='secure'
        )

        # ----------------------------------------------------
        # Inter-switch links
        # ----------------------------------------------------

        # Primary path: s3 -> s1 -> s4
        self.addLink(s3, s1, port1=1, port2=1)
        self.addLink(s4, s1, port1=1, port2=2)

        # Backup path: s3 -> s2 -> s4
        self.addLink(s3, s2, port1=2, port2=1)
        self.addLink(s4, s2, port1=2, port2=2)

        # ----------------------------------------------------
        # Hosts attached to s3
        # ----------------------------------------------------

        st1 = self.addHost(
            'st1',
            mac='02:77:10:00:00:11',
            ip='10.77.10.11/24'
        )

        rs1 = self.addHost(
            'rs1',
            mac='02:77:20:00:00:11',
            ip='10.77.10.11/24'
        )

        self.addLink(st1, s3, port2=11)
        self.addLink(rs1, s3, port2=12)

        # ----------------------------------------------------
        # Hosts attached to s4
        # ----------------------------------------------------

        st2 = self.addHost(
            'st2',
            mac='02:77:10:00:00:12',
            ip='10.77.10.12/24'
        )

        rs2 = self.addHost(
            'rs2',
            mac='02:77:20:00:00:12',
            ip='10.77.10.12/24'
        )

        cctv1 = self.addHost(
            'cctv1',
            mac='02:77:30:00:00:21',
            ip='10.77.30.21/24'
        )

        door1 = self.addHost(
            'door1',
            mac='02:77:30:00:00:22',
            ip='10.77.30.22/24'
        )

        self.addLink(st2, s4, port2=11)
        self.addLink(rs2, s4, port2=12)
        self.addLink(cctv1, s4, port2=21)
        self.addLink(door1, s4, port2=22)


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


def start_identity_services(net):

    # Mininet hosts share the filesystem, so one script is sufficient.
    server_file = '/tmp/teras_id_server.py'

    with open(server_file, 'w') as f:
        f.write(ID_SERVER)

    ipv6_addresses = {
        'st1': 'fd00:4077:10::11',
        'rs1': 'fd00:4077:10::11',
        'st2': 'fd00:4077:10::12',
        'rs2': 'fd00:4077:10::12',
        'cctv1': 'fd00:4077:30::21',
        'door1': 'fd00:4077:30::22',
    }

    for name, ipv6 in ipv6_addresses.items():

        host = net.get(name)
        interface = host.defaultIntf().name

        # Configure the host's IPv6 address.
        host.cmd(
            f'ip -6 addr add {ipv6}/64 dev {interface}'
        )

        # Start an HTTP service on port 80.
        command = (
            f'python3 {server_file} {shlex.quote(name)} '
            f'> /tmp/teras_id_{name}.log 2>&1 &'
        )

        host.cmd(command)

    print('Identity services started on all six hosts')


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

    print('Starting Teras Hub topology...')
    print(f'Connecting to Ryu at {controller_ip}:{controller_port}')

    topo = TerasTopo()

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

        start_identity_services(net)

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