"""One naming scheme for everything a person reads.

Three kinds of thing get named, and each has exactly one shape:

* a **physical control** on a stick   ->  ``Axis 2 · stick fwd/back``
                                           ``Btn 5 · A · left cluster``
                                           ``Hat 1 · Up``
* what **Elite sees** (the vJoy side)   ->  ``Joy_YAxis``  ``Joy_17``  ``Joy_POV1Up``
                                           (``· vJoy 2`` appended when more than one device)
* a **game function**                   ->  ``Frame shift drive (jump)``  raw: HyperSuperCombination
                                           grouped by category: Flight, Navigation, Combat, ...

The app, the chain map, the planner and the calibration prompts all come
through here, so a control is called the same thing everywhere.
"""

from __future__ import annotations

import re
from typing import Dict, Optional, Tuple

# ---------------------------------------------------------------- physical

KIND_WORD = {"axis": "Axis", "button": "Btn", "hat": "Hat"}

#: Fallback axis names for the VelocityOne when the config has no label.
DEFAULT_AXIS = {1: "stick left/right", 2: "stick fwd/back", 3: "stick twist",
                4: "thumb X", 5: "thumb Y", 6: "lever right", 7: "trim wheel", 8: "lever left"}


HALF_WORD = {"Pos": "push +", "Neg": "push −"}


def control(kind: str, number: int, label: str = "", direction: Optional[str] = None,
            half: Optional[str] = None) -> str:
    """``Btn 5 · A · left cluster`` / ``Axis 2 · stick fwd/back`` / ``Hat 1 · Up``
    / ``Axis 5 · thumb Y · push +`` (one end of an axis used as a button)."""
    parts = [f"{KIND_WORD.get(kind, kind.title())} {number}"]
    if label:
        parts.append(label)
    elif kind == "axis" and number in DEFAULT_AXIS:
        parts.append(DEFAULT_AXIS[number])
    if direction:
        parts.append(direction)
    if half:
        parts.append(HALF_WORD.get(half.capitalize(), half))
    return " · ".join(parts)


def control_short(kind: str, number: int) -> str:
    """``Btn 5`` / ``Axis 2`` / ``Hat 1`` - for tight spots."""
    return f"{KIND_WORD.get(kind, kind.title())} {number}"


# ---------------------------------------------------------------- Elite side

VJOY_AXIS_LETTER = {1: "X", 2: "Y", 3: "Z", 4: "Rx", 5: "Ry", 6: "Rz", 7: "Slider", 8: "Dial"}
ELITE_AXIS_KEY = {1: "Joy_XAxis", 2: "Joy_YAxis", 3: "Joy_ZAxis", 4: "Joy_RXAxis",
                  5: "Joy_RYAxis", 6: "Joy_RZAxis", 7: "Joy_UAxis", 8: "Joy_VAxis"}


def sees(kind: str, number: int, direction: Optional[str] = None,
         device: int = 1, devices: int = 1, half: Optional[str] = None) -> str:
    """The name Elite shows for a vJoy input: ``Joy_17``, ``Joy_YAxis``,
    ``Joy_POV1Up``. With more than one vJoy device, ``Joy_17 · vJoy 2``."""
    if kind == "axis":
        key = ELITE_AXIS_KEY.get(number, f"Joy_Axis{number}")
        if half:
            key = ("Pos_" if half.lower().startswith("p") else "Neg_") + key
    elif kind == "hat":
        key = f"Joy_POV{number}{direction or ''}"
    else:
        key = f"Joy_{number}"
    return f"{key} · vJoy {device}" if devices > 1 else key


def vjoy_axis(number: int) -> str:
    """``X · Joy_XAxis`` - for the vJoy output panel."""
    return f"{VJOY_AXIS_LETTER.get(number, number)} · {ELITE_AXIS_KEY.get(number, '')}".rstrip(" ·")


# ---------------------------------------------------------------- functions

