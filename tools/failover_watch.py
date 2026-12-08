#!/usr/bin/env python3
"""Watch uplink state and reapply pipeline flows when the preferred path changes."""

import argparse
import signal
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from pipeline import net


def timestamp():
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--interval",
        type=float,
        default=1.0,
        help="seconds between controller checks (default: 1)",
    )
    args = parser.parse_args()
    if args.interval <= 0:
        parser.error("--interval must be greater than zero")

    intent = net.check(quiet=True)
    if intent is None:
        return 1

    stop = threading.Event()
    signal.signal(signal.SIGINT, lambda _signum, _frame: stop.set())
    signal.signal(signal.SIGTERM, lambda _signum, _frame: stop.set())

    last_path = None
    print(
        f"{timestamp()} C3 watcher started; API={net.API}; "
        f"poll_interval={args.interval:g}s",
        flush=True,
    )

    while not stop.is_set():
        try:
            plan = net.make_plan(intent)
        except (SystemExit, ValueError) as error:
            print(f"{timestamp()} ERROR checking controller state: {error}", flush=True)
            stop.wait(args.interval)
            continue

        if plan["missing_switches"]:
            missing = ", ".join(str(dpid) for dpid in plan["missing_switches"])
            print(f"{timestamp()} WAIT switches not connected: {missing}", flush=True)
        else:
            path = plan["path"]
            if path != last_path:
                print(f"{timestamp()} PATH observed={path}", flush=True)
                last_path = path

            changed = any(plan[key] for key in ("add", "remove", "replace"))
            if changed:
                try:
                    result = net.apply(
                        intent,
                        fix_drift=False,
                        quiet=True,
                        path=path,
                        ignore_drift=True,
                    )
                except (SystemExit, ValueError) as error:
                    print(f"{timestamp()} ERROR applying {path} path: {error}", flush=True)
                else:
                    if result:
                        print(
                            f"{timestamp()} ERROR pipeline apply returned {result} "
                            f"for {path} path",
                            flush=True,
                        )
                    else:
                        print(f"{timestamp()} APPLIED path={path}", flush=True)

        stop.wait(args.interval)

    print(f"{timestamp()} C3 watcher stopped", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
