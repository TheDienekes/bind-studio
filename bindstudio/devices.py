"""Every game controller this PC has ever shown us, and how to make one a role.

``registry.json`` (tracked in git, next to the layouts) remembers each
controller by USB vendor/product id and serial - the identity that survives
reboots and port changes - with first/last seen and an optional nickname.
Adding a throttle or a wheel later is: plug it in, Scan, "Add as role",
calibrate. The role gets a ``[[devices]]`` block in hosas.toml with its ids,
a synthetic Gremlin GUID (our routing table needs one; Gremlin never has to
agree with it) and the next free vJoy device.
"""

from __future__ import annotations

import json
import os
import re
import time
import uuid
from typing import Dict, List, Optional

from bindstudio import known

HERE = os.path.dirname(os.path.abspath(__file__))
REGISTRY_PATH = os.path.join(HERE, "devices", "registry.json")

#: Deterministic GUIDs for our own routing tables.
_NS = uuid.UUID("6f1e2c3a-9b7d-4e21-8a55-0b1d57000001")


def device_key(vid: int, pid: int, serial: str) -> str:
    return f"{int(vid):04x}:{int(pid):04x}:{(serial or '').strip() or '-'}"


def synthetic_guid(vid: int, pid: int, serial: str) -> str:
    return str(uuid.uuid5(_NS, device_key(vid, pid, serial)))


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S")


#: Device classes the UI knows pictures and teach scripts for.
CLASSES = ("stick", "throttle", "pedals", "wheel", "panel", "pad", "other")

_CLASS_WORDS = (
    ("pedals", ("pedal", "rudder", "crosswind", "mfg ")),
    ("wheel", ("wheel", "racing", "g29", "g920", "g923", "t300", "t150", "tx ", "fanatec", "moza", "simucube", "csl ", "podium")),
    ("throttle", ("throttle", "twcs", "orion", "quadrant", "lever")),
    ("pad", ("gamepad", "xbox", "dualsense", "dualshock", "wireless controller", "pro controller", "8bitdo", "x-box")),
    ("panel", ("button box", "panel", "console", "flight deck", "bbi-", "leo bodnar", "derek speare", "dsd ", "keypad", "stream deck")),
    ("stick", ("stick", "joystick", "hotas", "hosas", "gladiator", "warthog", "t.16000", "t16000", "constellation", "alpha", "omni", "velocityone")),
)

_HID_USAGE_CLASS = {4: "stick", 5: "pad", 8: "other"}


def guess_class(product: str = "", manufacturer: str = "", usage: int = 0) -> str:
    """Best guess at the class from the product name; HID usage decides
    between stick and pad when the name says nothing."""
    text = f"{manufacturer} {product}".lower()
    for klass, words in _CLASS_WORDS:
        if any(w in text for w in words):
            return klass
    return _HID_USAGE_CLASS.get(int(usage or 0), "other")


def class_of(vid: int, pid: int, product: str = "", manufacturer: str = "", usage: int = 0) -> str:
    """The class from the list of known controllers, else a guess from the name."""
    return known.lookup(vid, pid).get("klass") or guess_class(product, manufacturer, usage)


def title_of(row: dict) -> str:
    """The proper product name: "Thrustmaster TWCS Throttle", not "Controller"."""
    return known.lookup(row.get("vid", 0), row.get("pid", 0)).get("name") or row.get("product", "")


#: Plain-English role words per class, in the order the naming screen asks.
ROLE_WORDS = {
    "stick": [("LEFT", "left hand"), ("RIGHT", "right hand")],
    "throttle": [("THROTTLE", "throttle"), ("THROTTLE2", "second throttle")],
    "pedals": [("PEDALS", "feet")],
    "wheel": [("WHEEL", "wheel")],
    "panel": [("PANEL", "panel"), ("PANEL2", "second panel"), ("PANEL3", "third panel")],
    "pad": [("PAD", "pad")],
    "other": [("DEVICE", "device"), ("DEVICE2", "second device")],
}


def role_word(role: str) -> str:
    """'LEFT' -> 'left hand', 'THROTTLE2' -> 'second throttle', 'MY_BOX' -> 'my box'."""
    for words in ROLE_WORDS.values():
        for rid, word in words:
            if rid == role:
                return word
    return str(role).replace("_", " ").lower()


