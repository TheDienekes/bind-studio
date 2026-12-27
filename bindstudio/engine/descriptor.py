"""What a controller says about itself.

Every USB game controller carries a *report descriptor*: which bits of its
report are buttons, which are axes, and how far each axis goes. Reading it
gives a complete layout without teaching anything, on any make.

Teaching (engine/layout.py) stays for controllers that describe themselves
badly, and for putting buttons in an order of your own.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

from bindstudio.engine.layout import AxisSpec, ButtonSpec, HatSpec, ReportLayout

GENERIC, SIMULATION, BUTTON = 0x01, 0x02, 0x09
#: usage -> the axis number it gets everywhere in the app (X Y Z Rx Ry Rz Slider Dial)
_AXES = {(GENERIC, 0x30 + i): i + 1 for i in range(8)}
#: controls that have a name of their own instead of a letter -> the axis they would like to be
_SIMULATION = {0xB0: 1, 0xB8: 2, 0xBA: 6, 0xBB: 3, 0xC4: 2, 0xC5: 6, 0xC6: 7, 0xC8: 1}
_HAT = (GENERIC, 0x39)
_MAX_REPORT_BITS = 8 * 1024


@dataclass
class Field:
    report: int
    page: int
    usage: int
    bit: int            # from the start of the report, with byte 0 = the report id
    size: int           # bits
    lo: int
    hi: int
    relative: bool = False


def _signed(raw: bytes) -> int:
    return int.from_bytes(raw, "little", signed=True)


def parse(data: bytes) -> Tuple[List[Field], bool]:
    """(input fields, does the controller number its reports). Constant padding
    is skipped; anything malformed simply ends the list."""
    fields: List[Field] = []
    glob = {"page": 0, "lo": 0, "hi": 0, "size": 0, "count": 0, "report": 0}
    stack: List[dict] = []
    usages: List[Tuple[int, int]] = []
    first: Optional[Tuple[int, int]] = None
    position: Dict[int, int] = {}
    numbered = False
    i = 0
    while i < len(data):
        head = data[i]
        if head == 0xFE:                                   # long item: skip it
            i += 3 + (data[i + 1] if i + 1 < len(data) else 0)
            continue
        n = (0, 1, 2, 4)[head & 3]
        raw = data[i + 1:i + 1 + n]
        if len(raw) < n:
            break
        i += 1 + n
        value, tag, kind = int.from_bytes(raw, "little"), head >> 4, (head >> 2) & 3
        if kind == 1:                                      # global
            if tag == 0:
                glob["page"] = value
            elif tag == 1:
                glob["lo"] = _signed(raw)
            elif tag == 2:
                glob["hi"] = _signed(raw)
            elif tag == 7:
                glob["size"] = value
            elif tag == 8:
                glob["report"], numbered = value & 0xFF, True
            elif tag == 9:
                glob["count"] = value
            elif tag == 10:
                stack.append(dict(glob))
            elif tag == 11 and stack:
                glob = stack.pop()
        elif kind == 2:                                    # local
            use = (value >> 16, value & 0xFFFF) if n == 4 else (glob["page"], value)
            if tag == 0:
                usages.append(use)
            elif tag == 1:
                first = use
            elif tag == 2 and first is not None:
                usages += [(first[0], u) for u in range(first[1], min(use[1], first[1] + 1023) + 1)]
                first = None
        elif kind == 0:                                    # main
            if tag == 8:                                   # input
                size, count, report = glob["size"], glob["count"], glob["report"]
                start = position.get(report, 8)
                if size * count > _MAX_REPORT_BITS:
                    break
                position[report] = start + size * count
                if not value & 1 and value & 2 and usages and size:      # data, one field per control
                    lo, hi = glob["lo"], glob["hi"]
                    if hi < lo:                            # 0..65535 written as 0..-1
                        lo, hi = 0, (1 << min(size, 64)) - 1
                    for k, (page, usage) in enumerate(usages[:count]):       # more bits than names: padding
                        fields.append(Field(report, page, usage, start + k * size, size, lo, hi, bool(value & 4)))
            usages, first = [], None
    return fields, numbered


def _is_control(f: Field) -> bool:
    return (f.page, f.usage) in _AXES or (f.page, f.usage) == _HAT or f.page == BUTTON or (f.page == SIMULATION and f.usage in _SIMULATION)


def main_report(fields: List[Field]) -> int:
    """The report the controls are in, for controllers that send several kinds."""
    count: Dict[int, int] = {}
    for f in fields:
        if _is_control(f):
            count[f.report] = count.get(f.report, 0) + 1
    return max(count, key=lambda r: count[r]) if count else 0


def layout_from(data: bytes, name: str = "from the controller") -> Optional[ReportLayout]:
    """A complete layout, or None when there is nothing usable in there.

    Buttons keep the number the controller gives them, which is the number
    Windows, games and other people's button maps use."""
    fields, _ = parse(bytes(data))
    report = main_report(fields)
    out = ReportLayout(name)
    later: List[Field] = []
    end = 8
    for f in fields:
        if f.report != report:
            continue
        end = max(end, f.bit + f.size)
        if f.page == BUTTON and f.size == 1:
            out.buttons.setdefault(f.usage, ButtonSpec(byte=f.bit // 8, bit=f.bit % 8))
        elif (f.page, f.usage) == _HAT and f.bit % 8 + f.size <= 8:
            steps = f.hi - f.lo + 1
            if steps in (4, 8):
                out.hats[len(out.hats) + 1] = HatSpec(byte=f.bit // 8, shift=f.bit % 8, mask=(1 << f.size) - 1,
                                                      neutral=0 if f.lo > 0 else (1 << f.size) - 1,
                                                      values={f.lo + k: k * (8 // steps) for k in range(steps)})
        elif not f.relative and 2 <= f.size <= 32 and f.hi > f.lo:
            slot = _AXES.get((f.page, f.usage))
            if slot and slot not in out.axes:
                out.axes[slot] = _axis(f)
            elif slot or (f.page == SIMULATION and f.usage in _SIMULATION):
                later.append(f)
    for f in later:                                        # a second slider, a rudder: the nearest free place
        want = _SIMULATION.get(f.usage, 7) if f.page == SIMULATION else 7
        free = [n for n in [want, 7, 8, 3, 6, 4, 5, 1, 2] if n not in out.axes]
        if free:
            out.axes[free[0]] = _axis(f)
    out.buttons = {n: b for n, b in sorted(out.buttons.items()) if n > 0}
    out.axes = dict(sorted(out.axes.items()))
    out.report_len = (end + 7) // 8
    return out if out.axes or out.buttons else None


def _axis(f: Field) -> AxisSpec:
    spec = AxisSpec(offset=f.bit // 8, size=(f.bit % 8 + f.size + 7) // 8, lo=f.lo, hi=f.hi, signed=f.lo < 0)
    if f.bit % 8 or f.size % 8 or f.size == 24:
        spec.shift, spec.bits = f.bit % 8, f.size
    return spec
