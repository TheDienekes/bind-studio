"""The in-game overlay: what it shows, how it looks, and the little window
program that draws it.

Three files in ``<data folder>/overlay`` connect the app and the window:

* ``layout.json``    what to draw. Written here, from the active layout.
* ``settings.json``  how to draw it. Written here, from the Overlay page.
* ``window.json``    where the window is, and whether it is locked. Written by
                     the window, because it is moved with the mouse.

``BindStudioOverlay.exe`` (source: overlay/Overlay.cs) watches the first two. It
reads live input from the virtual controllers and never sends any.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from typing import Callable, Dict, List, Optional

EXE_NAME = "BindStudioOverlay.exe"

#: vJoy axis number -> the name used in overlay files (and by Star Citizen).
AXIS_KEYS = {1: "x", 2: "y", 3: "z", 4: "rotx", 5: "roty", 6: "rotz", 7: "slider1", 8: "slider2"}
HAT_KEYS = {"Up": "up", "Right": "right", "Down": "down", "Left": "left"}

DEFAULTS = {
    "on": False,
    "sc_file": "",           # "" = find it
    "sc_swap": False,        # the game lists the two sticks the other way round
    "show": "all",           # all | a role id
    "arrange": "side",       # side | stacked
    "opacity": 0.85,         # of controls you are not touching
    "scale": 1.0,
    "live": True,
    "minor": True,           # the quieter second line of names
    "unused": False,         # also list controls with nothing on them
    "text": "#ffffff",
    "lit": "#ff5fa8",
    "lit_text": "#ffe45c",
    "hotkeys": True,
    "cmd": {"id": 0, "do": "", "value": ""},
}
#: where a layout's names come from; kept with the layout, in its labels.json
SOURCES = ("auto", "elite", "star-citizen", "own")
_CHOICES = {"arrange": ("side", "stacked")}
_RANGES = {"opacity": (0.1, 1.0), "scale": (0.5, 2.5)}

#: where each printed button of a VelocityOne sits, by the number its firmware
#: sends when the stick is set to "right". Set to "left", the clusters and the
#: levers trade places.
VELOCITYONE = {
    1: "l0", 2: "l1", 3: "l2", 4: "l3", 5: "r0", 6: "r1", 7: "r2", 8: "r3",
    9: "ll_top", 10: "ll_bottom", 11: "rl_top", 12: "rl_bottom", 15: "wheel", 16: "b16", 17: "b17", 18: "trigger", 19: "h2p",
}
_FIRST_BUTTON_BYTE = 18


# ------------------------------------------------------------------ files

def _read(path: str) -> dict:
    try:
        with open(path, encoding="utf-8-sig") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def write_json(path: str, data) -> None:
    """Replace the file in one go, so the window never reads half a file."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=1, ensure_ascii=False)
    for wait in (0, 0.02, 0.1):          # Windows refuses while the window is reading it
        time.sleep(wait)
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            continue
    os.replace(tmp, path)


def clean_settings(patch: dict, base: Optional[dict] = None) -> dict:
    """``base`` with the valid parts of ``patch`` applied."""
    out = {**DEFAULTS, **(base or {})}
    for key, value in (patch or {}).items():
        default = DEFAULTS.get(key)
        if key not in DEFAULTS or key == "cmd":
            continue
        if key in _CHOICES:
            if value in _CHOICES[key]:
                out[key] = value
        elif key in _RANGES:
            try:
                lo, hi = _RANGES[key]
                out[key] = round(max(lo, min(hi, float(value))), 3)
            except (TypeError, ValueError):
                pass
        elif isinstance(default, bool):
            out[key] = bool(value)
        elif key in ("text", "lit", "lit_text"):
            v = str(value).lower()
            if len(v) == 7 and v[0] == "#" and all(c in "0123456789abcdef" for c in v[1:]):
                out[key] = v
        else:
            out[key] = str(value)
    return out


# ------------------------------------------------------------------ what to draw

def input_key(kind: str, target: int, direction: Optional[str]) -> Optional[str]:
    """The virtual controller's input as one word: ``button7``, ``rotz``, ``hat1_up``."""
    if kind == "axis":
        return AXIS_KEYS.get(int(target))
    if kind == "hat":
        d = HAT_KEYS.get(str(direction or "").capitalize())
        return f"hat{int(target)}_{d}" if d else None
    return f"button{int(target)}"


