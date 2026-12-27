"""Star Citizen: read which stick button does what. Reading only - Bind Studio
never writes to the game's files.

The game keeps the binds you changed in ``actionmaps.xml``. Binds that are still
on the game's own default are NOT in that file (they live inside the game's
packed data), so a control without a name here may still do something in-game.
The user can give any control their own name (see overlay.py).

    <action name="v_afterburner"><rebind input="js2_button13"/></action>

``js2`` is the second joystick the game sees; ``button13`` is the number the
virtual controller sends, which is what ties a line to a real control.
"""

from __future__ import annotations

import os
import re
import string
import xml.etree.ElementTree as ET
from typing import Dict, List, Optional

REL_PATH = os.path.join("user", "client", "0", "Profiles", "default", "actionmaps.xml")

#: action -> short name, as written on the overlay. Anything missing is made
#: readable from its raw name by ``friendly``.
NAMES: Dict[str, str] = {
    # flight
    "v_pitch": "Pitch", "v_yaw": "Yaw", "v_roll": "Roll",
    "v_strafe_lateral": "Strafe", "v_strafe_vertical": "Up/down", "v_strafe_longitudinal": "Throttle",
    "v_strafe_up": "Strafe up", "v_strafe_down": "Strafe down", "v_strafe_left": "Strafe left",
    "v_strafe_right": "Strafe right", "v_strafe_forward": "Forward", "v_strafe_back": "Backward",
    "v_pitch_up": "Pitch up", "v_pitch_down": "Pitch down", "v_yaw_left": "Yaw left", "v_yaw_right": "Yaw right",
    "v_roll_left": "Roll left", "v_roll_right": "Roll right", "v_toggle_yaw_roll_swap": "Swap yaw/roll",
    "v_afterburner": "Boost", "v_space_brake": "Spacebrake", "v_autoland": "Auto land",
    "v_toggle_landing_system": "Landing gear", "v_atc_request": "Ask to land",
    "v_atc_loading_area_request": "Cargo loading", "v_toggle_vtol": "VTOL",
    "v_ifcs_vector_decoupling_toggle": "Decoupled", "v_ifcs_toggle_vector_decoupling": "Decoupled",
    "v_ifcs_throttle_swap_mode": "Cruise", "v_ifcs_toggle_cruise_control": "Cruise",
    "v_ifcs_speed_limiter_abs": "Speed limit", "v_ifcs_speed_limiter_rel": "Speed limit",
    "v_ifcs_speed_limiter_up": "Speed limit +", "v_ifcs_speed_limiter_down": "Speed limit -",
    "v_accel_range_abs": "Accel limit", "v_accel_range_rel": "Accel limit",
    "v_accel_range_up": "Accel limit +", "v_accel_range_down": "Accel limit -",
    "v_ifcs_toggle_esp": "ESP", "v_ifcs_toggle_gforce_safety": "G-force safety",
    "v_flightready": "Flight ready", "v_self_destruct": "Self destruct",
    "v_master_mode_cycle": "Master mode", "v_operator_mode_cycle_forward": "Next op. mode",
    "v_operator_mode_cycle_back": "Prev op. mode",
    # quantum and docking
    "v_toggle_qdrive_engagement": "Quantum (hold)", "v_toggle_quantum_mode": "Quantum mode",
    "v_toggle_docking_request": "Ask to dock", "v_dock_toggle_view": "Dock cam (hold)",
    # view
    "v_view_yaw": "Look", "v_view_pitch": "Look", "v_ads_hold": "Precision aim (hold)", "v_ads_toggle": "Precision aim",
    "v_view_cycle_fwd": "Camera view", "v_view_freelook_mode": "Free look (hold)", "v_view_look_behind": "Look behind",
    "v_view_interact": "Interact", "v_view_zoom_in": "Zoom in", "v_view_zoom_out": "Zoom out",
    # weapons
    "v_attack1": "Fire weapons", "v_attack1_group1": "Fire group 1", "v_attack1_group2": "Fire group 2",
    "v_weapon_preset_attack": "Fire weapons", "v_weapon_preset_next_overflow": "Weapon preset",
    "v_weapon_preset_next": "Next preset", "v_weapon_preset_prev": "Prev preset",
    "v_weapon_aim_type_cycle": "Aim mode", "v_weapon_gimbals_state_toggle": "Gimbals",
    "v_weapon_launch_missile": "Missiles (hold)", "v_weapon_cycle_missile_fwd": "Missile type",
    "v_weapon_cycle_missile_back": "Prev missile type", "v_weapon_countermeasure_decoy_launch": "Decoy",
    "v_weapon_countermeasure_noise_launch": "Noise",
    # targeting and radar
    "v_target_lock_selected": "Lock selected", "v_target_unlock_selected": "Unlock target",
    "v_target_under_reticle": "Lock under reticle", "v_target_cycle_attacker_fwd": "Next attacker",
    "v_target_cycle_attacker_reset": "Next attacker", "v_target_cycle_attacker_back": "Prev attacker",
    "v_target_cycle_hostile_fwd": "Next hostile", "v_target_cycle_hostile_reset": "Next hostile",
    "v_target_cycle_hostile_back": "Prev hostile", "v_target_cycle_friendly_fwd": "Next friendly",
    "v_target_cycle_friendly_reset": "Next friendly", "v_target_cycle_friendly_back": "Prev friendly",
    "v_target_cycle_subitem_fwd": "Next subsystem", "v_target_cycle_subitem_back": "Prev subsystem",
    "v_invoke_ping": "Ping (hold)",
    # mining and salvage
    "v_mining_throttle": "Mining power", "v_toggle_mining_laser_fire": "Mining laser",
    "v_toggle_mining_mode": "Mining mode", "v_salvage_toggle_fire_focused": "Salvage fire",
    "v_toggle_salvage_mode": "Salvage mode",
    # power and shields
    "v_engineering_assignment_weapons_increase": "Weapons +", "v_engineering_assignment_shields_increase": "Shields +",
    "v_engineering_assignment_engine_increase": "Engines +", "v_engineering_assignment_weapons_decrease": "Weapons -",
    "v_engineering_assignment_shields_decrease": "Shields -", "v_engineering_assignment_engine_decrease": "Engines -",
    "v_engineering_assignment_reset": "Reset power", "v_power_toggle": "All power on/off",
    "v_power_toggle_weapons": "Weapons on/off", "v_power_toggle_shields": "Shields on/off",
    "v_power_toggle_thrusters": "Thrusters on/off", "v_lights": "Headlights",
}

