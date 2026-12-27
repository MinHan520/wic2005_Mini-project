# Investigation 2026-12-27 12:22:01

Active path: primary. Rules compared on all 4 switches against the intent (table, priority, full match, actions, cookie).

## 1. What `make plan` reports (the pipeline's own view)

```text
PLAN  path=primary  +0 add   -0 remove   ~0 replace   !0 manual   (0 changes)
```

## 2. Rule-by-rule comparison with the intent: 0 difference(s)

Every rule on every switch is exactly what the intent produces.

## 3. Who can reach whom through the live rules: 0 cross-tenant path(s)

No frame from any host reaches a host of another tenant. Building systems stay isolated.

## 4. Was anything used?

Packet counters on rules that differ from the intent (packets > 0 means traffic actually matched them):

- No differing rule has matched any traffic yet.

## 5. make verify (IP tests from inside the hosts)

```text
PASS  reach    st1   -> 10.77.10.12        expect=st2  got=st2
PASS  reach    st1   -> fd00:4077:10::12   expect=st2  got=st2
PASS  blocked  st1   -> 10.77.30.21        expect=no answer  got=no answer
PASS  blocked  st1   -> fd00:4077:30::21   expect=no answer  got=no answer
PASS  blocked  st1   -> 10.77.30.22        expect=no answer  got=no answer
PASS  blocked  st1   -> fd00:4077:30::22   expect=no answer  got=no answer
PASS  reach    rs1   -> 10.77.10.12        expect=rs2  got=rs2
PASS  reach    rs1   -> fd00:4077:10::12   expect=rs2  got=rs2
PASS  blocked  rs1   -> 10.77.30.21        expect=no answer  got=no answer
PASS  blocked  rs1   -> fd00:4077:30::21   expect=no answer  got=no answer
PASS  blocked  rs1   -> 10.77.30.22        expect=no answer  got=no answer
PASS  blocked  rs1   -> fd00:4077:30::22   expect=no answer  got=no answer
PASS  reach    st2   -> 10.77.10.11        expect=st1  got=st1
PASS  reach    st2   -> fd00:4077:10::11   expect=st1  got=st1
PASS  blocked  st2   -> 10.77.30.21        expect=no answer  got=no answer
PASS  blocked  st2   -> fd00:4077:30::21   expect=no answer  got=no answer
PASS  blocked  st2   -> 10.77.30.22        expect=no answer  got=no answer
PASS  blocked  st2   -> fd00:4077:30::22   expect=no answer  got=no answer
PASS  reach    rs2   -> 10.77.10.11        expect=rs1  got=rs1
PASS  reach    rs2   -> fd00:4077:10::11   expect=rs1  got=rs1
PASS  blocked  rs2   -> 10.77.30.21        expect=no answer  got=no answer
PASS  blocked  rs2   -> fd00:4077:30::21   expect=no answer  got=no answer
PASS  blocked  rs2   -> 10.77.30.22        expect=no answer  got=no answer
PASS  blocked  rs2   -> fd00:4077:30::22   expect=no answer  got=no answer
PASS  blocked  cctv1 -> 10.77.10.11        expect=no answer  got=no answer
PASS  blocked  cctv1 -> fd00:4077:10::11   expect=no answer  got=no answer
PASS  blocked  cctv1 -> 10.77.10.12        expect=no answer  got=no answer
PASS  blocked  cctv1 -> fd00:4077:10::12   expect=no answer  got=no answer
PASS  reach    cctv1 -> 10.77.30.22        expect=door1  got=door1
PASS  reach    cctv1 -> fd00:4077:30::22   expect=door1  got=door1
PASS  blocked  door1 -> 10.77.10.11        expect=no answer  got=no answer
PASS  blocked  door1 -> fd00:4077:10::11   expect=no answer  got=no answer
PASS  blocked  door1 -> 10.77.10.12        expect=no answer  got=no answer
PASS  blocked  door1 -> fd00:4077:10::12   expect=no answer  got=no answer
PASS  reach    door1 -> 10.77.30.21        expect=cctv1  got=cctv1
PASS  reach    door1 -> fd00:4077:30::21   expect=cctv1  got=cctv1
VERIFY OK  36/36 tests passed
```

