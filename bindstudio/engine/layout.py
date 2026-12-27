"""Where each control lives inside a stick's raw HID report.

We do not parse the HID report descriptor. Instead the layout is *learned*
from a short calibration: move an axis end to end, press a button, push the
hat each way, and the bytes that moved tell us where things are. That also
calibrates axis range for free, and it works for any stick, not just this one.

The VelocityOne reports 51 bytes with report ID 0x01 and 16-bit little-endian
axes (spikes/identify_sticks.py) - the learner is written for that shape but
also handles 8-bit axes.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field, asdict
from hosas.files import replacing

from typing import Dict, List, Optional

HAT_DIRECTIONS = ["Up", "UpRight", "Right", "DownRight", "Down", "DownLeft", "Left", "UpLeft"]


@dataclass
class AxisSpec:
    offset: int
    size: int = 2          # bytes
    lo: int = 0            # raw at one end
    hi: int = 65535        # raw at the other end
    signed: bool = False
    #: An endless encoder (trim wheel): no ends, the raw value wraps around.
    #: Position is meaningless; the *change* between reports is the signal.
    endless: bool = False
    #: True when the physical "forward / up / right" end is the LOW raw value
    #: (the usual HID convention for Y). Applied so that + always means the
    #: direction the calibration asked for first.
    invert: bool = False
    #: Axes that do not fill whole bytes (10 bits on a Saitek X52): where the
    #: value starts inside the first byte, and how many bits it has. 0 = whole bytes.
    shift: int = 0
    bits: int = 0

    @property
    def modulus(self) -> int:
        return 1 << (self.bits or 8 * self.size)

    def raw(self, report: bytes) -> int:
        word = report[self.offset:self.offset + self.size]
        if not self.bits:
            return int.from_bytes(word, "little", signed=self.signed)
        v = (int.from_bytes(word, "little") >> self.shift) & ((1 << self.bits) - 1)
        return v - (1 << self.bits) if self.signed and v >> (self.bits - 1) else v

    def value(self, report: bytes) -> float:
        """-1.0 .. 1.0 across the learned range (endless: across one turn)."""
        if self.endless:
            v = self.raw(report) / self.modulus * 2.0 - 1.0
        else:
            span = self.hi - self.lo
            if span == 0:
                return 0.0
            v = max(-1.0, min(1.0, (self.raw(report) - self.lo) / span * 2.0 - 1.0))
        return -v if self.invert else v

    def delta(self, raw_now: int, raw_before: int) -> float:
        """Signed movement between two reports as a fraction of a full wrap,
        taking the short way round so a wrap is not seen as a huge jump."""
        d = (raw_now - raw_before) % self.modulus
        if d > self.modulus // 2:
            d -= self.modulus
        d = d / self.modulus
        return -d if self.invert else d


@dataclass
class ButtonSpec:
    byte: int
    bit: int

    def pressed(self, report: bytes) -> bool:
        return bool((report[self.byte] >> self.bit) & 1)


@dataclass
class HatSpec:
    byte: int
    shift: int = 0
    mask: int = 0x0F
    neutral: int = 0x0F
    values: Dict[int, int] = field(default_factory=dict)  # raw nibble -> 0..7

    def direction(self, report: bytes) -> Optional[int]:
        v = (report[self.byte] >> self.shift) & self.mask
        if v == self.neutral:
            return None
        return self.values.get(v)


@dataclass
class Decoded:
    axes: Dict[int, float] = field(default_factory=dict)
    buttons: Dict[int, bool] = field(default_factory=dict)
    hats: Dict[int, Optional[int]] = field(default_factory=dict)
    raws: Dict[int, int] = field(default_factory=dict)      # raw axis words, for deltas


class ReportLayout:
    def __init__(self, name: str = "unnamed", report_len: int = 0):
        self.name = name
        self.report_len = report_len
        self.axes: Dict[int, AxisSpec] = {}
        self.buttons: Dict[int, ButtonSpec] = {}
        self.hats: Dict[int, HatSpec] = {}

    # ------------------------------------------------------------ decode

    def decode(self, report: bytes) -> Decoded:
        out = Decoded()
        if not report:
            return out
        n = len(report)
        for k, spec in self.axes.items():
            if spec.offset + spec.size <= n:
                out.axes[k] = spec.value(report)
                out.raws[k] = spec.raw(report)
        for k, spec in self.buttons.items():
            if spec.byte < n:
                out.buttons[k] = spec.pressed(report)
        for k, spec in self.hats.items():
            if spec.byte < n:
                out.hats[k] = spec.direction(report)
        return out

    def complete(self, axes: int, buttons: int, hats: int) -> bool:
        return (len(self.axes) >= axes and len(self.buttons) >= buttons
                and len(self.hats) >= hats)

    # ------------------------------------------------------------ persist

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "report_len": self.report_len,
            "axes": {str(k): {a: b for a, b in asdict(v).items() if b or a not in ("shift", "bits")}
                     for k, v in self.axes.items()},
            "buttons": {str(k): asdict(v) for k, v in self.buttons.items()},
            "hats": {str(k): {**asdict(v), "values": {str(a): b for a, b in v.values.items()}}
                     for k, v in self.hats.items()},
        }

    @classmethod
    def from_dict(cls, data: dict) -> "ReportLayout":
        lay = cls(data.get("name", "unnamed"), int(data.get("report_len", 0)))
        for k, v in data.get("axes", {}).items():
            lay.axes[int(k)] = AxisSpec(**v)
        for k, v in data.get("buttons", {}).items():
            lay.buttons[int(k)] = ButtonSpec(**v)
        for k, v in data.get("hats", {}).items():
            v = dict(v)
            v["values"] = {int(a): int(b) for a, b in v.get("values", {}).items()}
            lay.hats[int(k)] = HatSpec(**v)
        return lay

    def save(self, path: str) -> str:
        with replacing(path) as handle:
            json.dump(self.to_dict(), handle, indent=2)
        return path

    @classmethod
    def load(cls, path: str) -> "ReportLayout":
        with open(path, "r", encoding="utf-8") as handle:
            return cls.from_dict(json.load(handle))


# --------------------------------------------------------------------------
# Learning
# --------------------------------------------------------------------------


def _words(report: bytes, offset: int, size: int) -> int:
    return int.from_bytes(report[offset:offset + size], "little")


def _sign_change_ratio(values: List[int]) -> float:
    """How often a sequence reverses direction. A real axis sweep is ~0; a
    word straddling two bytes goes sawtooth and scores high."""
    diffs = [b - a for a, b in zip(values, values[1:]) if b != a]
    if len(diffs) < 2:
        return 0.0
    changes = sum(1 for a, b in zip(diffs, diffs[1:]) if (a > 0) != (b > 0))
    return changes / (len(diffs) - 1)


def _wraps(vals: List[int], modulus: int) -> int:
    """How many times the sequence jumped more than half the range in one
    step - the signature of an endless encoder rolling over."""
    return sum(1 for a, b in zip(vals, vals[1:]) if abs(b - a) > modulus // 2)


def learn_axis(sweep: List[bytes], exclude_bytes=frozenset(),
               min_span_16: int = 4000, min_span_8: int = 60) -> Optional[AxisSpec]:
    """From a slow end-to-end sweep, find the word that moved most and
    monotonically. Returns the spec with lo/hi set to the observed extremes.

    If the word rolled over during the sweep (a jump of more than half its
    range in one report) the control is an endless encoder: the spec is
    marked ``endless`` and its range is the whole word.
    """
    if len(sweep) < 4:
        return None
    n = min(len(r) for r in sweep)
    best = None
    for size, min_span in ((2, min_span_16), (1, min_span_8)):
        modulus = 1 << (8 * size)
        for offset in range(1, n - size + 1):  # byte 0 is the report ID
            if any((offset + i) in exclude_bytes for i in range(size)):
                continue
            vals = [_words(r, offset, size) for r in sweep]
            span = max(vals) - min(vals)
            if span < min_span:
                continue
            wraps = _wraps(vals, modulus)
            if wraps:
                # Candidate endless encoder. Two things must hold:
                #  - unwrapped, it moves one way (a hand scrolling a wheel);
                #  - each step is a small fraction of a turn. The word that
                #    straddles a real axis also "wraps" every step, but by
                #    nearly half a turn each time - that is the tell.
                deltas, unwrapped, acc = [], [vals[0]], vals[0]
                for a, b in zip(vals, vals[1:]):
                    d = (b - a) % modulus
                    if d > modulus // 2:
                        d -= modulus
                    deltas.append(abs(d))
                    acc += d
                    unwrapped.append(acc)
                if _sign_change_ratio(unwrapped) > 0.25:
                    continue
                if sorted(deltas)[len(deltas) // 2] > modulus // 8:
                    continue
                # Ranked below any genuine absolute axis of the same width.
                score = (modulus // 2) * (2 if size == 2 else 1)
                spec = AxisSpec(offset=offset, size=size, lo=0, hi=modulus - 1, endless=True)
            else:
                if _sign_change_ratio(vals) > 0.25:
                    continue
                score = span * (2 if size == 2 else 1)
                spec = AxisSpec(offset=offset, size=size, lo=min(vals), hi=max(vals))
            if best is None or score > best[0]:
                best = (score, spec, vals)
        if best is not None:
            break  # a good 16-bit hit beats looking for 8-bit ones
    if best is None:
        return None
    spec, vals = best[1], best[2]
    spec.invert = _first_direction_is_low(vals, spec)
    return spec


def _first_direction_is_low(vals: List[int], spec: AxisSpec) -> bool:
    """The wizard asks for forward/up/right FIRST. If the raw value went DOWN
    first, that direction is the low end and the axis needs inverting so that
    it reads as +."""
    if spec.endless:
        # Direction of the first sustained movement, wrap-aware.
        acc = 0
        for a, b in zip(vals, vals[1:]):
            d = (b - a) % spec.modulus
            if d > spec.modulus // 2:
                d -= spec.modulus
            acc += d
            if abs(acc) > spec.modulus // 64:
                return acc < 0
        return False
    start = vals[0]
    span = max(1, spec.hi - spec.lo)
    for v in vals[1:]:
        if abs(v - start) > span * 0.25:      # first clear excursion
            return v < start
    return False


def learn_button(baseline: List[bytes], pressed: List[bytes],
                 exclude_bytes=frozenset()) -> Optional[ButtonSpec]:
    """The one bit that is set in every pressed sample and clear at rest
    (or the reverse), outside any byte already claimed by an axis."""
    if not baseline or not pressed:
        return None
    n = min(min(len(r) for r in baseline), min(len(r) for r in pressed))
    candidates = []
    for byte in range(1, n):
        if byte in exclude_bytes:
            continue
        for bit in range(8):
            rest = {(r[byte] >> bit) & 1 for r in baseline}
            if len(rest) != 1:
                continue
            rest_bit = next(iter(rest))
            # Majority, not unanimity: the pressed window may start a few
            # frames before the finger lands, or catch a contact bounce.
            flipped = sum(1 for r in pressed if ((r[byte] >> bit) & 1) != rest_bit)
            if flipped >= 0.6 * len(pressed):
                candidates.append(ButtonSpec(byte=byte, bit=bit))
    if len(candidates) == 1:
        return candidates[0]
    if len(candidates) > 1:
        # Prefer a bit that is 0 at rest and 1 when pressed.
        for c in candidates:
            if all(((r[c.byte] >> c.bit) & 1) == 0 for r in baseline):
                return c
        return candidates[0]
    return None


def learn_button_field(baseline: List[bytes], first: List[bytes], check: List[bytes],
                       first_number: int = 1, check_number: int = 8, count: int = 24,
                       exclude_bytes=frozenset()) -> Optional[Dict[int, ButtonSpec]]:
    """Two presses instead of twenty-four.

    HID joysticks report buttons as one contiguous bitfield in button order,
    which is also how DirectInput (and so Gremlin) numbers them. So one known
    button fixes the start of the field, a second known button verifies the
    spacing, and every other button's position follows. Returns None if the
    check button does not land where a contiguous field says it should.
    """
    a = learn_button(baseline, first, exclude_bytes)
    b = learn_button(baseline, check, exclude_bytes)
    if a is None or b is None:
        return None
    pos_a = a.byte * 8 + a.bit
    pos_b = b.byte * 8 + b.bit
    if pos_b - pos_a != check_number - first_number:
        return None
    start = pos_a - (first_number - 1)
    if start < 8:  # would put button 1 inside the report ID byte
        return None
    return {n: ButtonSpec(byte=(start + n - 1) // 8, bit=(start + n - 1) % 8)
            for n in range(1, count + 1)}


def _mode(values: List[int]) -> Optional[int]:
    """Most common value. A hat held 'Up' that brushed 'UpRight' for a few
    reports still reads as Up."""
    if not values:
        return None
    counts: Dict[int, int] = {}
    for v in values:
        counts[v] = counts.get(v, 0) + 1
    return max(counts.items(), key=lambda kv: kv[1])[0]


def learn_button_field_from_taps(baseline: List[bytes], samples: List[bytes], count: int,
                                 exclude_bytes=frozenset()) -> Optional[Dict[int, ButtonSpec]]:
    """Tap every button once, any order, and the field falls out.

    HID reports pack buttons as one contiguous bitfield in button order - the
    order DirectInput and Gremlin number them by. So the lowest bit that ever
    flipped is button 1 and the rest follow. This needs no button names, which
    matters: the VelocityOne renumbers its base clusters with its orientation
    setting, so "the A button in the left cluster" is 1 on one stick and 5 on
    the other.
    """
    if not baseline or not samples:
        return None
    rest = baseline[-1]
    n = min(len(rest), min(len(r) for r in samples))
    flipped = set()
    for r in samples:
        for byte in range(1, n):
            if byte in exclude_bytes:
                continue
            diff = r[byte] ^ rest[byte]
            if diff:
                for bit in range(8):
                    if diff & (1 << bit):
                        flipped.add(byte * 8 + bit)
    if not flipped:
        return None
    lo, hi = min(flipped), max(flipped)
    if hi - lo + 1 > count:
        return None                   # noise outside one field - refuse to guess
    if len(flipped) < max(2, count // 3):
        return None                   # too few taps to trust the low end
    # Button fields start on a byte boundary in practice. If the lowest tap
    # is mid-byte, button 1 was simply never tapped: back up to bit 0.
    start = lo - (lo % 8)
    if hi - start + 1 > count:
        start = lo                    # would overrun - trust the taps instead
    return {k: ButtonSpec(byte=(start + k - 1) // 8, bit=(start + k - 1) % 8)
            for k in range(1, count + 1)}


def learn_buttons_by_tap_order(baseline: List[bytes], samples: List[bytes], count: int,
                               exclude_bytes=frozenset()) -> Optional[Dict[int, ButtonSpec]]:
    """The order you tap IS the numbering: first new bit seen -> button 1, and
    so on. This is what makes the numbers match the legend printed on the
    stick, whatever the firmware's orientation setting does to the report.

    Bits that never got tapped take the remaining numbers in report order, so
    a shortened session still leaves every button reachable.
    """
    if not baseline or not samples:
        return None
    rest = baseline[-1]
    n = min(len(rest), min(len(r) for r in samples))
    order: List[int] = []
    seen = set()
    for r in samples:
        for byte in range(1, n):
            if byte in exclude_bytes:
                continue
            diff = r[byte] ^ rest[byte]
            if not diff:
                continue
            for bit in range(8):
                if diff & (1 << bit):
                    key = byte * 8 + bit
                    if key not in seen:
                        seen.add(key)
                        order.append(key)
    if not order:
        return None
    lo, hi = min(order), max(order)
    if hi - lo + 1 > count:
        return None                   # noise outside one field - refuse to guess
    # Untapped bits inside the same field fill the leftover numbers.
    start = lo - (lo % 8)
    if hi - start + 1 > count:
        start = lo
    field_bits = [b for b in range(start, start + count) if b not in seen]
    order = order[:count] + field_bits[:max(0, count - len(order))]
    return {k: ButtonSpec(byte=b // 8, bit=b % 8) for k, b in enumerate(order, start=1)}


def learn_hat(baseline: List[bytes], per_direction: Dict[str, List[bytes]],
              exclude_bytes=frozenset(), diagnostics: Optional[List[str]] = None) -> Optional[HatSpec]:
    """per_direction maps 'Up'/'Right'/'Down'/'Left' -> samples while held.

    Finds the byte that takes a distinct value for each direction. Uses the
    most common value per hold, so a brushed diagonal does not spoil it. Also
    understands hats reported as one bit per direction.
    """
    if not baseline or len(per_direction) < 4:
        return None
    n = min(len(r) for r in baseline)
    rest_mode = [_mode([r[b] for r in baseline]) for b in range(n)]
    dirs = ("Up", "Right", "Down", "Left")

    best = None
    for byte in range(1, n):
        if byte in exclude_bytes:
            continue
        rest = rest_mode[byte]
        held = {}
        for name in dirs:
            vals = [r[byte] for r in per_direction.get(name, []) if byte < len(r)]
            m = _mode(vals)
            if m is None:
                held = None
                break
            held[name] = m
        if not held:
            continue
        distinct = set(held.values())
        if len(distinct) != 4 or rest in distinct:
            if diagnostics is not None and any(v != rest for v in held.values()):
                diagnostics.append(f"byte {byte}: rest {rest:02x}, held " +
                                   " ".join(f"{k[0]}={v:02x}" for k, v in held.items()))
            continue
        # How much of the byte moves? Prefer the byte whose change is confined
        # to one nibble (a classic hat) but accept a whole-byte hat too.
        diff = 0
        for v in held.values():
            diff |= v ^ rest
        if diff & 0x0F and not diff & 0xF0:
            shift, mask = 0, 0x0F
        elif diff & 0xF0 and not diff & 0x0F:
            shift, mask = 4, 0x0F
        else:
            shift, mask = 0, 0xFF
        nib = lambda v: (v >> shift) & mask
        values = {nib(held["Up"]): 0, nib(held["Right"]): 2,
                  nib(held["Down"]): 4, nib(held["Left"]): 6}
        up, right, down, left = (nib(held[k]) for k in dirs)
        span = mask + 1
        if (right - up) % span == 2 and (down - right) % span == 2 and (left - down) % span == 2:
            for d in (1, 3, 5, 7):           # 8-way: diagonals sit between the cardinals
                values[(up + d) % span] = d
        elif all(v and (v & (v - 1)) == 0 for v in (up, right, down, left)):
            for a, b, d in ((up, right, 1), (right, down, 3), (down, left, 5), (left, up, 7)):
                values[a | b] = d            # one bit per direction: diagonals are two bits
        spec = HatSpec(byte=byte, shift=shift, mask=mask, neutral=nib(rest), values=values)
        score = 2 if mask == 0x0F else 1
        if best is None or score > best[0]:
            best = (score, spec)
    return best[1] if best else None


# --------------------------------------------------------------------------
# Calibration steps - the wizard walks these in order
# --------------------------------------------------------------------------


#: Which way to push FIRST so that + means what a pilot expects.
AXIS_FIRST = {1: "RIGHT", 2: "FORWARD (away from you)", 3: "CLOCKWISE", 4: "RIGHT",
              5: "UP (away from you)", 6: "FORWARD", 7: "UP", 8: "FORWARD"}


def axis_prompt(number: int, name: str) -> str:
    first = AXIS_FIRST.get(number, "one way")
    return (f"Move {name}: {first} first, all the way, then all the way the other way, "
            f"then back to centre, then continue. The first direction becomes +. "
            f"(A wheel with no ends: scroll it steadily {first.split()[0].lower()} for two seconds.)")


def calibration_steps(axes: int = 8, buttons: int = 24, hats: int = 1,
                      axis_names: Optional[Dict[int, str]] = None,
                      button_names: Optional[Dict[int, str]] = None,
                      known_buttons=(1, 8)):
    """The wizard's script. Buttons are learned from two known presses (see
    learn_button_field); per-button steps are only added if that fails."""
    axis_names = axis_names or {}
    button_names = button_names or {}
    steps = [{"kind": "rest", "id": 0,
              "prompt": "Hands off the stick. Let every control settle, then continue."}]
    for i in range(1, axes + 1):
        nm = axis_names.get(i, f"axis {i}")
        steps.append({"kind": "axis", "id": i, "prompt": axis_prompt(i, nm)})
    for i in range(1, hats + 1):
        for d in ("Up", "Right", "Down", "Left"):
            steps.append({"kind": "hat", "id": i, "direction": d,
                          "prompt": f"Hold hat {i} {d.upper()}, then continue."})
    if buttons <= 0:
        return steps
    steps.append({"kind": "button-all", "id": 0, "count": buttons,
                  "prompt": f"Tap the buttons ONE AT A TIME in the order you want them numbered: "
                            f"the first you tap becomes button 1, the next button 2, and so on. "
                            f"Follow the numbers printed on the stick's legend and they will match "
                            f"it on both sticks, whatever the orientation setting does. A repeat tap "
                            f"is ignored. It finishes itself after {buttons}; click Continue early "
                            f"if some do not exist (the rest are numbered in report order)."})
    return steps


def relearn_steps(kind: str, number: int, axis_names: Optional[Dict[int, str]] = None,
                  buttons: int = 24, button_names: Optional[Dict[int, str]] = None):
    """A mini wizard for one control: rest, then just that control."""
    axis_names = axis_names or {}
    button_names = button_names or {}
    steps = [{"kind": "rest", "id": 0,
              "prompt": "Hands off the stick. Let every control settle, then continue."}]
    if kind == "axis":
        nm = axis_names.get(number, f"axis {number}")
        steps.append({"kind": "axis", "id": number, "prompt": axis_prompt(number, nm)})
    elif kind == "hat":
        for d in ("Up", "Right", "Down", "Left"):
            steps.append({"kind": "hat", "id": number, "direction": d,
                          "prompt": f"Hold hat {number} {d.upper()} squarely, then continue."})
    elif kind == "button":
        steps += calibration_steps(axes=0, buttons=buttons, hats=0)[1:]
    return steps


def per_button_steps(buttons: int, button_names: Optional[Dict[int, str]] = None):
    button_names = button_names or {}
    return [{"kind": "button", "id": i,
             "prompt": f"Hold {button_names.get(i, f'button {i}')}, then continue. "
                       f"(Skip if you cannot find button {i}.)"}
            for i in range(1, buttons + 1)]


#: How many of the most recent samples count as "what you are holding now".
#: At ~250 reports/s this is a quarter of a second - long enough to be
#: steady, short enough that the frames spent reading the prompt do not
#: drown it out.
TAIL = 60

#: Steps that capture themselves the moment a press is held steady.
AUTO_KINDS = ("button", "button-first", "button-check", "hat")
#: Steps that keep collecting and finish when they have seen enough.
COLLECT_KINDS = ("button-all",)


class Calibrator:
    """Feeds samples for the current step, learns on advance.

    Button and hat steps auto-capture: feed() watches the tail of the
    samples and, once a press is held steady and differs from rest, records
    it and advances by itself. It then waits for everything to be released
    before arming the next step, so one long press cannot satisfy two steps.
    """

    def __init__(self, layout: ReportLayout, steps):
        self.layout = layout
        self.steps = list(steps)
        self.index = 0
        self.samples: List[bytes] = []
        self.baseline: List[bytes] = []
        self._hat_samples: Dict[int, Dict[str, List[bytes]]] = {}
        self._first_button = (None, None)
        self.log: List[str] = []
        self.armed = True          # False = waiting for release after an auto-capture
        self.last_auto: Optional[str] = None
        self.progress = ""

    @property
    def done(self) -> bool:
        return self.index >= len(self.steps)

    @property
    def current(self):
        return None if self.done else self.steps[self.index]

    def feed(self, report: Optional[bytes]) -> None:
        if not report:
            return
        self.samples.append(bytes(report))
        if self.layout.report_len == 0:
            self.layout.report_len = len(report)
        step = self.current
        if step is None or not self.baseline:
            return
        if step["kind"] in COLLECT_KINDS:
            if len(self.samples) % 25 == 0:
                seen = self._flipped_bits(self.samples)
                self.progress = f"{len(seen)} of {step['count']} buttons seen"
                if len(seen) >= step["count"]:
                    self.last_auto = self.advance()
            return
        if step["kind"] not in AUTO_KINDS:
            return
        if len(self.samples) < TAIL or len(self.samples) % 10:
            return
        tail = self.samples[-TAIL:]
        if not self.armed:
            # Everything back to rest (outside axis bytes)? Then arm.
            if self._at_rest(tail):
                self.armed = True
            return
        if self._held_steady(tail):
            self.samples = tail
            self.last_auto = self.advance()
            self.armed = False

    def _flipped_bits(self, samples: List[bytes]) -> set:
        claimed = self._claimed()
        rest = self.baseline[-1]
        n = min(len(rest), min(len(r) for r in samples)) if samples else 0
        out = set()
        for r in samples:
            for byte in range(1, n):
                if byte in claimed:
                    continue
                diff = r[byte] ^ rest[byte]
                for bit in range(8):
                    if diff & (1 << bit):
                        out.add(byte * 8 + bit)
        return out

    def _at_rest(self, tail: List[bytes]) -> bool:
        claimed = self._claimed()
        n = min(min(len(r) for r in tail), min(len(r) for r in self.baseline))
        rest = self.baseline[-1]
        for r in tail:
            for byte in range(1, n):
                if byte not in claimed and r[byte] != rest[byte]:
                    return False
        return True

    def _held_steady(self, tail: List[bytes]) -> bool:
        """Some non-axis byte is constant across the tail and differs from rest."""
        claimed = self._claimed()
        n = min(min(len(r) for r in tail), min(len(r) for r in self.baseline))
        rest = self.baseline[-1]
        for byte in range(1, n):
            if byte in claimed:
                continue
            vals = {r[byte] for r in tail}
            if len(vals) == 1 and next(iter(vals)) != rest[byte]:
                return True
        return False

    def _claimed(self) -> frozenset:
        claimed = set()
        for a in self.layout.axes.values():
            claimed.update(range(a.offset, a.offset + a.size))
        for h in self.layout.hats.values():
            claimed.add(h.byte)
        return frozenset(claimed)

    def advance(self, skip: bool = False) -> Optional[str]:
        """Learn from the samples gathered for the current step; move on.
        Returns a human-readable result line."""
        step = self.current
        if step is None:
            return None
        result = "skipped" if skip else "no change detected - try again or skip"
        samples, self.samples = self.samples, []
        if step["kind"] in AUTO_KINDS and len(samples) > TAIL:
            samples = samples[-TAIL:]   # what was held at the moment of capture

        if skip:
            pass
        elif step["kind"] == "rest":
            self.baseline = samples[-20:] if samples else []
            result = f"rest captured ({len(self.baseline)} samples)"
        elif step["kind"] == "axis":
            spec = learn_axis(samples, exclude_bytes=self._claimed())
            if spec:
                self.layout.axes[step["id"]] = spec
                result = (f"axis {step['id']} at byte {spec.offset} ({spec.size*8}-bit), "
                          + ("ENDLESS encoder - it rolled over during the sweep; it will drive its "
                             "vJoy axis by movement, not position" if spec.endless
                             else f"range {spec.lo}-{spec.hi}")
                          + (", inverted so the first direction reads +" if spec.invert else ""))
        elif step["kind"] == "button":
            spec = learn_button(self.baseline, samples, exclude_bytes=self._claimed())
            if spec:
                self.layout.buttons[step["id"]] = spec
                result = f"button {step['id']} at byte {spec.byte} bit {spec.bit}"
        elif step["kind"] == "button-all":
            field = learn_buttons_by_tap_order(self.baseline, samples, step["count"],
                                               exclude_bytes=self._claimed())
            if field:
                self.layout.buttons.update(field)
                seen = len(self._flipped_bits(samples))
                b1 = field[1]
                result = (f"{step['count']} buttons numbered from {seen} taps in the order you "
                          f"tapped them (button 1 = byte {b1.byte} bit {b1.bit})"
                          + (f"; {step['count'] - seen} untapped ones took the leftover numbers"
                             if seen < step['count'] else ""))
            else:
                self.steps[self.index + 1:self.index + 1] = per_button_steps(step["count"])
                result = ("could not place the button field from those taps - asking for "
                          "them one by one")
                skip = True
        elif step["kind"] == "button-first":
            spec = learn_button(self.baseline, samples, exclude_bytes=self._claimed())
            if spec:
                self._first_button = (step["id"], samples)
                result = f"button {step['id']} at byte {spec.byte} bit {spec.bit}"
        elif step["kind"] == "button-check":
            first_id, first_samples = getattr(self, "_first_button", (None, None))
            field = None
            if first_samples:
                field = learn_button_field(
                    self.baseline, first_samples, samples,
                    first_number=first_id, check_number=step["id"], count=step["count"],
                    exclude_bytes=self._claimed())
            if field:
                self.layout.buttons.update(field)
                b1 = field[1]
                result = (f"all {step['count']} buttons placed: contiguous field from byte {b1.byte} "
                          f"bit {b1.bit}, verified with button {step['id']}")
            else:
                # Not contiguous, or the check press was not seen. Ask one by one.
                self.steps[self.index + 1:self.index + 1] = per_button_steps(step["count"])
                result = (f"button {step['id']} did not land where a contiguous field predicts — "
                          "falling back to one press per button")
                skip = True  # move on regardless
        elif step["kind"] == "hat":
            bucket = self._hat_samples.setdefault(step["id"], {})
            bucket[step["direction"]] = samples
            result = f"hat {step['id']} {step['direction']} captured"
            if len(bucket) == 4:
                diag: List[str] = []
                spec = learn_hat(self.baseline, bucket, exclude_bytes=self._claimed(), diagnostics=diag)
                if spec:
                    self.layout.hats[step["id"]] = spec
                    result = (f"hat {step['id']} at byte {spec.byte} "
                              f"({'nibble' if spec.mask == 0x0F else 'byte'}, shift {spec.shift}, "
                              f"{len(spec.values)} positions)")
                else:
                    result = (f"hat {step['id']}: could not find it. Bytes that moved: "
                              + ("; ".join(diag[:4]) if diag else "none") +
                              " - relearn the hat and hold each direction squarely")

        if not skip and result.startswith("no change"):
            return result  # stay on this step
        self.log.append(f"{step['kind']} {step['id']}: {result}")
        self.index += 1
        return result
