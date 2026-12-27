"""Named profiles.

A profile is one folder under ``profiles/`` holding:

* ``profile.json``  - name, game, where the game reads its binds from
* ``routing.xml``   - the physical -> vJoy routing table (a Joystick Gremlin
                      profile; the engine runs from this alone)
* ``<Preset>.3.0.binds`` - the game's own binds file, for games that have one
                      (Elite). Its stem IS the preset name Elite shows, so a
                      clone or rename rewrites both the filename and the
                      PresetName attribute together.

"Save to game" copies the binds file into the game's folder. "Delete" moves
the folder to ``profiles/_archive/`` - nothing is destroyed.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import time
from dataclasses import dataclass, asdict
from typing import Dict, List, Optional

from hosas.files import replacing, set_aside
from hosas.binds import default_bindings_dir, parse_binds

#: What each supported game needs. ``binds`` = the game has a binds file we
#: write; otherwise the profile is routing-only and you bind vJoy in-game.
GAMES: Dict[str, dict] = {
    "elite-dangerous": {
        "label": "Elite Dangerous",
        "binds": True,
        "suffix": ".3.0.binds",
        "deploy_hint": r"%LOCALAPPDATA%\Frontier Developments\Elite Dangerous\Options\Bindings",
    },
    "star-citizen": {
        "label": "Star Citizen",
        "binds": False,          # bound inside the game; the overlay reads the names back
        "suffix": "",
        "deploy_hint": "",
    },
    "vjoy-only": {
        "label": "Another game",
        "binds": False,
        "suffix": "",
        "deploy_hint": "",
    },
}

#: any game that is not in the list above; the layout keeps its name
OTHER = "vjoy-only"

_BAD = re.compile(r'[\\/:*?"<>|\x00-\x1f]+')
_RESERVED = re.compile(r"(con|prn|aux|nul|com\d|lpt\d)\s*(\.|$)", re.I)
_SUFFIX_RE = re.compile(r"\.\d+\.\d+\.binds$", re.I)


def safe_name(name: str) -> str:
    """A profile name that is also a valid folder / Elite preset name."""
    out = _BAD.sub("-", str(name)).strip(" .")
    out = re.sub(r"\s+", " ", out)[:80].strip(" .")
    if _RESERVED.match(out):                  # Windows keeps these for itself, with any ending
        out = f"Layout {out}"
    return out


class ProfileError(Exception):
    pass


@dataclass
class Profile:
    name: str
    game: str = "elite-dangerous"
    game_name: Optional[str] = None       # what OTHER is called; None = made before 1.2 and never asked
    folder: str = ""
    routing: str = "routing.xml"          # relative to folder, or absolute
    binds: Optional[str] = None           # relative to folder, or absolute, or None
    deploy_to: Optional[str] = None       # folder the game reads binds from
    notes: str = ""
    created: str = ""
    updated: str = ""

    # ---- paths
    def _abs(self, p: Optional[str]) -> Optional[str]:
        if not p:
            return None
        return p if os.path.isabs(p) else os.path.join(self.folder, p)

    @property
    def routing_path(self) -> str:
        return self._abs(self.routing) or ""

    @property
    def binds_path(self) -> Optional[str]:
        return self._abs(self.binds)

    @property
    def game_info(self) -> dict:
        return GAMES.get(self.game, GAMES[OTHER])

    @property
    def game_label(self) -> str:
        return (self.game_name if self.game_info is GAMES[OTHER] else "") or self.game_info["label"]

    @property
    def binds_suffix(self) -> str:
        """``.4.0.binds`` / ``.3.0.binds`` - whatever the current file uses,
        else the game's default. Elite's format generation lives in it."""
        p = self.binds_path
        if p:
            m = _SUFFIX_RE.search(os.path.basename(p))
            if m:
                return m.group(0)
        return self.game_info["suffix"]

    @property
    def preset(self) -> Optional[str]:
        """Elite's preset name = the binds filename stem."""
        p = self.binds_path
        if not p:
            return None
        base = os.path.basename(p)
        suffix = self.binds_suffix
        if suffix and base.lower().endswith(suffix.lower()):
            return base[: -len(suffix)]
        return os.path.splitext(base)[0]

    def deployed_path(self) -> Optional[str]:
        if not self.deploy_to or not self.binds_path:
            return None
        return os.path.join(self.deploy_to, os.path.basename(self.binds_path))

    def selected_presets(self) -> Dict[str, str]:
        """What Elite has selected: StartPreset.start (Horizons, one name) and
        StartPreset.4.start (Odyssey, one name per category)."""
        out = {}
        if not self.deploy_to or not os.path.isdir(self.deploy_to):
            return out
        for fname, label in (("StartPreset.start", "3.0"), ("StartPreset.4.start", "4.0")):
            path = os.path.join(self.deploy_to, fname)
            if os.path.isfile(path):
                try:
                    with open(path, "r", encoding="utf-8", errors="replace") as fh:
                        names = [ln.strip() for ln in fh.read().splitlines() if ln.strip()]
                    out[label] = ", ".join(dict.fromkeys(names)) if names else ""
                except OSError:
                    pass
        return out

    def deploy_status(self) -> dict:
        """Where the game's copy stands relative to this profile's file."""
        if not self.game_info["binds"] or not self.binds_path:
            return {"code": "n/a", "text": "routing only — bind vJoy inside the game"}
        if not self.deploy_to:
            return {"code": "no-folder", "text": "game folder not set"}
        if not os.path.isdir(self.deploy_to):
            return {"code": "no-folder", "text": "game folder not found"}
        target = self.deployed_path()
        if not os.path.isfile(target):
            return {"code": "missing", "text": "not saved to the game yet"}
        try:
            same = _same_file(self.binds_path, target)
        except OSError:
            same = False
        if same:
            age = _age(os.path.getmtime(target))
            return {"code": "synced", "text": f"game has this exact version · saved {age}"}
        return {"code": "stale", "text": "game folder has a DIFFERENT copy — Save to game to update it"}

    # ---- persistence
    def to_dict(self) -> dict:
        d = asdict(self)
        d.pop("folder", None)
        return d

    @classmethod
    def from_folder(cls, folder: str) -> "Profile":
        with open(os.path.join(folder, "profile.json"), "r", encoding="utf-8") as fh:
            data = json.load(fh)
        data["folder"] = folder
        known = {f for f in cls.__dataclass_fields__}  # type: ignore[attr-defined]
        return cls(**{k: v for k, v in data.items() if k in known})

    def save(self, touch: bool = True) -> None:
        if touch:
            self.updated = _now()
        os.makedirs(self.folder, exist_ok=True)
        with replacing(os.path.join(self.folder, "profile.json")) as fh:
            json.dump(self.to_dict(), fh, indent=2)

    def summary(self) -> dict:
        return {
            "name": self.name, "game": self.game, "game_label": self.game_label,
            "has_binds": bool(self.binds_path), "preset": self.preset,
            "folder": self.folder, "routing": self.routing_path, "binds": self.binds_path,
            "deploy_to": self.deploy_to, "deploy_hint": self.game_info["deploy_hint"],
            "deploy_status": self.deploy_status(), "updated": self.updated,
            "updated_age": _age_iso(self.updated),
        }


