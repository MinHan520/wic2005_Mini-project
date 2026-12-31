# Investigation 2026-12-31 03:05:36

Active path: primary. Rules compared on all 4 switches against the intent (table, priority, full match, actions, cookie).

## 1. What `make plan` reports (the pipeline's own view)

```text
PLAN  path=primary  +1 add   -1 remove   ~0 replace   !1 manual   (2 changes)
  + s2 t0 p100 {"in_port": 2} -> ['OUTPUT:1']
  - s2 t0 p100 cookie=0x7700000000000abc
  ! MANUAL CHANGE on s4: t1 p300 match={"dl_dst": "02:77:30:00:00:21", "dl_vlan": "1010"} actions=['POP_VLAN', 'OUTPUT:21'] cookie=0x0
```

## 2. Rule-by-rule comparison with the intent: 2 difference(s)

| # | Switch | Kind | Table/prio | Match | Actions on switch | Cookie | Looks like pipeline cookie? | Installed (s ago) | Packets |
|---|---|---|---|---|---|---|---|---|---|
| 1 | s2 | LABEL CHANGED | t0 p100 | `{"in_port": 2}` | `['OUTPUT:1']` | 0x7700000000000abc | yes | 3 | 9 |
| 2 | s4 | UNRECORDED RULE | t1 p300 | `{"dl_dst": "02:77:30:00:00:21", "dl_vlan": "1010"}` | `['POP_VLAN', 'OUTPUT:21']` | 0x0 | no | 3 | 3 |

- **#1 LABEL CHANGED**: same match and actions as the intent; only the cookie/label differs; intent cookie 0x773525225c24d36b
- **#2 UNRECORDED RULE**: rule exists on the switch but the intent never produces it

## 3. Who can reach whom through the live rules: 1 cross-tenant path(s)

| From | Probe | Reached | Path (rules used) |
|---|---|---|---|
| st2 | IPv4 to cctv1 | **cctv1** | s4 t0 p100 cookie 0x77a76e05c6662824 / s4 t1 p300 cookie 0x0 / -> cctv1 |

## 4. Was anything used?

Packet counters on rules that differ from the intent (packets > 0 means traffic actually matched them):

- s2 t0 p100 cookie 0x7700000000000abc: 9 packets, 670 bytes, installed 3 s ago
- s4 t1 p300 cookie 0x0: 3 packets, 294 bytes, installed 3 s ago

## 5. make verify (IP tests from inside the hosts)

```text
(skipped)
```

