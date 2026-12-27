"""Build bindstudio/known.json: the controllers Bind Studio can name by itself.

    python tools/make-known.py <EDRefCard> <SDL_joystick.c> <gamecontrollerdb.txt> <usb.ids>

Only facts are taken: USB ids, product names, and what each button is called.
No pictures. Sources (see installer/THIRD-PARTY.txt for their licences):

* EDRefCard, www/scripts/bindingsData.py   button names of flight sticks (MIT)
* SDL, src/joystick/SDL_joystick.c         ids of sticks, throttles, wheels (zlib)
* SDL_GameControllerDB                     button names of gamepads (zlib)
* usb.ids                                  product names (BSD 3-clause or GPL 2+)

The sources are read as text and never run. Later entries win, so the order
below is from vague to exact, and ``OWN`` (written by hand) has the last word.
"""
from __future__ import annotations

import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from bindstudio.devices import guess_class  # noqa: E402

OUT = os.path.join(os.path.dirname(HERE), "bindstudio", "known.json")
MAKERS = {"044f": "Thrustmaster", "046d": "Logitech", "06a3": "Saitek", "0738": "Mad Catz", "068e": "CH Products", "10f5": "Turtle Beach",
          "231d": "VKB", "3344": "VIRPIL", "03eb": "VIRPIL", "11c0": "Cobra", "16d0": "MFG", "0eb7": "Fanatec", "346e": "Moza"}

#: EDRefCard names its devices the way Elite does. Which USB ids those are.
ELITE = {
    "LogitechExtreme3DPro": ("Logitech Extreme 3D Pro", "stick", "046d:c215"),
    "T16000M": ("Thrustmaster T.16000M", "stick", "044f:b10a"),
    "T16000MTHROTTLE": ("Thrustmaster TWCS Throttle", "throttle", "044f:b687"),
    "SaitekFLY5": ("Saitek FLY 5", "stick", "0738:1302 06a3:0836"),
    "SaitekX45": ("Saitek X45", "stick", "06a3:053c 06a3:2541"),
    "SaitekX52": ("Saitek X52", "stick", "06a3:075c 06a3:0255"),
    "SaitekX52Pro": ("Saitek X52 Pro", "stick", "06a3:0762"),
    "SaitekX55Joystick": ("Saitek X-55 stick", "stick", "0738:2215"),
    "SaitekX55Throttle": ("Saitek X-55 throttle", "throttle", "0738:a215"),
    "SaitekX56Joystick": ("Logitech X56 stick", "stick", "0738:2221"),
    "SaitekX56Throttle": ("Logitech X56 throttle", "throttle", "0738:a221"),
    "CHCombatStick": ("CH Combatstick", "stick", "068e:00f4 068e:c0f4"),
    "CHFighterStick": ("CH Fighterstick", "stick", "068e:00f3 068e:c0f3"),
    "CHProThrottle1": ("CH Pro Throttle", "throttle", "068e:00f1"),
    "CHProThrottle2": ("CH Pro Throttle", "throttle", "068e:c0f1 068e:c010"),
    "068E00FA": ("CH Throttle Quadrant", "throttle", "068e:00fa"),
    "06A30C2D": ("Saitek Pro Flight Throttle Quadrant", "throttle", "06a3:0c2d"),
    "ThrustMasterTFlightHOTASX": ("Thrustmaster T.Flight Hotas X", "stick", "044f:b108"),
    "044FB106": ("Thrustmaster T.Flight Stick X", "stick", "044f:b106"),
    "ThrustMasterWarthogJoystick": ("Thrustmaster Warthog stick", "stick", "044f:0402"),
    "ThrustMasterWarthogThrottle": ("Thrustmaster Warthog throttle", "throttle", "044f:0404"),
    "CHProPedals": ("CH Pro Pedals", "pedals", "068e:00f2 068e:c0f2 068e:0501"),
    "LogitechG940Joystick": ("Logitech G940 stick", "stick", "046d:c2a8"),
    "LogitechG940Pedals": ("Logitech G940 pedals", "pedals", "046d:c2aa"),
    "T-Rudder": ("Thrustmaster TFRP pedals", "pedals", "044f:b678 044f:b679"),
    "SaitekProFlightRudderPedals": ("Saitek Pro Flight Rudder Pedals", "pedals", "06a3:0763 06a3:0765"),
    "SaitekProFlightCombatRudderPedals": ("Saitek Pro Flight Combat Rudder Pedals", "pedals", "06a3:0764"),
    "16D00A38": ("MFG Crosswind", "pedals", "16d0:0a38"),
    "046DC29A": ("Logitech Driving Force GT", "wheel", "046d:c29a"),
    "11C05603": ("Cobra M5", "stick", "11c0:5603 11c0:5605"),
    "231D0121": ("VKB Gladiator", "stick", "231d:0121"),
    "231D0126": ("VKB Kosmosima, right", "stick", "231d:0126"),
    "231D0127": ("VKB Kosmosima, left", "stick", "231d:0127"),
    "231D0200": ("VKB Gladiator NXT, right", "stick", "231d:0200"),
    "231D0201": ("VKB Gladiator NXT, left", "stick", "231d:0201"),
    "03EB2042": ("VIRPIL WarBRD Delta, left", "stick", "03eb:2042"),
    "03EB2044": ("VIRPIL WarBRD Delta, right", "stick", "03eb:2044"),
    "03EB2048": ("VIRPIL Alpha, right", "stick", "03eb:2048"),
}

