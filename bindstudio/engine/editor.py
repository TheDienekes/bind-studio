"""Edit the mapping: pure functions on a MappingSpec, no file IO.

Two operations, both keep the invariant that a game function lives on at
most one control and a vJoy input on at most one physical control:

    set_function   this control now does <function> in the game
    move_route     what this control does now happens on THAT control

The app calls these, then hands the spec to hosas.generate, which writes the
Gremlin profile and the Elite binds together so they cannot drift.
"""

from __future__ import annotations

from typing import List, Optional

from hosas.generate import BindSpec, MappingEntry, MappingSpec


class EditError(Exception):
    pass


def _find(spec: MappingSpec, role: str, kind: str, number: int) -> Optional[MappingEntry]:
    for e in spec.entries:
        if e.device == role and e.input_type == kind and e.input_id == number:
            return e
    return None


def unbind_function(spec: MappingSpec, function: str) -> int:
    """Remove a game function from wherever it is bound. Returns how many."""
    n = 0
    for e in spec.entries:
        keep = [b for b in e.binds if b.function != function]
        n += len(e.binds) - len(keep)
        e.binds = keep
    return n


def set_function(spec: MappingSpec, role: str, kind: str, number: int,
                 function: Optional[str], direction: Optional[str] = None,
                 slot: str = "Primary", inverted: Optional[bool] = None,
                 half: Optional[str] = None) -> MappingEntry:
    """Bind ``function`` to this control (or clear it with function=None).

    For a hat, ``direction`` picks which way. For an axis, ``half`` ("Pos" /
    "Neg" - also accepted in ``direction``) binds one END of the axis as a
    button (Elite's ``Pos_Joy_RYAxis``): a button-type function on a
    thumbstick push, alongside whatever analogue function the whole axis
    carries. The function is first removed from anywhere else, so it cannot
    end up on two controls.
    """
    entry = _find(spec, role, kind, number)
    if entry is None:
        raise EditError(f"{role} {kind} {number} is not routed to vJoy - route it first")
    if kind == "hat" and direction not in ("Up", "Right", "Down", "Left"):
        raise EditError("a hat bind needs a direction: Up, Right, Down or Left")
    if kind == "axis" and half is None and direction and direction.capitalize() in ("Pos", "Neg"):
        half = direction
    if half is not None:
        if kind != "axis":
            raise EditError("only an axis has Pos/Neg ends")
        half = half.capitalize()
        if half not in ("Pos", "Neg"):
            raise EditError("an axis end is Pos or Neg")

    # Which of this entry's binds are being replaced?
    if kind == "hat":
        keep = [b for b in entry.binds if b.direction != direction]
        old = [b for b in entry.binds if b.direction == direction]
    elif kind == "axis":
        # the analogue binding and each end-as-button are separate things
        keep = [b for b in entry.binds if (b.half or None) != half]
        old = [b for b in entry.binds if (b.half or None) == half]
    else:
        keep, old = [], list(entry.binds)

    if function:
        unbind_function(spec, function)
        was_inverted = next((b.inverted for b in old), False)
        keep.append(BindSpec(
            function=function,
            slot="Binding" if kind == "axis" and not half else slot,
            direction=direction if kind == "hat" else None,
            half=half,
            inverted=(was_inverted if inverted is None else inverted) if not half else False,
            deadzone=next((b.deadzone for b in old), "0.00000000"),
        ))
    entry.binds = keep
    return entry


def set_inverted(spec: MappingSpec, role: str, kind: str, number: int, inverted: bool) -> int:
    """Set Elite's Inverted flag on every axis bind of this control.
    Returns how many binds changed."""
    entry = _find(spec, role, kind, number)
    if entry is None or kind != "axis":
        return 0
    changed = 0
    for b in entry.binds:
        if b.inverted != bool(inverted):
            b.inverted = bool(inverted)
            changed += 1
    return changed