class ProfileStore:
    """All profiles under one root, plus which one is active."""

    def __init__(self, root: str):
        self.root = root
        self.archive_dir = os.path.join(root, "_archive")
        self._state_path = os.path.join(root, "active.json")

    # ---- listing
    def list(self) -> List[Profile]:
        out = []
        if not os.path.isdir(self.root):
            return out
        for entry in sorted(os.listdir(self.root), key=str.lower):
            folder = os.path.join(self.root, entry)
            if entry.startswith("_") or not os.path.isfile(os.path.join(folder, "profile.json")):
                continue
            try:
                out.append(Profile.from_folder(folder))
            except (OSError, ValueError, TypeError):
                continue
        return out

    def repair(self) -> List[str]:
        """Folders whose profile.json is lost or damaged, but that still hold a
        layout, get a new one made from the files. Returns their names. Only at
        start: a layout being made has no profile.json yet either."""
        done = []
        if not os.path.isdir(self.root):
            return done
        for entry in sorted(os.listdir(self.root), key=str.lower):
            folder = os.path.join(self.root, entry)
            if entry.startswith("_") or not os.path.isfile(os.path.join(folder, "routing.xml")):
                continue
            try:
                Profile.from_folder(folder)
                continue
            except (OSError, ValueError, TypeError):
                pass
            if os.path.isfile(os.path.join(folder, "profile.json")):
                set_aside(os.path.join(folder, "profile.json"))
            binds = next((f for f in sorted(os.listdir(folder)) if f.lower().endswith(".binds")), None)
            Profile(name=entry, game="elite-dangerous" if binds else "vjoy-only", folder=folder, binds=binds, created=_now()).save()
            done.append(entry)
        return done

    def get(self, name: str) -> Profile:
        for p in self.list():
            if p.name.lower() == str(name).lower():
                return p
        raise ProfileError(f"no profile called {name!r}")

    def exists(self, name: str) -> bool:
        return any(p.name.lower() == safe_name(name).lower() for p in self.list())

    @property
    def active_name(self) -> Optional[str]:
        try:
            with open(self._state_path, "r", encoding="utf-8") as fh:
                return json.load(fh).get("active")
        except (OSError, ValueError):
            return None

    def active(self) -> Optional[Profile]:
        profiles = self.list()
        if not profiles:
            return None
        want = self.active_name
        for p in profiles:
            if want and p.name == want:
                return p
        self.set_active(profiles[0].name)
        return profiles[0]

    def set_active(self, name: str) -> Profile:
        p = self.get(name)
        os.makedirs(self.root, exist_ok=True)
        with replacing(self._state_path) as fh:
            json.dump({"active": p.name}, fh)
        return p

    # ---- creating
    def _folder_for(self, name: str) -> str:
        return os.path.join(self.root, safe_name(name))

    def create(self, name: str, game: str, routing_from: str,
               binds_from: Optional[str] = None, keep_binds: bool = True,
               deploy_to: Optional[str] = None, notes: str = "", game_name: str = "") -> Profile:
        """A new profile from existing files (copied in, never linked).

        ``keep_binds=False`` strips every vJoy binding from the copied binds
        file so a new game profile starts empty but structurally complete.
        """
        name = safe_name(name)
        if not name:
            raise ProfileError("a profile needs a name")
        if self.exists(name):
            raise ProfileError(f"a profile called {name!r} already exists")
        if game not in GAMES:
            raise ProfileError(f"unknown game {game!r}")
        if not os.path.isfile(routing_from):
            raise ProfileError(f"routing file not found: {routing_from}")
        folder = self._folder_for(name)
        os.makedirs(folder, exist_ok=False)
        shutil.copy2(routing_from, os.path.join(folder, "routing.xml"))
        p = Profile(name=name, game=game, game_name=game_name, folder=folder, routing="routing.xml",
                    notes=notes, created=_now())
        info = GAMES[game]
        if info["binds"]:
            if not binds_from or not os.path.isfile(binds_from):
                raise ProfileError(f"{info['label']} needs a binds file to start from")
            fname = name + info["suffix"]
            _copy_binds_as(binds_from, os.path.join(folder, fname), preset=name,
                           strip=not keep_binds)
            p.binds = fname
            p.deploy_to = deploy_to or default_bindings_dir()
        p.save()
        if self.active_name is None:
            self.set_active(p.name)
        return p

    def clone(self, src_name: str, new_name: str) -> Profile:
        src = self.get(src_name)
        new_name = safe_name(new_name)
        if not new_name:
            raise ProfileError("a profile needs a name")
        if self.exists(new_name):
            raise ProfileError(f"a profile called {new_name!r} already exists")
        folder = self._folder_for(new_name)
        os.makedirs(folder, exist_ok=False)
        shutil.copy2(src.routing_path, os.path.join(folder, "routing.xml"))
        p = Profile(name=new_name, game=src.game, game_name=src.game_name, folder=folder, routing="routing.xml",
                    deploy_to=src.deploy_to, notes=src.notes, created=_now())
        if src.binds_path and os.path.isfile(src.binds_path):
            fname = new_name + src.binds_suffix
            _copy_binds_as(src.binds_path, os.path.join(folder, fname), preset=new_name)
            p.binds = fname
        p.save()
        return p

    def rename(self, name: str, new_name: str) -> Profile:
        """Rename in place: folder, binds filename and PresetName all follow."""
        p = self.get(name)
        new_name = safe_name(new_name)
        if not new_name:
            raise ProfileError("a profile needs a name")
        if new_name == p.name:
            return p
        if new_name.lower() != p.name.lower() and self.exists(new_name):
            raise ProfileError(f"a profile called {new_name!r} already exists")
        was_active = self.active_name == p.name
        new_folder = self._folder_for(new_name)
        # binds file inside the folder follows the name (and its PresetName)
        if p.binds and not os.path.isabs(p.binds):
            old = p.binds_path
            fname = new_name + p.binds_suffix
            if old and os.path.isfile(old):
                _copy_binds_as(old, os.path.join(p.folder, fname), preset=new_name)
                if os.path.abspath(old) != os.path.abspath(os.path.join(p.folder, fname)):
                    os.remove(old)
            p.binds = fname
        if os.path.abspath(new_folder) != os.path.abspath(p.folder):
            os.rename(p.folder, new_folder)
            p.folder = new_folder
        p.name = new_name
        p.save()
        if was_active:
            self.set_active(new_name)
        return p

    def set_game(self, name: str, game: str, game_name: str = "") -> Profile:
        """Say which game this layout is for. Elite's layouts hold Elite's own
        file, so they can't become another game's, or the other way round."""
        p = self.get(name)
        if game not in GAMES:
            raise ProfileError(f"unknown game {game!r}")
        if GAMES[game]["binds"] != p.game_info["binds"]:
            other = GAMES[game]["label"] if GAMES[game]["binds"] else p.game_label
            raise ProfileError(f"{other} keeps its binds in a file of its own, so it needs its own layout. Make a new one instead.")
        p.game, p.game_name = game, game_name
        p.save()
        return p

    def delete(self, name: str) -> str:
        """Move the profile to _archive/<name>.<stamp>. Returns the new path."""
        p = self.get(name)
        if len(self.list()) <= 1:
            raise ProfileError("that is the only profile — clone or create another before deleting it")
        os.makedirs(self.archive_dir, exist_ok=True)
        dest = os.path.join(self.archive_dir, f"{os.path.basename(p.folder)}.{_stamp()}")
        shutil.move(p.folder, dest)
        if self.active_name == p.name:
            remaining = self.list()
            if remaining:
                self.set_active(remaining[0].name)
        return dest

    # ---- paths & deploy
    def set_paths(self, name: str, routing: Optional[str] = None,
                  binds: Optional[str] = None, deploy_to: Optional[str] = None) -> Profile:
        p = self.get(name)
        if routing:
            if not os.path.isfile(routing):
                raise ProfileError(f"not a file: {routing}")
            p.routing = _relative_if_inside(routing, p.folder)
        if binds:
            if not os.path.isfile(binds):
                raise ProfileError(f"not a file: {binds}")
            p.binds = _relative_if_inside(binds, p.folder)
        if deploy_to is not None:
            p.deploy_to = deploy_to or None
        p.save()
        return p

    def pull(self, name: str) -> dict:
        """The reverse of deploy: take the game's copy of this preset (edited
        in-game) into the profile, keeping a backup of ours."""
        p = self.get(name)
        if not p.game_info["binds"] or not p.binds_path:
            raise ProfileError("this profile has no game binds file")
        target = p.deployed_path()
        if not target or not os.path.isfile(target):
            raise ProfileError("the game folder has no copy of this preset to pull")
        if _same_file(p.binds_path, target):
            return {"source": target, "changed": False}
        _must_read(target, "The game's copy of these bindings is damaged, so yours was kept. Press Save to game to put yours back.")
        archive = os.path.join(p.folder, "archive")
        os.makedirs(archive, exist_ok=True)
        backup = os.path.join(archive, os.path.basename(p.binds_path) + "." + _stamp() + ".bak")
        shutil.copy2(p.binds_path, backup)
        shutil.copy2(target, p.binds_path)
        p.save()
        return {"source": target, "changed": True, "backup": backup}

    def deploy(self, name: str) -> dict:
        """Copy the binds file into the game's folder (backing up what was there)."""
        p = self.get(name)
        if not p.game_info["binds"] or not p.binds_path:
            raise ProfileError("this profile has no game binds file to save")
        if not p.deploy_to:
            raise ProfileError("set the game folder first")
        if not os.path.isdir(p.deploy_to):
            raise ProfileError(f"game folder not found: {p.deploy_to}")
        _must_read(p.binds_path, "The bindings of this layout are damaged, so the game's copy was left alone.")
        target = p.deployed_path()
        backup = None
        if os.path.isfile(target) and not _same_file(p.binds_path, target):
            backup = target + "." + _stamp() + ".bak"
            shutil.copy2(target, backup)
        shutil.copy2(p.binds_path, target)
        return {"target": target, "backup": backup, "preset": p.preset}