def controls_from_rows(rows: List[dict]) -> Dict[str, List[dict]]:
    """``Api.bindings()`` rows -> each device's controls, one entry per control
    (and per hat direction), with the names the game file gives them."""
    out: Dict[str, List[dict]] = {}
    seen: Dict[tuple, dict] = {}
    for r in rows:
        if r.get("half"):
            continue
        directions = [r["direction"]] if r.get("direction") else (list(HAT_KEYS) if r["kind"] == "hat" else [None])
        for d in directions:
            if d is not None and str(d).capitalize() not in HAT_KEYS:
                continue                                # diagonals have no line of their own
            d = str(d).capitalize() if d else None
            ident = (r["role"], r["kind"], int(r["number"]), d)
            entry = seen.get(ident)
            if entry is None:
                entry = {"role": r["role"], "kind": r["kind"], "number": int(r["number"]), "direction": d,
                         "vjoy": int(r["device"]), "key": input_key(r["kind"], r["target"], d),
                         "label": r.get("label") or "", "main": [], "minor": []}
                seen[ident] = entry
                out.setdefault(r["role"], []).append(entry)
            if r.get("direction") or r["kind"] != "hat":
                for name in r.get("function_labels") or []:
                    if name not in entry["main"]:
                        entry["main"].append(name)
    return out


def places(layout, orientation: str) -> Dict[int, str]:
    """Button number -> place on a VelocityOne, whatever order it was taught in."""
    out = {}
    left = str(orientation or "").lower() == "left"
    for number, spec in getattr(layout, "buttons", {}).items():
        firmware = (spec.byte - _FIRST_BUTTON_BYTE) * 8 + spec.bit + 1
        place = VELOCITYONE.get(firmware)
        if place and left:
            swap = {"l": "r", "r": "l"}
            if place[0] in swap and place[1:] in ("0", "1", "2", "3"):
                place = swap[place[0]] + place[1:]
            elif place.startswith(("ll_", "rl_")):
                place = swap[place[0]] + place[1:]
        if place:
            out[int(number)] = place
    return out


def _cell(at: str, chip: str, control: Optional[dict], **extra) -> dict:
    c = {"at": at, "chip": chip, "arrow": "", "tone": "", "text": "", "minor": "", "key": "", "axis": "", "lever": False, "spot": "", **extra}
    if control:
        c["text"] = " / ".join(control["main"])
        c["minor"] = " / ".join(control["minor"])
        c["ref"] = {"role": control["role"], "kind": control["kind"], "number": control["number"], "direction": control["direction"]}
        c["key"] = control["key"] or ""
        if control["kind"] == "axis":
            c["axis"] = control["key"] or ""
    return c


def _pair(a: Optional[dict], b: Optional[dict]) -> str:
    """One name for a thumb stick's two axes."""
    names = [n for c in (a, b) if c for n in c["main"]]
    if not names:
        return ""
    first = names[0].split()[0]
    if first in ("Look", "Headlook") or (len(names) > 1 and all(n.split()[0] == first for n in names)):
        return "Look around" if first in ("Look", "Headlook") else first
    return " / ".join(dict.fromkeys(names))


