"""One vJoy device per stick.

Elite's limits - 8 axes, 32 buttons, a handful of POVs - are per device, so
merging two sticks into one vJoy device throws half of both away. Giving each
stick its own device makes every physical control routable, and lets the
numbering be the obvious one: physical axis 4 -> vJoy axis 4 (Rx), physical
button 7 -> vJoy button 7, hat 1 -> POV 1. Elite tells the two devices apart
by DeviceIndex, which the binds writer emits from hosas.toml.
"""

from __future__ import annotations

from typing import List

from hosas.generate import MappingEntry, MappingSpec


def split_per_stick(spec: MappingSpec, config, fill: bool = True) -> dict:
    """Rewrite ``spec`` in place so each stick targets its own vJoy device,
    numbered 1:1 with the physical control. Game functions stay attached to
    their physical control. With ``fill``, every physical axis and hat the
    stick has (per hosas.toml) gets a route too, so thumbsticks and trim
    wheels show up in the game as unbound axes ready to be assigned.

    Returns a summary: {"moved": n, "added": [labels], "devices": {role: id}}.
    """
    devices = {d.role: config.vjoy_for_role(d.role) for d in config.devices}
    if len(set(devices.values())) < 2:
        raise ValueError("hosas.toml routes every stick to the same vJoy device - set "
                         "`vjoy = 2` on one [[devices]] entry first")
    moved = 0
    routed = set()
    for e in spec.entries:
        dev = devices.get(e.device.upper())
        if dev is None:
            continue
        new_number = e.input_id            # 1:1 with the physical control
        if e.device_id != dev or e.vjoy != new_number:
            moved += 1
        e.device_id = dev
        e.vjoy = new_number
        routed.add((e.device.upper(), e.input_type, e.input_id))

    added: List[str] = []
    if fill:
        for d in config.devices:
            dev = devices[d.role]
            for kind, count in (("axis", d.axes), ("hat", d.hats)):
                for n in range(1, count + 1):
                    if (d.role, kind, n) in routed:
                        continue
                    if kind == "hat" and n > config.povs_for(dev):
                        continue
                    spec.entries.append(MappingEntry(device=d.role, input_type=kind, input_id=n,
                                                     vjoy=n, device_id=dev))
                    added.append(f"{d.role} {kind} {n}")
    # The lowest device is the implicit default; the rest are explicit.
    spec.vjoy_device_id = min(devices.values())
    for e in spec.entries:
        if e.device_id == spec.vjoy_device_id:
            e.device_id = 0
    order = {"axis": 0, "button": 1, "hat": 2}
    spec.entries.sort(key=lambda e: (spec.device_of(e), order.get(e.input_type, 9), e.vjoy))
    return {"moved": moved, "added": added, "devices": devices}
