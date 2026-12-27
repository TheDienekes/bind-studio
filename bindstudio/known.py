"""Controllers Bind Studio knows by their USB id: proper name, kind, and what
each button is called. The list is ``known.json``; tools/make-known.py builds it
from open databases. Button numbers in it are the controller's own (the ones
Windows shows), not the order somebody taught them in.
"""

from __future__ import annotations

import json
import os
from typing import Dict, Optional

PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "known.json")
_list: Optional[Dict[str, dict]] = None

#: names for a controller that is not in the list but does describe its axes
_AXES = {
    "stick": {1: "stick left/right", 2: "stick fwd/back", 6: "stick twist", 7: "slider"},
    "pad": {1: "left stick left/right", 2: "left stick up/down"},
    "wheel": {1: "steering"},
}
_LETTERS = {1: "X axis", 2: "Y axis", 3: "Z axis", 4: "Rx axis", 5: "Ry axis", 6: "Rz axis", 7: "slider", 8: "dial"}


def lookup(vid: int, pid: int) -> dict:
    """``{name, klass, controls}``; empty when the controller is not in the list."""
    global _list
    if _list is None:
        try:
            with open(PATH, encoding="utf-8") as fh:
                _list = json.load(fh)
        except (OSError, ValueError):
            _list = {}
    return _list.get(f"{int(vid or 0):04x}:{int(pid or 0):04x}", {})


def names_for(vid: int, pid: int, klass: str, layout) -> Dict[str, str]:
    """``{"button.3": "bottom button", ...}`` for the controls in a layout that
    still has the controller's own numbering."""
    controls = lookup(vid, pid).get("controls") or {}
    out = {}
    for kind, there in (("axis", layout.axes), ("button", layout.buttons), ("hat", layout.hats)):
        for n in there:
            name = controls.get(f"{kind}.{n}") or (_AXES.get(klass, {}).get(n) or _LETTERS.get(n) if kind == "axis" else None)
            if name:
                out[f"{kind}.{n}"] = name
    return out