def velocityone_lines(controls: List[dict], place_of: Dict[int, str]) -> List[List[dict]]:
    """A VelocityOne Flightstick, laid out roughly where its buttons are."""
    at = {place_of[c["number"]]: c for c in controls if c["kind"] == "button" and c["number"] in place_of}
    ax = {c["number"]: c for c in controls if c["kind"] == "axis"}
    hat = {c["direction"]: c for c in controls if c["kind"] == "hat"}
    lever = {}
    for c in ax.values():
        if c["number"] in (6, 8):
            side = "ll" if "left" in c["label"] else "rl" if "right" in c["label"] else ("rl" if c["number"] == 6 else "ll")
            lever[side] = c
    look = _cell("r", "H2 tilt", None, round=True, key="look", spot="h2", spot_name="Tilt: ", text=_pair(ax.get(4), ax.get(5)),
                 pair=[(ax.get(n) or {}).get("key") or "" for n in (4, 5)])
    if ax.get(4):
        look["ref"] = {"role": ax[4]["role"], "kind": "axis", "number": 4, "direction": None}
    lines = [
        [_cell("c", "Trigger", at.get("trigger"), spot="trigger")],
        [_cell("l", "H", hat.get("Up"), arrow="up", spot="h1"), look],
        [_cell("l", "H", hat.get("Right"), arrow="right", spot="h1"), _cell("r", "H2 press", at.get("h2p"), spot="h2", spot_name="Press: ")],
        [_cell("l", "H", hat.get("Down"), arrow="down", spot="h1")],
        [_cell("l", "H", hat.get("Left"), arrow="left", spot="h1")],
        [_cell("l", "B16", at.get("b16"), spot="b16"), _cell("r", "B17", at.get("b17"), spot="b17")],
        [_cell("l", "Wheel", at.get("wheel"), spot="wheel", spot_name="Press: "), _cell("r", "Wheel roll", ax.get(7), spot="wheel", spot_name="Roll: ")],
    ]
    for part, arrow, name in (("top", "up", "Top: "), ("", "", ""), ("bottom", "down", "Bottom: ")):
        lines.append([_cell(side, "Lever", at.get(f"{lever_id}_{part}") if part else lever.get(lever_id), arrow=arrow, lever=not part,
                            spot=lever_id, spot_name=name) for side, lever_id in (("l", "ll"), ("r", "rl"))])
    for i, name in enumerate("ABXY"):
        lines.append([_cell(side, name, at.get(f"{side}{i}"), tone=name.lower(), spot=f"{side}{i}") for side in "lr"])
    lines.append([_cell("l", "Tilt", ax.get(1), arrow="lr", spot="ax", spot_name="Tilt side: "),
                  _cell("c", "Tilt", ax.get(2), arrow="ud", spot="ax", spot_name="Tilt fwd: "),
                  _cell("r", "Twist", ax.get(3), spot="ax", spot_name="Twist: ")])
    placed = {c["number"] for c in at.values()}
    lines += _two_columns([_cell("l", f"B{c['number']}", c) for c in controls
                           if c["kind"] == "button" and c["number"] not in placed and (c["main"] or c["minor"])])
    return lines


def _two_columns(cells: List[dict]) -> List[List[dict]]:
    half = (len(cells) + 1) // 2
    out = []
    for i in range(half):
        line = [cells[i]]
        if i + half < len(cells):
            line.append({**cells[i + half], "at": "r"})
        out.append(line)
    return out


def plain_lines(controls: List[dict], unused: bool = False) -> List[List[dict]]:
    """Any other controller: hats, then buttons in two columns, then axes."""
    used = [c for c in controls if unused or c["main"] or c["minor"]]
    cells = [_cell("l", "Hat" if c["number"] == 1 else f"Hat {c['number']}", c, arrow=HAT_KEYS[c["direction"]])
             for c in sorted((c for c in used if c["kind"] == "hat"), key=lambda c: (c["number"], list(HAT_KEYS).index(c["direction"])))]
    lines = _two_columns(cells)
    lines += _two_columns([_cell("l", f"B{c['number']}", c) for c in sorted((c for c in used if c["kind"] == "button"), key=lambda c: c["number"])])
    lines += _two_columns([_cell("l", (c["label"] or f"Axis {c['number']}").capitalize(), c, lever="lever" in c["label"])
                           for c in sorted((c for c in used if c["kind"] == "axis"), key=lambda c: c["number"])])
    return lines


def label_id(role: str, kind: str, number: int, direction: Optional[str] = None) -> str:
    return ".".join(str(x) for x in (role, kind, number, direction) if x)