class Registry:
    def __init__(self, path: str = REGISTRY_PATH):
        self.path = path
        self.devices: Dict[str, dict] = {}
        self.load()

    # ---- persistence
    def load(self) -> None:
        try:
            with open(self.path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            self.devices = {k: dict(v) for k, v in (data.get("devices") or {}).items()}
        except (OSError, ValueError):
            self.devices = {}

    def save(self) -> None:
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        with open(self.path, "w", encoding="utf-8") as fh:
            json.dump({"devices": self.devices}, fh, indent=2, sort_keys=True)

    # ---- merging a scan
    def merge(self, seen: List[dict]) -> List[dict]:
        """Fold a fresh enumeration in: new devices get first_seen, known ones
        last_seen. Returns the registry rows, present ones flagged."""
        now = _now()
        present = set()
        for d in seen:
            key = device_key(d["vid"], d["pid"], d.get("serial", ""))
            present.add(key)
            row = self.devices.get(key)
            if row is None:
                row = self.devices[key] = {
                    "vid": int(d["vid"]), "pid": int(d["pid"]), "serial": d.get("serial", ""),
                    "product": d.get("product", ""), "manufacturer": d.get("manufacturer", ""),
                    "usage": int(d.get("usage", 0)), "first_seen": now, "nickname": "",
                }
            row["last_seen"] = now
            if d.get("product") and not row.get("product"):
                row["product"] = d["product"]
        self.save()
        return self.rows(present)

    def rows(self, present=frozenset()) -> List[dict]:
        out = []
        for key, row in self.devices.items():
            out.append({**row, "key": key, "present": key in present,
                        "vidpid": f"{row['vid']:04X}:{row['pid']:04X}",
                        "title": title_of(row),
                        "klass": class_of(row["vid"], row["pid"], row.get("product", ""), row.get("manufacturer", ""), row.get("usage", 0)),
                        "guid": synthetic_guid(row["vid"], row["pid"], row.get("serial", ""))})
        out.sort(key=lambda r: (not r["present"], r.get("product", "").lower(), r.get("serial", "")))
        return out

    def get(self, key: str) -> Optional[dict]:
        return self.devices.get(key)

    def set_nickname(self, key: str, nickname: str) -> None:
        if key in self.devices:
            self.devices[key]["nickname"] = nickname.strip()
            self.save()


_ROLE_RE = re.compile(r"[^A-Z0-9_]+")


def role_name(text: str) -> str:
    """'Left throttle' -> 'LEFT_THROTTLE'."""
    return _ROLE_RE.sub("_", str(text).strip().upper()).strip("_")[:24]


def add_role_to_config(cfg_path: str, role: str, device: dict, vjoy: int,
                       axes: int = 8, buttons: int = 32, hats: int = 1,
                       guid: Optional[str] = None) -> str:
    """Append a [[devices]] block for a new controller. Returns the block."""
    role = role_name(role)
    if not role:
        raise ValueError("a role needs a name, e.g. THROTTLE or WHEEL")
    with open(cfg_path, "r", encoding="utf-8") as fh:
        text = fh.read()
    if re.search(r'^\s*role\s*=\s*"%s"\s*$' % re.escape(role), text, re.M | re.I):
        raise ValueError(f"role {role} already exists in hosas.toml")
    if device.get("serial"):
        # the same serial on another model is another controller: some makers give every one "00000001"
        from bindstudio.engine.hid_reader import VELOCITYONE
        from hosas import config as hosas_config
        same = (device["serial"], int(device["vid"]), int(device["pid"]))
        if any((d.serial, d.vid or VELOCITYONE[0], d.pid or VELOCITYONE[1]) == same for d in hosas_config.load(cfg_path).devices):
            raise ValueError(f"serial {device['serial']} is already configured")
    guid = guid or synthetic_guid(device["vid"], device["pid"], device.get("serial", ""))
    name = (device.get("nickname") or title_of(device) or "controller").replace('"', "'").replace("\\", "/")
    block = "\n".join([
        "",
        f"# Added from the app {_now()[:10]} — {device.get('manufacturer', '') or ''} {device.get('product', '')}".rstrip(),
        "[[devices]]",
        f'role = "{role}"',
        f'guid = "{guid}"          # synthetic (from vid:pid:serial) — our routing table only',
        f'name = "{name}"',
        f'serial = "{device.get("serial", "")}"',
        f'vid = 0x{int(device["vid"]):04X}',
        f'pid = 0x{int(device["pid"]):04X}',
        f"vjoy = {int(vjoy)}   # one vJoy device per controller — enable it in vJoyConf",
        f"axes = {axes}        # defaults; calibration learns what it really has",
        f"buttons = {buttons}",
        f"hats = {hats}",
        "",
    ])
    # keep it with the other [[devices]] blocks: insert before the vjoy_devices table if present
    marker = "\n[[vjoy_devices]]"
    idx = text.find(marker)
    if idx < 0:
        marker = "\n# vJoy devices as Gremlin lists them"
        idx = text.find(marker)
    if idx >= 0:
        # back up to the start of the comment block above [[vjoy_devices]]
        cut = text.rfind("\n\n", 0, idx)
        cut = cut + 1 if cut >= 0 else idx
        text = text[:cut] + block + text[cut:]
    else:
        text = text.rstrip("\n") + "\n" + block
    with open(cfg_path, "w", encoding="utf-8") as fh:
        fh.write(text)
    return block