#: Friendly names for Elite's functions. Anything missing is humanised from
#: its CamelCase name, so an unknown 4.0 function still reads sensibly.
FRIENDLY: Dict[str, str] = {
    # flight axes
    "RollAxis": "Roll", "PitchAxis": "Pitch", "YawAxis": "Yaw", "ThrottleAxis": "Throttle",
    "RollAxisRaw": "Roll", "PitchAxisRaw": "Pitch", "YawAxisRaw": "Yaw",
    "LateralThrustRaw": "Lateral thrust (left/right)", "VerticalThrustRaw": "Vertical thrust (up/down)",
    "LateralThrust": "Lateral thrust (left/right)", "VerticalThrust": "Vertical thrust (up/down)",
    "AheadThrust": "Forward/back thrust",
    "HeadLookYawAxis": "Headlook yaw", "HeadLookPitchAxisRaw": "Headlook pitch",
    "CamPitchAxis": "Camera pitch", "CamYawAxis": "Camera yaw", "CamZoomAxis": "Camera zoom",
    "CamTranslateXAxis": "Camera move X", "CamTranslateYAxis": "Camera move Y", "CamTranslateZAxis": "Camera move Z",
    # flight buttons
    "ToggleFlightAssist": "Flight assist", "UseBoostJuice": "Boost", "LandingGearToggle": "Landing gear",
    "ToggleCargoScoop": "Cargo scoop", "DisableRotationCorrectToggle": "Rotational correction",
    "ToggleReverseThrottleInput": "Reverse throttle", "YawToRollButton": "Yaw-to-roll (hold)",
    "ToggleButtonUpInput": "Throttle forward-only toggle",
    "SetSpeedZero": "Throttle 0%", "SetSpeed25": "Throttle 25%", "SetSpeed50": "Throttle 50%",
    "SetSpeed75": "Throttle 75%", "SetSpeed100": "Throttle 100%",
    "SetSpeedMinus25": "Throttle −25%", "SetSpeedMinus50": "Throttle −50%",
    "SetSpeedMinus75": "Throttle −75%", "SetSpeedMinus100": "Throttle −100%",
    "ForwardKey": "Throttle up (step)", "BackwardKey": "Throttle down (step)",
    "PitchUpButton": "Pitch up", "PitchDownButton": "Pitch down", "RollLeftButton": "Roll left",
    "RollRightButton": "Roll right", "YawLeftButton": "Yaw left", "YawRightButton": "Yaw right",
    "LeftThrustButton": "Thrust left", "RightThrustButton": "Thrust right", "UpThrustButton": "Thrust up",
    "DownThrustButton": "Thrust down", "ForwardThrustButton": "Thrust forward", "BackwardThrustButton": "Thrust back",
    # navigation
    "HyperSuperCombination": "Frame shift drive (jump)", "Supercruise": "Supercruise", "Hyperspace": "Hyperspace jump",
    "GalaxyMapOpen": "Galaxy map", "SystemMapOpen": "System map",
    # combat
    "PrimaryFire": "Primary fire", "SecondaryFire": "Secondary fire",
    "CycleFireGroupNext": "Next fire group", "CycleFireGroupPrevious": "Previous fire group",
    "DeployHardpointToggle": "Hardpoints", "DeployHeatSink": "Heat sink", "FireChaffLauncher": "Chaff",
    "UseShieldCell": "Shield cell bank", "SelectTarget": "Target ahead", "CycleNextTarget": "Next target",
    "CyclePreviousTarget": "Previous target", "CycleNextHostileTarget": "Next hostile",
    "CyclePreviousHostileTarget": "Previous hostile", "SelectHighestThreat": "Highest threat",
    "CycleNextSubsystem": "Next subsystem", "CyclePreviousSubsystem": "Previous subsystem",
    "SelectTargetsTarget": "Target's target",
    # power
    "IncreaseEnginesPower": "Pips → engines", "IncreaseWeaponsPower": "Pips → weapons",
    "IncreaseSystemsPower": "Pips → systems", "ResetPowerDistribution": "Balance pips",
    # panels / ui
    "UIFocus": "UI focus (hold)", "FocusLeftPanel": "Left panel (navigation)",
    "FocusRightPanel": "Right panel (ship)", "FocusRadarPanel": "Radar panel (role)",
    "FocusCommsPanel": "Comms panel", "QuickCommsPanel": "Quick comms",
    "UI_Up": "Menu up", "UI_Down": "Menu down", "UI_Left": "Menu left", "UI_Right": "Menu right",
    "UI_Select": "Menu select", "UI_Back": "Menu back",
    "CycleNextPanel": "Next panel tab", "CyclePreviousPanel": "Previous panel tab",
    # utility
    "ShipSpotLightToggle": "Lights", "NightVisionToggle": "Night vision",
    "RadarIncreaseRange": "Radar range +", "RadarDecreaseRange": "Radar range −",
    "EjectAllCargo": "Eject all cargo", "MicrophoneMute": "Mic mute", "Pause": "Pause",
    "HeadLookToggle": "Headlook toggle", "HeadLookReset": "Headlook reset",
    "HeadLookYawLeft": "Headlook left", "HeadLookYawRight": "Headlook right",
    "HeadLookPitchUp": "Headlook up", "HeadLookPitchDown": "Headlook down",
    "OculusReset": "VR view reset",
    "ExplorationFSSEnter": "FSS scanner",
    # camera suite
    "CamPitchUp": "Camera pitch up", "CamPitchDown": "Camera pitch down", "CamYawLeft": "Camera yaw left",
    "CamYawRight": "Camera yaw right", "CamZoomIn": "Camera zoom in", "CamZoomOut": "Camera zoom out",
    "CamTranslateForward": "Camera forward", "CamTranslateBackward": "Camera back",
    "CamTranslateLeft": "Camera left", "CamTranslateRight": "Camera right",
    "CamTranslateUp": "Camera up", "CamTranslateDown": "Camera down", "CamTranslateZHold": "Camera Z (hold)",
}