def build(controls: Dict[str, List[dict]], devices: List[dict], settings: dict,
          names: Optional[Dict[int, Dict[str, dict]]] = None, own: Optional[Dict[str, str]] = None) -> dict:
    """The whole overlay. ``devices``: [{role, title, vjoy, velocityone, places}].
    ``names``: what the game calls each virtual input (starcitizen.read).
    ``own``: names the user typed, by ``label_id``; they always win."""
    own = own or {}
    panels, by_control = [], {}
    for dev in devices:
        mine = []
        for c in controls.get(dev["role"], []):
            c = {**c, "main": list(c["main"]), "minor": []}
            if names is not None:
                found = names.get(c["vjoy"], {}).get(c["key"] or "", {})
                c["main"], c["minor"] = list(found.get("main", [])), list(found.get("minor", []))
            typed = own.get(label_id(c["role"], c["kind"], c["number"], c["direction"]))
            if typed is not None:
                c["main"], c["minor"] = ([typed] if typed else []), []
            if not settings.get("minor", True):
                c["minor"] = []
            mine.append(c)
            by_control[label_id(c["role"], c["kind"], c["number"], c["direction"])] = {
                "text": " / ".join(c["main"]), "minor": " / ".join(c["minor"]), "own": typed is not None}
        unused = bool(settings.get("unused"))
        lines = (velocityone_lines(mine, dev.get("places") or {}) if dev.get("velocityone") else plain_lines(mine, unused))
        if not unused:
            lines = [[c for c in line if c["text"] or c["minor"]] for line in lines]
        panels.append({"role": dev["role"], "title": dev["title"], "vjoy": dev["vjoy"], "velocityone": bool(dev.get("velocityone")),
                       "lines": [line for line in lines if line]})
    return {"version": 1, "panels": panels, "controls": by_control}


def read_names(folder: str) -> dict:
    """What the user chose for one layout: ``{"source": "auto", "names": {id: text}}``."""
    data = _read(os.path.join(folder, "labels.json")) if folder else {}
    names = data.get("names") if isinstance(data.get("names"), dict) else {}
    return {"source": data.get("source") if data.get("source") in SOURCES else "auto",
            "names": {str(k): str(v)[:60] for k, v in names.items()}}


def write_names(folder: str, data: dict) -> None:
    write_json(os.path.join(folder, "labels.json"), data)


# ------------------------------------------------------------------ the window

def find_exe(root: str) -> Optional[str]:
    """Beside the installed app, or built from source in the dev tree."""
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    for folder in (os.path.dirname(os.path.abspath(sys.executable)), getattr(sys, "_MEIPASS", ""),
                   os.path.join(here, "overlay", "bin"), os.path.join(root, "overlay", "bin")):
        path = os.path.join(folder, EXE_NAME) if folder else ""
        if path and os.path.isfile(path):
            return path
    return None


class Overlay:
    """Keeps the three files and the window program in step with the app."""

    def __init__(self, root: str, build_layout: Callable[[dict], dict]):
        self._dir = os.path.join(root, "overlay")
        self._root = root
        self._build = build_layout
        self._proc: Optional[subprocess.Popen] = None
        self._last_layout: Optional[str] = None
        self.settings = clean_settings(_read(self.path("settings.json")))
        self.settings["cmd"] = dict(DEFAULTS["cmd"], id=int(time.time()))

    def path(self, name: str) -> str:
        return os.path.join(self._dir, name)

    def window(self) -> dict:
        return _read(self.path("window.json"))

    @property
    def running(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def refresh(self) -> dict:
        """Work out the layout again and hand it to the window if it changed."""
        layout = self._build(self.settings)
        layout.pop("controls", None)                    # for the app's own pages; the window has no use for it
        text = json.dumps(layout, sort_keys=True)
        if text != self._last_layout:
            write_json(self.path("layout.json"), layout)
            self._last_layout = text
        return layout

    def save(self) -> None:
        write_json(self.path("settings.json"), self.settings)

    def change(self, patch: dict) -> None:
        self.settings = {**clean_settings(patch, self.settings), "cmd": self.settings["cmd"]}
        self.save()

    def command(self, do: str, value: str = "") -> None:
        """Something the window has to do once: move to a corner, lock, unlock."""
        self.settings["cmd"] = {"id": self.settings["cmd"]["id"] + 1, "do": do, "value": value}
        self.save()

    def start(self) -> Optional[str]:
        """Open the window. Returns a sentence when that is not possible."""
        if self.running:
            return None
        exe = find_exe(self._root)
        if not exe:
            return "The overlay program is missing. Reinstall Bind Studio, or run build-overlay.cmd if you run it from source."
        self.save()
        self.refresh()
        try:
            self._proc = subprocess.Popen([exe, self._dir, str(os.getpid())], close_fds=True)
        except OSError as exc:
            return f"The overlay could not start: {exc}"
        return None

    def stop(self) -> None:
        if self.running:
            self.command("quit")
            try:
                self._proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self._proc.terminate()
        self._proc = None
