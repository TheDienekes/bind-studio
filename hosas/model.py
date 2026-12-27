"""Core data model for the HOSAS mapping tool.

Everything in the tool is expressed as one of three things:

    PhysicalInput   an axis/button/hat on a real stick, as Gremlin sees it
    VJoyTarget      an axis/button/POV on the single vJoy device
    EliteBinding    a game function bound to a vJoy key, as Elite sees it

The whole point of the tool is that neither config file contains the full
chain, so the join happens on VJoyTarget.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional

# --------------------------------------------------------------------------
# vJoy hard limits. These are not style choices - a vJoy device physically
# cannot expose more than this, so exceeding them is an error, not a warning.
# --------------------------------------------------------------------------

MAX_VJOY_AXES = 8
MAX_VJOY_BUTTONS = 128
MAX_VJOY_POVS = 4

#: Elite reliably reads only the first 32 buttons of a device.
ELITE_BUTTON_LIMIT = 32

#: vJoy axis index -> Gremlin's label for it.
VJOY_AXIS_LABEL = {
    1: "X",
    2: "Y",
    3: "Z",
    4: "Rx",
    5: "Ry",
    6: "Rz",
    7: "Slider",
    8: "Dial",
}

#: vJoy axis index -> the name Elite uses for that axis in a .binds file.
ELITE_AXIS_KEY = {
    1: "Joy_XAxis",
    2: "Joy_YAxis",
    3: "Joy_ZAxis",
    4: "Joy_RXAxis",
    5: "Joy_RYAxis",
    6: "Joy_RZAxis",
    7: "Joy_UAxis",
    8: "Joy_VAxis",
}

#: Reverse of ELITE_AXIS_KEY, lower-cased for tolerant matching.
ELITE_AXIS_INDEX = {v.lower(): k for k, v in ELITE_AXIS_KEY.items()}

POV_DIRECTIONS = ("Up", "Right", "Down", "Left")

INPUT_TYPES = ("axis", "button", "hat")

#: Device names in a .binds file that mean "the vJoy device".
DEFAULT_VJOY_ALIASES = ("vjoy", "vjoy device")

#: Device names that mean "nothing is bound here".
UNBOUND_DEVICES = ("{nodevice}", "")


_POV_RE = re.compile(r"^Joy_POV(\d+)(Up|Down|Left|Right)$", re.IGNORECASE)
_BUTTON_RE = re.compile(r"^Joy_(\d+)$", re.IGNORECASE)
_AXIS_HALF_RE = re.compile(r"^(?:(Pos|Neg)_(Joy_\w+?Axis)|(Joy_\w+?Axis)_(Pos|Neg))$", re.IGNORECASE)


# --------------------------------------------------------------------------
# Physical side
# --------------------------------------------------------------------------


@dataclass(frozen=True, order=True)
class PhysicalInput:
    """One physical control on one real stick, in one Gremlin mode."""

    device_id: str
    input_type: str  # axis | button | hat
    input_id: int
    mode: str = "Default"

    def key(self) -> tuple:
        return (self.device_id, self.input_type, self.input_id, self.mode)

    def short(self, role: str = "") -> str:
        role = role or self.device_id[:8]
        if self.input_type == "axis":
            return f"{role} axis {self.input_id}"
        if self.input_type == "button":
            return f"{role} button {self.input_id}"
        return f"{role} hat {self.input_id}"


# --------------------------------------------------------------------------
# Virtual side
# --------------------------------------------------------------------------


@dataclass(frozen=True, order=True)
class VJoyTarget:
    """One input on the single vJoy device."""

    device_id: int
    input_type: str  # axis | button | hat
    input_id: int

    def key(self) -> tuple:
        return (self.device_id, self.input_type, self.input_id)

    def label(self) -> str:
        if self.input_type == "axis":
            name = VJOY_AXIS_LABEL.get(self.input_id, f"axis{self.input_id}")
            return f"{name} ({self.input_id})"
        if self.input_type == "button":
            return f"Button {self.input_id}"
        return f"POV {self.input_id}"

    def elite_key(
        self, direction: Optional[str] = None, half: Optional[str] = None
    ) -> Optional[str]:
        """The Key= string Elite would use for this vJoy input.

        ``half`` covers Elite's habit of binding one end of an axis as a
        button: Pos_Joy_XAxis is a digital binding (Elite writes the
        Pos_/Neg_ prefix), not an analogue one.
        """
        if self.input_type == "axis":
            base = ELITE_AXIS_KEY.get(self.input_id)
            if base and half:
                return f"{half.capitalize()}_{base}"
            return base
        if self.input_type == "button":
            return f"Joy_{self.input_id}"
        if self.input_type == "hat":
            if direction is None:
                return None
            return f"Joy_POV{self.input_id}{direction.capitalize()}"
        return None


@dataclass(frozen=True)
class ParsedKey:
    """An Elite Key= string decoded back into a vJoy input."""

    input_type: str
    input_id: int
    direction: Optional[str] = None  # hats only
    half: Optional[str] = None  # axis halves used as buttons: Pos / Neg


def parse_elite_key(key: str) -> Optional[ParsedKey]:
    """Decode an Elite Key= string. Returns None for keyboard/mouse/unknown."""
    if not key:
        return None
    key = key.strip()

    m = _POV_RE.match(key)
    if m:
        return ParsedKey("hat", int(m.group(1)), direction=m.group(2).capitalize())

    m = _BUTTON_RE.match(key)
    if m:
        return ParsedKey("button", int(m.group(1)))

    idx = ELITE_AXIS_INDEX.get(key.lower())
    if idx is not None:
        return ParsedKey("axis", idx)

    m = _AXIS_HALF_RE.match(key)
    if m:
        axis, half = (m.group(2), m.group(1)) if m.group(1) else (m.group(3), m.group(4))
        idx = ELITE_AXIS_INDEX.get(axis.lower())
        if idx is not None:
            return ParsedKey("axis", idx, half=half.capitalize())

    return None


# --------------------------------------------------------------------------
# Gremlin side
# --------------------------------------------------------------------------


@dataclass
class GremlinMapping:
    """A physical input routed to a vJoy input by a Gremlin map-to-vjoy action."""

    physical: PhysicalInput
    target: VJoyTarget
    root_action_id: str = ""
    map_action_id: str = ""
    axis_mode: str = "absolute"
    axis_scaling: str = "1.0"
    button_inverted: str = "False"

    def key(self) -> tuple:
        return self.physical.key()


@dataclass
class GremlinProfile:
    version: str = "14"
    path: str = ""
    modes: list = field(default_factory=lambda: ["Default"])
    devices: dict = field(default_factory=dict)  # guid -> name
    mappings: list = field(default_factory=list)  # list[GremlinMapping]
    unmapped: list = field(default_factory=list)  # inputs with no map-to-vjoy
    settings: dict = field(default_factory=dict)
    #: Tags of the profile's top-level children, in file order. Gremlin needs
    #: an exact order and dies unhelpfully without it, so we keep it to check.
    top_level_order: list = field(default_factory=list)
    #: Physical inputs whose root action fans out to several vJoy inputs.
    fan_outs: list = field(default_factory=list)

    def by_target(self) -> dict:
        out: dict = {}
        for m in self.mappings:
            out.setdefault(m.target.key(), []).append(m)
        return out

    def by_physical(self) -> dict:
        """physical key -> list of mappings.

        A list, not a single mapping: one physical input may legitimately
        drive several vJoy inputs, and quietly keeping only the first is how
        mappings disappear.
        """
        out: dict = {}
        for m in self.mappings:
            out.setdefault(m.key(), []).append(m)
        return out

    def vjoy_device_ids(self) -> set:
        return {m.target.device_id for m in self.mappings}


# --------------------------------------------------------------------------
# Elite side
# --------------------------------------------------------------------------


@dataclass
class EliteBinding:
    """One Device/Key pair inside one Elite function element."""

    function: str
    slot: str  # Binding (axis) | Primary | Secondary
    device: str
    key: str
    #: Elite's DeviceIndex: which of several same-named devices. 0 unless
    #: the file says otherwise (two vJoy devices -> 0 and 1).
    device_index: int = 0
    inverted: Optional[bool] = None
    deadzone: Optional[str] = None
    toggle_on: Optional[str] = None
    parsed: Optional[ParsedKey] = None

    @property
    def is_axis(self) -> bool:
        return self.slot == "Binding"

    def describe(self) -> str:
        if self.slot in ("Binding", "Primary"):
            return self.function
        return f"{self.function} ({self.slot})"


@dataclass
class EliteBinds:
    path: str = ""
    preset_name: Optional[str] = None
    major_version: Optional[str] = None
    minor_version: Optional[str] = None
    bindings: list = field(default_factory=list)  # list[EliteBinding]
    functions: list = field(default_factory=list)  # every function element seen
    duplicate_functions: list = field(default_factory=list)
    #: The parsed ElementTree, kept so writes can preserve every element we
    #: do not manage. Elite silently discards a preset that loses elements.
    tree: object = None

    def vjoy_bindings(self, aliases=DEFAULT_VJOY_ALIASES) -> list:
        return [
            b
            for b in self.bindings
            if b.device.strip().lower() in aliases and b.parsed is not None
        ]

    def devices_referenced(self) -> set:
        return {
            b.device.strip()
            for b in self.bindings
            if b.device.strip().lower() not in UNBOUND_DEVICES
        }


# --------------------------------------------------------------------------
# Issues
# --------------------------------------------------------------------------

ERROR = "error"
WARNING = "warning"
INFO = "info"

_SEVERITY_ORDER = {ERROR: 0, WARNING: 1, INFO: 2}


@dataclass
class Issue:
    severity: str
    code: str
    message: str
    detail: str = ""

    def sort_key(self) -> tuple:
        return (_SEVERITY_ORDER.get(self.severity, 9), self.code, self.message)

    def __str__(self) -> str:
        line = f"[{self.severity.upper():7}] {self.code}: {self.message}"
        if self.detail:
            line += f"\n            {self.detail}"
        return line


def worst_severity(issues) -> Optional[str]:
    if not issues:
        return None
    return min((i.severity for i in issues), key=lambda s: _SEVERITY_ORDER.get(s, 9))