#: Written by hand: known first-hand, or needed to undo a wrong guess.
OWN = {
    "10f5:7055": {"name": "Turtle Beach VelocityOne Flightstick", "klass": "stick"},
    "10f5:7084": {"name": "Turtle Beach VelocityOne", "klass": "stick"},
    "10f5:7085": {"name": "Turtle Beach VelocityOne Throttle", "klass": "throttle"},
}
XBOX = {f"button.{i}": n for i, n in enumerate(("A", "B", "X", "Y", "LB", "RB", "View", "Menu", "left stick press", "right stick press"), 1)}
XBOX.update({"axis.1": "left stick left/right", "axis.2": "left stick up/down", "axis.4": "right stick left/right",
             "axis.5": "right stick up/down", "axis.3": "triggers", "hat.1": "D-pad"})

#: EDRefCard words these a dozen ways (and swaps two of them for one stick).
STICK = {"axis.1": "stick left/right", "axis.2": "stick fwd/back"}
AXES = {"XAxis": 1, "YAxis": 2, "ZAxis": 3, "RXAxis": 4, "RYAxis": 5, "RZAxis": 6, "UAxis": 7, "VAxis": 8}
_WAY = re.compile(r"\s*\b(up|right|down|left|forward|back|fwd)\b\s*(\(.*)?$", re.I)


def tidy(name: str) -> str:
    name = re.sub(r"\s*\((unconfirmed|rebind)\)", "", name, flags=re.I)
    name = re.sub(r"\s+", " ", name).strip(" .")
    return (name[:1].lower() + name[1:] if re.match(r"[A-Z][a-z]+\b", name) else name)[:48]


def edrefcard(folder: str) -> dict:
    """Elite device name -> {control: name}."""
    with open(os.path.join(folder, "www", "scripts", "bindingsData.py"), encoding="utf-8") as fh:
        lines = fh.read().split("\n")
    start = next(i for i, line in enumerate(lines) if line.startswith("hotasDetails"))
    out, now, hats = {}, None, {}
    for line in lines[start + 1:]:
        if line.startswith("}"):
            break
        m = re.match(r"    '([^']+)'\s*:", line)
        if m:
            now = out.setdefault(m[1], {})
            continue
        m = re.match(r"\s+'Joy_(\w+)'\s*:.*?\}\s*,?\s*#\s*(.+?)\s*$", line)
        if not m or now is None:
            continue
        key, name = m[1], tidy(m[2])
        if not name or "rebind" in m[2].lower() or re.fullmatch(r"button \d+", name, re.I):
            continue
        if key.isdigit():
            now[f"button.{int(key)}"] = name
        elif key in AXES:
            now[f"axis.{AXES[key]}"] = name
        elif key.startswith("POV"):
            hat = re.sub(r"\bpov\d?( hat| switch)?\b", "hat", _WAY.sub("", name), flags=re.I).replace("hat hat", "hat")
            if hat:
                now.setdefault(f"hat.{int(key[3])}", hat)
    return {k: v for k, v in out.items() if v}


