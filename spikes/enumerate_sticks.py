#!/usr/bin/env python3
"""SPIKE — untested. Written on Linux against documented APIs; run on the
Windows PC with both sticks plugged in and paste the output back.

Question it answers: can two identical VelocityOne Flightsticks be told
apart by *instance*, and by which library?

    pip install pygame hidapi
    python spikes/enumerate_sticks.py

Why it matters: Gremlin identifies sticks by DirectInput instance GUID, which
is per-unit. SDL's GUID is per-model, so two identical sticks may collide.
Phase 2 (our own engine) needs a per-unit identity from whichever library we
build on. This settles it in a minute.
"""

from __future__ import annotations

import sys
from collections import Counter

PLUG_IN = "Plug both sticks in first, in PC mode (not Xbox mode)."


def via_pygame():
    print("=" * 66)
    print("pygame / SDL2")
    print("=" * 66)
    try:
        import pygame
    except ImportError:
        print("  pygame not installed:  pip install pygame")
        return None

    pygame.init()
    pygame.joystick.init()
    n = pygame.joystick.get_count()
    print(f"  {n} joystick(s) visible.  {PLUG_IN if n < 2 else ''}")
    rows = []
    for i in range(n):
        j = pygame.joystick.Joystick(i)
        j.init()
        guid = j.get_guid() if hasattr(j, "get_guid") else "(no get_guid)"
        inst = j.get_instance_id() if hasattr(j, "get_instance_id") else i
        rows.append((i, j.get_name(), guid, inst, j.get_numaxes(),
                     j.get_numbuttons(), j.get_numhats()))
        print(f"  [{i}] {j.get_name()}")
        print(f"       guid={guid}  instance_id={inst}")
        print(f"       axes={j.get_numaxes()} buttons={j.get_numbuttons()} hats={j.get_numhats()}")
    pygame.quit()

    names = Counter(r[1] for r in rows)
    twins = [name for name, c in names.items() if c > 1]
    for name in twins:
        guids = {r[2] for r in rows if r[1] == name}
        print(f"  '{name}' appears {names[name]}x — "
              f"{'DISTINCT' if len(guids) > 1 else 'IDENTICAL'} SDL GUIDs "
              f"({len(guids)} unique)")
    return rows


def via_hidapi():
    print()
    print("=" * 66)
    print("hidapi (raw HID enumeration)")
    print("=" * 66)
    try:
        import hid
    except ImportError:
        print("  hidapi not installed:  pip install hidapi")
        return None

    sticks = []
    for d in hid.enumerate():
        # usage_page 1 = Generic Desktop; usage 4 = Joystick, 5 = Gamepad
        if d.get("usage_page") == 1 and d.get("usage") in (4, 5):
            sticks.append(d)

    print(f"  {len(sticks)} joystick/gamepad HID interface(s).")
    for d in sticks:
        path = d.get("path")
        if isinstance(path, bytes):
            path = path.decode(errors="replace")
        print(f"  {d.get('product_string')!s}  vid={d.get('vendor_id'):04x} pid={d.get('product_id'):04x}")
        print(f"       serial={d.get('serial_number')!r}")
        print(f"       path={path}")

    by_model = Counter((d.get("vendor_id"), d.get("product_id")) for d in sticks)
    for key, c in by_model.items():
        if c < 2:
            continue
        group = [d for d in sticks if (d.get("vendor_id"), d.get("product_id")) == key]
        paths = {d.get("path") for d in group}
        serials = {d.get("serial_number") for d in group} - {None, ""}
        print(f"  vid/pid {key[0]:04x}:{key[1]:04x} x{c} — "
              f"paths {'DISTINCT' if len(paths) == c else 'COLLIDE'}, "
              f"serials {'DISTINCT' if len(serials) == c else 'not usable'}")
    return sticks


def main() -> int:
    print("BindStudio spike: stick identity")
    print(f"python {sys.version.split()[0]}  {sys.platform}")
    print()
    pg = via_pygame()
    hd = via_hidapi()
    print()
    print("Paste everything above back into the chat.")
    print("What we want to see: two VelocityOnes with DISTINCT hidapi paths.")
    return 0 if (pg is not None or hd is not None) else 1


if __name__ == "__main__":
    raise SystemExit(main())