# ------------------------------------------------------------------ helpers

def _copy_binds_as(src: str, dst: str, preset: str, strip: bool = False) -> None:
    """Copy a .binds file under a new preset name (PresetName follows the
    filename stem, as Elite requires). ``strip`` empties every vJoy binding."""
    with open(src, "r", encoding="utf-8", newline="") as fh:
        text = fh.read()
    text, n = re.subn(r'(<Root\b[^>]*\bPresetName=")[^"]*(")',
                      lambda m: m.group(1) + _xml_attr(preset) + m.group(2), text, count=1)
    if n == 0:
        raise ProfileError(f"{os.path.basename(src)} has no <Root PresetName=...>")
    if strip:
        text = re.sub(r'<(Primary|Secondary|Binding)\s+Device="vJoy"(?:\s+\w+="[^"]*")*\s*/>',
                      lambda m: f'<{m.group(1)} Device="{{NoDevice}}" Key="" />', text)
    with replacing(dst, newline="") as fh:
        fh.write(text)


def _must_read(path: str, sentence: str) -> None:
    try:
        parse_binds(path)
    except Exception as exc:
        raise ProfileError(sentence) from exc


def _xml_attr(s: str) -> str:
    return s.replace("&", "&amp;").replace('"', "&quot;").replace("<", "&lt;")


def _relative_if_inside(path: str, folder: str) -> str:
    path = os.path.abspath(path)
    folder = os.path.abspath(folder)
    try:
        rel = os.path.relpath(path, folder)
    except ValueError:            # different drive on Windows
        return path
    return path if rel.startswith("..") else rel


def _same_file(a: str, b: str) -> bool:
    if os.path.getsize(a) != os.path.getsize(b):
        return False
    with open(a, "rb") as fa, open(b, "rb") as fb:
        return fa.read() == fb.read()


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def _stamp() -> str:
    return time.strftime("%Y%m%d-%H%M%S")


def _age(mtime: float) -> str:
    s = max(0, int(time.time() - mtime))
    if s < 90:
        return "just now"
    if s < 3600:
        return f"{s // 60} min ago"
    if s < 86400:
        return f"{s // 3600} h ago"
    return f"{s // 86400} d ago"


def _age_iso(iso: str) -> str:
    if not iso:
        return ""
    try:
        t = time.mktime(time.strptime(iso, "%Y-%m-%dT%H:%M:%S"))
    except ValueError:
        return ""
    return _age(t)