#: Game defaults on the first joystick that people usually keep: (input, action
#: that would replace it, name). Shown in the quieter style.
DEFAULTS = [
    ("y", "v_pitch", "Pitch"),
    ("x", None, "turret yaw"),
    ("slider1", None, "drive fwd/back"),
    ("button3", None, "tractor out"),
    ("button4", None, "tractor in"),
]

_NOISE = {"v", "pc", "ifcs", "weapon", "toggle", "fwd", "abs", "rel"}


def friendly(action: str) -> str:
    """``v_weapon_cycle_missile_fwd`` -> ``Missile type``; an unknown
    ``v_shield_raise_level_up`` -> ``Shield raise level up``."""
    if action in NAMES:
        return NAMES[action]
    words = [w for w in action.split("_") if w and w not in _NOISE] or action.split("_")
    text = " ".join(words)
    return text[:1].upper() + text[1:]


def _from_launcher_log(path: str) -> List[str]:
    """Game folders the RSI launcher started, newest first."""
    try:
        with open(path, "rb") as fh:
            fh.seek(0, os.SEEK_END)
            fh.seek(max(0, fh.tell() - 400_000))
            text = fh.read().decode("utf-8", "replace")
    except OSError:
        return []
    found = re.findall(r"Launching Star Citizen \S+ from \(([^)\"]+)\)", text)
    out: List[str] = []
    for raw in reversed(found):
        folder = raw.replace("\\\\", "\\")
        if folder not in out:
            out.append(folder)
    return out


def _own_drives() -> List[str]:
    """Letters of the disks in this PC. A network drive that is away would
    keep us waiting, and an empty card reader has nothing to say."""
    import ctypes
    kernel = ctypes.windll.kernel32
    there = kernel.GetLogicalDrives()
    return [c for i, c in enumerate(string.ascii_uppercase) if i >= 2 and there >> i & 1 and kernel.GetDriveTypeW(f"{c}:\\") == 3]


def find_actionmaps() -> Optional[str]:
    """The binds file of the Star Citizen that was started last, else a LIVE
    install in the usual place."""
    folders = _from_launcher_log(os.path.join(os.environ.get("APPDATA", ""), "rsilauncher", "logs", "log.log"))
    if os.name == "nt":
        for drive in _own_drives():
            for base in (r"Program Files\Roberts Space Industries", "Roberts Space Industries", r"Games\Roberts Space Industries"):
                folders.append(f"{drive}:\\{base}\\StarCitizen\\LIVE")
    for folder in folders:
        path = os.path.join(folder, REL_PATH)
        if os.path.isfile(path):
            return path
    return None


def read(path: str, vjoy_ids: List[int]) -> Dict[int, Dict[str, dict]]:
    """``{vjoy id: {"button13": {"main": ["Boost"], "minor": []}}}``.

    The game numbers joysticks js1, js2, ... in its own order. Virtual
    controllers keep their order, so the first vJoy the game lists is taken to
    be the first one in use here."""
    root = ET.parse(path).getroot()
    listed = sorted({int(o.get("instance", "0")) for o in root.iter("options")
                     if o.get("type") == "joystick" and (o.get("Product") or "").strip().lower().startswith("vjoy")})
    to_vjoy = dict(zip(listed or range(1, len(vjoy_ids) + 1), sorted(vjoy_ids)))
    out: Dict[int, Dict[str, dict]] = {d: {} for d in vjoy_ids}
    changed = set()
    for action in root.iter("action"):
        name = action.get("name", "")
        for bind in action.findall("rebind"):
            m = re.match(r"js(\d+)_(\S+)$", (bind.get("input") or "").strip())
            if re.match(r"js\d+_", bind.get("input") or ""):
                changed.add(name)                       # also when cleared ("js1_ ")
            if not m or int(m.group(1)) not in to_vjoy:
                continue
            names = out[to_vjoy[int(m.group(1))]].setdefault(m.group(2), {"main": [], "minor": []})["main"]
            text = friendly(name)
            if text not in names:
                names.insert(0 if text.startswith("Fire") else len(names), text)   # the trigger's main job first
    first = to_vjoy.get(1)
    if first is not None:
        for key, action, text in DEFAULTS:
            if action and action in changed:
                continue
            entry = out[first].setdefault(key, {"main": [], "minor": []})
            (entry["minor"] if entry["main"] or not action else entry["main"]).append(text)
    return out
