# Investigation 2026-12-31 03:05:37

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
(skipped)
```

