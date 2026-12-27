#!/usr/bin/env python3
"""SPIKE — which serial number is the LEFT stick, and which is the RIGHT?

Run with HidHide's cloak off (or python.exe whitelisted):

    python spikes/identify_sticks.py

It opens every VelocityOne it can see, records what each one reports at rest,
then asks you to push ONE stick fully forward and hold. The stick whose report
changes most is that one. Then the other. It prints a block to paste into
hosas.toml so the tool can recognise each stick by serial, independent of
Gremlin's GUIDs.

Bonus: it dumps the raw report bytes, which is the start of the input half of
a Phase 2 engine — we learn the report format for free.
"""

from __future__ import annotations

import sys
import time

VID, PID = 0x10F5, 0x7055  # Turtle Beach VelocityOne Flightstick
REPORT_LEN = 64
SETTLE_S, HOLD_S = 1.0, 4.0


def open_sticks():
    try:
        import hid
    except ImportError:
        raise SystemExit("hidapi not installed:  pip install hidapi")

    sticks = []
    for info in hid.enumerate(VID, PID):
        if info.get("usage_page") != 1 or info.get("usage") not in (4, 5):
            continue
        dev = hid.device()
        dev.open_path(info["path"])
        dev.set_nonblocking(True)
        serial = info.get("serial_number") or "(none)"
        sticks.append({"serial": serial, "path": info["path"], "dev": dev,
                       "baseline": None, "score": 0, "sample": None})
    return sticks


def latest_report(dev):
    """Drain the queue and return the newest report, or None."""
    last = None
    for _ in range(64):
        data = dev.read(REPORT_LEN)
        if not data:
            break
        last = bytes(data)
    return last


def settle(sticks, seconds):
    """Record a resting report for each stick."""
    end = time.time() + seconds
    while time.time() < end:
        for s in sticks:
            r = latest_report(s["dev"])
            if r:
                s["baseline"] = r
                s["sample"] = r
        time.sleep(0.01)
    for s in sticks:
        if s["baseline"] is None:
            print(f"  ! no reports from serial {s['serial']} at rest — wiggle it once and retry")


def measure(sticks, seconds):
    """Score how far each stick's reports stray from its baseline."""
    for s in sticks:
        s["score"] = 0
    end = time.time() + seconds
    while time.time() < end:
        for s in sticks:
            r = latest_report(s["dev"])
            base = s["baseline"]
            if r and base:
                n = min(len(r), len(base))
                # Full deflection changes axis bytes by a lot; jitter by a little.
                s["score"] = max(s["score"], sum(abs(r[i] - base[i]) for i in range(n)))
                s["sample"] = r
        time.sleep(0.01)


def ask(sticks, side):
    input(f"\n  Push the {side} stick FULLY FORWARD, hold it, then press Enter... ")
    print(f"  measuring for {HOLD_S:.0f}s — keep holding")
    measure(sticks, HOLD_S)
    ranked = sorted(sticks, key=lambda s: -s["score"])
    for s in ranked:
        print(f"    serial {s['serial']:<22} moved by {s['score']}")
    winner, runner = ranked[0], ranked[1] if len(ranked) > 1 else None
    if winner["score"] == 0:
        print("  ? no data at all — the read handle is blocked (HidHide cloak on, "
              "or Gremlin holding the sticks). Ctrl+C, fix, re-run.")
        return None
    if runner and winner["score"] < 3 * max(runner["score"], 1):
        print("  ? not decisive — both moved a similar amount. Release, then retry.")
        return None
    print(f"  -> {side} = {winner['serial']}")
    input("  Release the stick and press Enter... ")
    settle(sticks, SETTLE_S)
    return winner


def main() -> int:
    print("BindStudio spike: which stick is which")
    sticks = open_sticks()
    if len(sticks) < 2:
        print(f"  saw {len(sticks)} VelocityOne(s). Need 2. Is HidHide's cloak on? "
              "Untick 'Enable device hiding', retry.")
        return 1
    for s in sticks:
        print(f"  found serial {s['serial']}")

    print("\n  Hands off both sticks for a second...")
    settle(sticks, SETTLE_S)
    if not any(s["baseline"] for s in sticks):
        input("  No reports yet. Wiggle BOTH sticks now, then press Enter... ")
        settle(sticks, 2.0)
    if not any(s["baseline"] for s in sticks):
        print("""
  Both sticks are listed but neither sends any data. That means the read
  handle is blocked, not that the sticks are idle. Two known causes:

    1. HidHide's cloak is ON. Windows still lists hidden devices (so the
       serials show up) but refuses the read handle to any process that is
       not whitelisted - and Store Python cannot be whitelisted.
       -> HidHide Configuration Client -> Devices -> untick 'Enable device
          hiding', re-run this, tick it back on afterwards.
    2. Another process holds the sticks exclusively.
       -> close Joystick Gremlin (and the game) while this runs.
""")
        for s in sticks:
            s["dev"].close()
        return 1
    for s in sticks:
        if s["baseline"]:
            print(f"  serial {s['serial']}: report is {len(s['baseline'])} bytes  "
                  f"{s['baseline'][:16].hex(' ')}…")

    left = None
    while left is None:
        left = ask(sticks, "LEFT")
    right = None
    while right is None:
        right = ask(sticks, "RIGHT")
        if right is left:
            print("  ? that was the same stick as LEFT. Push the OTHER one.")
            right = None

    print("\nPaste into hosas.toml, into the matching [[devices]] entries:\n")
    print(f'  # LEFT  (guid 11111111-…)\n  serial = "{left["serial"]}"')
    print(f'  # RIGHT (guid 22222222-…)\n  serial = "{right["serial"]}"')
    print("\nDone. Turn HidHide's cloak back on.")
    for s in sticks:
        s["dev"].close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