def flip_inverted(spec: MappingSpec, role: str, kind: str, number: int) -> List[str]:
    """Toggle Inverted on this control's axis binds (used when a relearn
    changed the axis polarity so the game keeps behaving the same).
    Returns the functions that were flipped."""
    entry = _find(spec, role, kind, number)
    if entry is None or kind != "axis":
        return []
    out = []
    for b in entry.binds:
        b.inverted = not b.inverted
        out.append(b.function)
    return out


def renumber(spec: MappingSpec, role: str, kind: str, mapping: dict) -> int:
    """Physical numbers changed meaning (a recalibration numbered the buttons
    differently): every route on old number N now lives on mapping[N], so the
    same physical control keeps doing the same thing. Returns how many moved."""
    moved = 0
    for e in spec.entries:
        if e.device == role and e.input_type == kind and e.input_id in mapping:
            new = int(mapping[e.input_id])
            if new != e.input_id:
                e.input_id = new
                moved += 1
    return moved


def align_one_to_one(spec: MappingSpec, role: str, limits: Optional[dict] = None) -> int:
    """vJoy number = physical number for every route of ``role`` (the rule a
    device-per-stick setup keeps). ``limits`` = {kind: max} for the device;
    a control numbered past the limit keeps its current target. Returns how
    many changed."""
    limits = limits or {}
    changed = 0
    for e in spec.entries:
        if e.device != role:
            continue
        cap = limits.get(e.input_type)
        if cap is not None and e.input_id > cap:
            continue
        if e.vjoy == e.input_id:
            continue
        # Another stick sharing this device already holds that number (a
        # single-device setup): leave it, 1:1 only makes sense per device.
        dev = spec.device_of(e)
        clash = any(o is not e and o.device != role and o.input_type == e.input_type
                    and o.mode == e.mode and spec.device_of(o) == dev and o.vjoy == e.input_id
                    for o in spec.entries)
        if clash:
            continue
        e.vjoy = e.input_id
        changed += 1
    return changed


def set_target(spec: MappingSpec, role: str, kind: str, number: int, vjoy: int) -> Optional[tuple]:
    """Point a control at a different vJoy number on its own device. If
    another control of that kind on the same device already has it, the two
    swap numbers (functions stay with their physical controls). Returns the
    (role, kind, number) that was swapped, or None."""
    entry = _find(spec, role, kind, number)
    if entry is None:
        raise EditError(f"{role} {kind} {number} is not routed")
    vjoy = int(vjoy)
    if vjoy < 1:
        raise EditError("vJoy numbers start at 1")
    if vjoy == entry.vjoy:
        return None
    dev = spec.device_of(entry)
    other = next((e for e in spec.entries
                  if e is not entry and e.input_type == kind and e.mode == entry.mode
                  and spec.device_of(e) == dev and e.vjoy == vjoy), None)
    if other is not None:
        other.vjoy, entry.vjoy = entry.vjoy, vjoy
        return (other.device, other.input_type, other.input_id)
    entry.vjoy = vjoy
    return None


def move_route(spec: MappingSpec, src: tuple, dst: tuple, device_for_role=None,
               limit: int = 32) -> None:
    """Whatever ``src`` does in the game now happens on ``dst``.

    src/dst are (role, kind, number). Kinds must match. The game functions
    move; each control keeps its own vJoy target, so the physical -> vJoy
    numbering stays stable (1:1 per stick). If dst is not routed yet it gets a
    route on its stick's own vJoy device (``device_for_role(role)``),
    preferring the same number as the physical control; without a device
    resolver (single-device setups) dst simply takes over src's route.
    """
    if src == dst:
        return
    if src[1] != dst[1]:
        raise EditError(f"cannot move a {src[1]} onto a {dst[1]}")
    a = _find(spec, *src)
    if a is None:
        raise EditError(f"{src[0]} {src[1]} {src[2]} is not routed")
    b = _find(spec, *dst)
    if b is not None:
        a.binds, b.binds = b.binds, a.binds
        return
    if device_for_role is None:
        a.device, a.input_id = dst[0], dst[2]
        return
    dev = int(device_for_role(dst[0]))
    free = free_vjoy(spec, dst[1], limit, a.mode, device=dev, default_device=spec.vjoy_device_id)
    if not free:
        raise EditError(f"vJoy device {dev} has no free {dst[1]} slot for {dst[0]} {dst[1]} {dst[2]}")
    number = dst[2] if dst[2] in free else free[0]
    new = MappingEntry(device=dst[0], input_type=dst[1], input_id=dst[2], vjoy=number,
                       device_id=0 if dev == spec.vjoy_device_id else dev, mode=a.mode,
                       binds=a.binds)
    a.binds = []
    spec.entries.append(new)


