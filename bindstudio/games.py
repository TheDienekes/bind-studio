"""Which game a layout is for.

Three games are known to the app (``profiles.GAMES``). Any other game is just a
name the user picks or types: the layout then feeds the virtual controllers,
and the names of its buttons are the ones typed under Controllers. This module
suggests names: the games Steam has on this PC, and well-known games that take
a joystick or a wheel.
"""

from __future__ import annotations

import os
import re
import sys
from typing import List, Optional

from bindstudio.profiles import GAMES, OTHER

#: well-known games that let you bind a joystick, throttle or wheel in the game
POPULAR = [
    "Arma 3", "Assetto Corsa", "Assetto Corsa Competizione", "BeamNG.drive", "DCS World", "Euro Truck Simulator 2",
    "Falcon BMS", "Farming Simulator 25", "IL-2 Sturmovik: Great Battles", "iRacing", "MechWarrior 5: Mercenaries",
    "Microsoft Flight Simulator 2020", "Microsoft Flight Simulator 2024", "Star Wars: Squadrons", "War Thunder", "X-Plane 12",
]
#: things Steam lists that are not games
_NOT_GAMES = re.compile(r"redistributable|^proton\b|steam linux runtime|steamvr|dedicated server|soundtrack|\bsdk\b|wallpaper engine", re.I)


def clean_name(name: Optional[str]) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[\x00-\x1f]+", " ", str(name or ""))).strip()[:60]


def find(name: Optional[str]) -> tuple:
    """What was picked or typed -> ``(game id, the name to keep)``. A known game
    is recognised by its name, so typing "star citizen" is the same as picking it."""
    name = clean_name(name)
    if name in GAMES:
        return name, ""
    plain = name.casefold()
    for key, info in GAMES.items():
        if key != OTHER and plain == info["label"].casefold():
            return key, ""
    return OTHER, name


def _steam_folder() -> Optional[str]:
    if sys.platform != "win32":
        return None
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as key:
            return os.path.normpath(winreg.QueryValueEx(key, "SteamPath")[0])
    except OSError:
        return None


def _text(path: str) -> str:
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            return fh.read()
    except OSError:
        return ""


def steam_games(steam: Optional[str] = None) -> List[str]:
    """Names of the games Steam has installed. Only reads its small list files."""
    steam = steam or _steam_folder()
    if not steam:
        return []
    folders = [steam] + [p.replace("\\\\", "\\") for p in re.findall(r'"path"\s+"([^"]+)"', _text(os.path.join(steam, "steamapps", "libraryfolders.vdf")))]
    found = set()
    for folder in dict.fromkeys(os.path.normcase(os.path.normpath(f)) for f in folders):
        apps = os.path.join(folder, "steamapps")
        try:
            files = [f for f in os.listdir(apps) if f.startswith("appmanifest_") and f.endswith(".acf")]
        except OSError:
            continue
        for f in files:
            m = re.search(r'"name"\s+"([^"]+)"', _text(os.path.join(apps, f)))
            if m and not _NOT_GAMES.search(m.group(1)):
                found.add(clean_name(m.group(1)))
    return sorted(found, key=str.casefold)


def suggestions(steam: Optional[str] = None) -> dict:
    """``{"known": [...], "here": [...], "popular": [...]}``, no name twice."""
    known = [{"id": k, "label": v["label"], "binds": v["binds"]} for k, v in GAMES.items() if k != OTHER]
    seen = {k["label"].casefold() for k in known}
    here = [n for n in steam_games(steam) if n.casefold() not in seen]
    seen |= {n.casefold() for n in here}
    return {"known": known, "here": here, "popular": [n for n in POPULAR if n.casefold() not in seen]}