#: (regex on the raw name, category). First match wins; order matters.
_CATEGORY_RULES: Tuple[Tuple[str, str], ...] = (
    (r"^(UI_|UIFocus|Focus\w+Panel|Cycle(Next|Previous)Panel|QuickCommsPanel)", "Panels"),
    (r"^(Cam|FreeCam|Photo)", "Camera"),
    (r"^(HeadLook|Oculus|VR)", "Headlook"),
    (r"^(Increase\w+Power|ResetPowerDistribution)", "Power"),
    (r"(Fire|Hardpoint|HeatSink|Chaff|ShieldCell|Target|Threat|Subsystem|Weapon)", "Combat"),
    (r"^(HyperSuper|Supercruise|Hyperspace|GalaxyMap|SystemMap|SetSpeed|Orbit)", "Navigation"),
    (r"^(Exploration|Explore|FSS|DSS|Sample)", "Exploration"),
    (r"^(Buggy|Drive|SRV)", "SRV"),
    (r"^(Humanoid|OnFoot)", "On foot"),
    (r"^(MultiCrew|Fighter|Order)", "Crew / fighter"),
    (r"^(Mouse|Gunsight|Headlook(Default|Mode)|.*Sensitivity|.*Deadzone)", "Settings"),
    (r"^(Store|Playlist|Mute|Microphone|Pause|Galnet|Friends|Codex|Commander|ShipSpotLight|"
     r"NightVision|Radar|EjectAllCargo)", "Utility"),
    (r"(Axis|Thrust|Pitch|Roll|Yaw|Throttle|Speed|FlightAssist|Boost|LandingGear|CargoScoop|"
     r"Rotation|Reverse|ForwardKey|BackwardKey|ToggleButtonUpInput)", "Flight"),
)

_ACRONYMS = {"Ui": "UI", "Fss": "FSS", "Dss": "DSS", "Srv": "SRV", "Hud": "HUD", "Fsd": "FSD",
             "Vr": "VR", "Cqc": "CQC", "Ai": "AI"}


def humanise(raw: str) -> str:
    """``CycleNextHostileTarget`` -> ``Cycle next hostile target``; keeps acronyms."""
    s = raw.replace("_", " ")
    s = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", s)
    s = re.sub(r"(?<=[A-Z])(?=[A-Z][a-z])", " ", s)
    words = s.split()
    out = []
    for i, w in enumerate(words):
        w2 = _ACRONYMS.get(w.capitalize(), w)
        out.append(w2 if (i == 0 or w2.isupper()) else w2.lower())
    return " ".join(out)


def function(raw: str) -> str:
    """Friendly name. ``_Landing`` variants get a ``(landing)`` suffix."""
    base, suffix = raw, ""
    if raw.endswith("_Landing"):
        base, suffix = raw[: -len("_Landing")], " (landing)"
    return FRIENDLY.get(base, humanise(base)) + suffix


def category(raw: str) -> str:
    base = raw[: -len("_Landing")] if raw.endswith("_Landing") else raw
    for pattern, cat in _CATEGORY_RULES:
        if re.search(pattern, base):
            return cat
    return "Other"


CATEGORY_ORDER = ["Flight", "Navigation", "Combat", "Power", "Panels", "Utility", "Exploration",
                  "Headlook", "Camera", "SRV", "On foot", "Crew / fighter", "Settings", "Other"]


def describe_function(raw: str) -> Dict[str, str]:
    return {"name": raw, "label": function(raw), "category": category(raw)}