def fill_one_to_one(spec: MappingSpec, role: str, caps: dict, device: int = 0,
                    limits: Optional[dict] = None, povs: int = 1) -> List[str]:
    """Route EVERY physical control of ``role`` that has no route yet to the
    same number on its vJoy device: button 7 -> Joy_7, axis 4 -> Rx, hat 1 ->
    POV1. ``caps`` = {"axes": n, "buttons": n, "hats": n} from hosas.toml.
    A number already driven by something else is left alone (reported).
    Returns the labels added, e.g. ["RIGHT button 9", ...]."""
    limits = limits or {}
    dev = device or spec.vjoy_device_id
    added: List[str] = []
    for kind, count in (("axis", int(caps.get("axes") or 0)), ("hat", int(caps.get("hats") or 0)),
                        ("button", int(caps.get("buttons") or 0))):
        cap = limits.get(kind)
        for n in range(1, count + 1):
            if cap is not None and n > cap:
                break
            if kind == "hat" and n > povs:
                break
            if _find(spec, role, kind, n) is not None:
                continue
            taken = any(e.input_type == kind and e.vjoy == n and e.mode == "Default" and spec.device_of(e) == dev
                        for e in spec.entries)
            if taken:
                continue
            spec.entries.append(MappingEntry(device=role, input_type=kind, input_id=n, vjoy=n, mode="Default",
                                             device_id=0 if dev == spec.vjoy_device_id else dev))
            added.append(f"{role} {kind} {n}")
    return added


def route_control(spec: MappingSpec, role: str, kind: str, number: int,
                  vjoy: int, mode: str = "Default", device: int = 0) -> MappingEntry:
    """Give an unrouted control a vJoy target (no game function yet)."""
    if _find(spec, role, kind, number) is not None:
        raise EditError(f"{role} {kind} {number} is already routed")
    dev = device or spec.vjoy_device_id
    for e in spec.entries:
        if e.input_type == kind and e.vjoy == vjoy and e.mode == mode and spec.device_of(e) == dev:
            raise EditError(f"vJoy {kind} {vjoy} is already driven by {e.device} {kind} {e.input_id}")
    entry = MappingEntry(device=role, input_type=kind, input_id=number, vjoy=vjoy, mode=mode,
                         device_id=0 if dev == spec.vjoy_device_id else dev)
    spec.entries.append(entry)
    return entry


def unroute_control(spec: MappingSpec, role: str, kind: str, number: int) -> List[BindSpec]:
    """Drop a control from vJoy entirely. Returns the binds it carried."""
    entry = _find(spec, role, kind, number)
    if entry is None:
        return []
    spec.entries.remove(entry)
    return entry.binds


def free_vjoy(spec: MappingSpec, kind: str, limit: int, mode: str = "Default",
              device: int = 0, default_device: int = 0) -> List[int]:
    """Unused vJoy numbers of ``kind`` on one device (default: the spec's)."""
    dev = device or default_device or spec.vjoy_device_id
    used = {e.vjoy for e in spec.entries
            if e.input_type == kind and e.mode == mode and spec.device_of(e) == dev}
    return [n for n in range(1, limit + 1) if n not in used]