def sdl_ids(path: str) -> dict:
    with open(path, encoding="utf-8") as fh:
        text = fh.read()
    out = {}
    for what, klass in (("flightstick", "stick"), ("throttle", "throttle"), ("wheel", "wheel")):
        block = re.search(r"initial_%s_devices\[\] = \{(.*?)\n\};" % what, text, re.S)
        for vid, pid, name in re.findall(r"MAKE_VIDPID\(0x(\w{4}), 0x(\w{4})\),?\s*//\s*(.+)", block[1] if block else ""):
            name = re.sub(r"\s*\((also|initial|active|PC|PS\d|normal|advanced|Xbox|grip|including)[^)]*\)?.*", "", name)
            name = name.replace("ThrustMaster, Inc.", "Thrustmaster").replace("ThrustMaster", "Thrustmaster").strip()
            out.setdefault(f"{vid}:{pid}".lower(), {"name": name[:60], "klass": klass})
    return out


PAD = {"a": "A", "b": "B", "x": "X", "y": "Y", "back": "back", "start": "start", "guide": "home", "leftshoulder": "left shoulder",
       "rightshoulder": "right shoulder", "leftstick": "left stick press", "rightstick": "right stick press", "lefttrigger": "left trigger",
       "righttrigger": "right trigger", "leftx": "left stick left/right", "lefty": "left stick up/down", "rightx": "right stick left/right",
       "righty": "right stick up/down", "dpup": "D-pad up", "dpdown": "D-pad down", "dpleft": "D-pad left", "dpright": "D-pad right"}


def gamepads(path: str) -> dict:
    out = {}
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            parts = line.strip().split(",")
            if line.startswith("#") or "platform:Windows" not in parts or not re.match(r"03000000\w{4}0000\w{4}0000", parts[0]):
                continue
            guid = parts[0]
            vid, pid = guid[10:12] + guid[8:10], guid[18:20] + guid[16:18]
            controls = {}
            for part in parts[2:]:
                what, _, where = part.partition(":")
                if what in PAD and re.fullmatch(r"b\d+", where):
                    controls[f"button.{int(where[1:]) + 1}"] = PAD[what]
                elif what in PAD and where.startswith("h0."):
                    controls["hat.1"] = "D-pad"
            if vid != "0000" and controls:
                out.setdefault(f"{vid}:{pid}", {"name": parts[1][:60], "klass": "pad", "controls": controls})
    return out


def usb_ids(path: str) -> dict:
    out, vid = {}, None
    with open(path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            if re.match(r"[0-9a-f]{4}  ", line):
                vid = line[:4]
            elif vid in MAKERS and vid != "03eb" and re.match(r"\t[0-9a-f]{4}  ", line):
                name = line[7:].strip()
                klass = "stick" if re.search(r"joystick|\bstick\b", name, re.I) else guess_class(name)
                if klass != "other" and not re.search(r"keyboard|mouse|receiver|webcam|dongle|unifying|memory|headset", name, re.I):
                    maker = MAKERS[vid]
                    out[f"{vid}:{line[1:5]}"] = {"name": (name if maker.lower() in name.lower() else f"{maker} {name}")[:60], "klass": klass}
    return out


def main() -> int:
    if len(sys.argv) != 5:
        print(__doc__)
        return 2
    card, sdl, pads, ids = sys.argv[1:]
    known = usb_ids(ids)
    known.update(gamepads(pads))
    known.update(sdl_ids(sdl))
    found = edrefcard(card)
    for name, (title, klass, where) in ELITE.items():
        if name not in found:
            print(f"not in EDRefCard any more: {name}")
            continue
        for key in where.split():
            known[key] = {"name": title, "klass": klass, "controls": {**found[name], **(STICK if klass == "stick" else {})}}
    known.update(OWN)
    for pid in ("028e", "028f", "02a1", "02d1", "02dd", "02e3", "02ea", "02fd", "02ff", "0b00", "0b12", "0b13"):
        known[f"045e:{pid}"] = {"name": "Xbox controller", "klass": "pad", "controls": XBOX}
    with open(OUT, "w", encoding="utf-8", newline="\n") as fh:
        fh.write("{\n" + ",\n".join(f"{json.dumps(k)}: {json.dumps(v, ensure_ascii=False, sort_keys=True)}" for k, v in sorted(known.items())) + "\n}\n")
    print(f"{len(known)} controllers, {sum('controls' in v for v in known.values())} with button names -> {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
