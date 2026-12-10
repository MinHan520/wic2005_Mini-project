#!/usr/bin/env bash
# C6 demo: a start-up host tries to (1) fake its MAC and (2) use an IP that is
# not its own. With port-security on, both are dropped at leaf1. Run as root.
cd "$(dirname "$0")/.." || exit 1
ask() { tools/mx st1 curl -s -m 2 10.77.10.12/id; }
pass=1

echo "1. Normal: st1 -> st2 answers: $(ask)"
echo "2. Attack A - MAC spoofing: st1 pretends to have MAC 02:77:10:00:00:99"
tools/mx st1 ip link set st1-eth0 address 02:77:10:00:00:99
r=$(ask); echo "   st1 -> st2 answers: ${r:-NO ANSWER (dropped at leaf1)}"; [ -z "$r" ] || pass=0
tools/mx st1 ip link set st1-eth0 address 02:77:10:00:00:11
echo "   leaf1 table-0 drop counter: $(ovs-ofctl -O OpenFlow13 dump-flows s3 table=0 | grep 'priority=0' | grep -oE 'n_packets=[0-9]+')"

echo "3. Attack B - IP spoofing via ARP: st1 adds 10.77.10.99 and pings st2 from it"
tools/mx st1 ip addr add 10.77.10.99/24 dev st1-eth0
tools/mx st1 ping -c 2 -W 1 -I 10.77.10.99 10.77.10.12 > /dev/null && { echo "   REPLY - not blocked"; pass=0; } \
  || echo "   no reply: ARP claiming 10.77.10.99 dropped at leaf1"
echo "   ARP-guard drop counter: $(ovs-ofctl -O OpenFlow13 dump-flows s3 'table=0,in_port=11,arp' | grep 'priority=105' | grep -oE 'n_packets=[0-9]+')"
tools/mx st1 ip addr del 10.77.10.99/24 dev st1-eth0

sleep 1; r=$(ask); echo "4. Back to normal: st1 -> st2 answers: ${r:-NO ANSWER}"; [ "$r" = st2 ] || pass=0
[ $pass = 1 ] && echo "PORT SECURITY TEST PASSED" || { echo "PORT SECURITY TEST FAILED"; exit 1; }
