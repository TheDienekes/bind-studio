"""BindStudio — native window around the engine.

    python -m bindstudio

pywebview puts a real Windows window (WebView2) around ui/index.html and
exposes the Api class below to it as window.pywebview.api. The engine runs on
its own thread; the page polls state() about 30 times a second.

Needs:  pip install pywebview hidapi      (both MIT)
Plus vJoy installed. HidHide's cloak must be OFF, or this process whitelisted
— and Store Python cannot be whitelisted, so for daily use install Python
from python.org and whitelist that python.exe (or the PyInstaller exe later).
"""

from __future__ import annotations

import filecmp
import json
import os
import re
import shutil
import sys
import threading
import time
import traceback
from typing import Optional

HERE = os.path.dirname(os.path.abspath(__file__))


def _seed_data_dir(dest: str) -> None:
    """First run of an installed exe: copy the bundled seed (example
    routing/binds, the shared VelocityOne layout) into the data folder.
    Never overwrites anything already there."""
    src = os.path.join(getattr(sys, "_MEIPASS", ""), "seed")
    if not os.path.isdir(src):
        return
    for base, _dirs, files in os.walk(src):
        rel = os.path.relpath(base, src)
        out = os.path.join(dest, rel) if rel != "." else dest
        os.makedirs(out, exist_ok=True)
        for f in files:
            target = os.path.join(out, f)
            if not os.path.exists(target):
                shutil.copy2(os.path.join(base, f), target)


#: A new user's settings: no controllers yet, setup adds them. 32 buttons is
#: what the installed vJoy gives each device, and all that Elite reads.
FIRST_SETTINGS = '''# Bind Studio settings. The app writes this file; you can edit it too.

[vjoy]
device_id = 1
axes = 8
buttons = 32
povs = 1

[elite]
button_limit = 32
device_aliases = ["vJoy", "vJoy Device"]
'''


def _say(exc: Exception) -> str:
    """An error for the screen. Ours are written as sentences; the rest keep
    their name, which is what a bug report needs."""
    ours = isinstance(exc, (ValueError, RuntimeError)) or type(exc).__module__.split(".")[0] in ("bindstudio", "hosas", "zipfile")
    return str(exc) if ours and str(exc) else f"{type(exc).__name__}: {exc}"


def _first_settings(path: str) -> None:
    """A fresh install has no settings file, and naming a controller adds to it."""
    if not os.path.exists(path):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with replacing(path) as fh:
            fh.write(FIRST_SETTINGS)


def _keep_settings(path: str, cfg) -> None:
    """Keep a copy of settings that work, for the day the file is damaged."""
    kept = path + ".good"
    try:
        if cfg.devices and not (os.path.isfile(kept) and filecmp.cmp(path, kept, shallow=False)):
            shutil.copyfile(path, kept)
    except OSError:                               # a read-only folder: no copy then
        pass


def _load_settings(path: str, tell) -> object:
    """Read the settings file. A damaged one is set aside, and the copy kept
    from the last start that worked takes its place. ``tell`` gets a sentence."""
    kept = path + ".good"
    try:
        cfg = load_config(path)
        if cfg.devices or os.path.getsize(path):
            _keep_settings(path, cfg)
            return cfg
        problem = "empty"
    except (ValueError, TypeError, AttributeError, KeyError):
        problem = "damaged"
    aside = set_aside(path)
    try:
        cfg = load_config(kept) if os.path.isfile(kept) else None
    except (ValueError, TypeError, AttributeError, KeyError):
        cfg = None
    if cfg is not None and cfg.devices:
        shutil.copyfile(kept, path)
        tell(f"Your settings file was {problem}, so the copy from the last good start is back. "
             f"The {problem} one is kept as {os.path.basename(aside)}.")
    else:
        _first_settings(path)
        tell(f"Your settings file was {problem} and there was no copy of it. Name your controllers again under Controllers. "
             f"The {problem} one is kept as {os.path.basename(aside)}.")
    return load_config(path)


def _find_root() -> str:
    r"""The data folder (hosas.toml, profiles/, bindstudio/layouts/).
    Running from source: the package's parent. Frozen into an exe (PyInstaller,
    so HidHide can whitelist it): BINDSTUDIO_HOME, else the nearest folder
    above the exe that holds hosas.toml (the dev tree), else - an installed
    copy under Program Files, which is read-only - %LOCALAPPDATA%\BindStudio,
    seeded from the bundled examples on first run."""
    if getattr(sys, "frozen", False):
        env = os.environ.get("BINDSTUDIO_HOME")
        if env and os.path.isdir(env):
            return env
        here = os.path.dirname(os.path.abspath(sys.executable))
        probe = here
        for _ in range(4):
            if os.path.isfile(os.path.join(probe, "hosas.toml")):
                return probe
            probe = os.path.dirname(probe)
        data = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "BindStudio")
        os.makedirs(data, exist_ok=True)
        _seed_data_dir(data)
        return data
    return os.path.dirname(HERE)


ROOT = _find_root()
sys.path.insert(0, ROOT)

from bindstudio.engine.descriptor import layout_from  # noqa: E402
from bindstudio.engine.hid_reader import VELOCITYONE, HidError, Stick, enumerate_controllers, enumerate_sticks  # noqa: E402
from bindstudio.engine.layout import Calibrator, ReportLayout, calibration_steps, relearn_steps  # noqa: E402
from hosas.files import replacing, set_aside  # noqa: E402
from bindstudio.engine.router import Router, load_config, routes_from_profile  # noqa: E402
from bindstudio.engine.vjoy_out import VJoy, VJoyError  # noqa: E402
from bindstudio.engine import editor  # noqa: E402
from bindstudio import games as game_list  # noqa: E402
from bindstudio.profiles import GAMES, OTHER, ProfileError, ProfileStore  # noqa: E402
from bindstudio.devices import Registry, add_role_to_config, class_of, device_key, forget_removed, remove_role, role_name, role_word, title_of, ROLE_WORDS  # noqa: E402
from bindstudio import devicemap, known  # noqa: E402
from bindstudio import overlay as overlay_files, starcitizen  # noqa: E402
from bindstudio import updates  # noqa: E402
from bindstudio.share import _labels_for  # noqa: E402
from hosas import names  # noqa: E402

#: How many controls the teach screen expects per device class (skip what a
#: given model lacks). Sticks/throttles: the VelocityOne-sized default.
CAPS_BY_CLASS = {
    "stick": {"axes": 8, "buttons": 32, "hats": 1},
    "throttle": {"axes": 8, "buttons": 32, "hats": 1},
    "pedals": {"axes": 4, "buttons": 4, "hats": 0},
    "wheel": {"axes": 6, "buttons": 24, "hats": 1},
    "panel": {"axes": 2, "buttons": 32, "hats": 0},
    "pad": {"axes": 6, "buttons": 16, "hats": 1},
    "other": {"axes": 8, "buttons": 32, "hats": 1},
}

#: the name of a layout that came from the controller, not from teaching
SELF_DESCRIBED = "from the controller"

LAYOUT_DIR = os.path.join(ROOT, "bindstudio", "layouts")
#: Shared layout (one model) - the fallback when a stick has no file of its own.
LAYOUT_PATH = os.path.join(LAYOUT_DIR, "velocityone.json")


def layout_path_for(role: str) -> str:
    """Each stick gets its own layout file: the same model can number its
    buttons differently per stick (VelocityOne orientation setting)."""
    return os.path.join(LAYOUT_DIR, f"velocityone-{role.upper()}.json")
UI_PATH = os.path.join(HERE, "ui", "index.html")
DEFAULT_PROFILE = os.path.join(ROOT, "examples", "HOSAS-EliteDangerous.xml")
DEFAULT_BINDS = os.path.join(ROOT, "examples", "HOSAS.3.0.binds")
#: which id is which hand in DEFAULT_PROFILE
STARTER_DEVICES = os.path.join(ROOT, "examples", "devices.json")
PROFILES_DIR = os.path.join(ROOT, "profiles")
APP_VERSION = "1.3.0"
#: Name of the profile created from the examples on first run. "HOSAS" keeps
#: the binds file called HOSAS.3.0.binds - the preset Elite already knows.
FIRST_PROFILE = "HOSAS"

AXIS_NAMES = dict(names.DEFAULT_AXIS)
#: The two buttons the panel legend pins down unambiguously, used to place
#: the whole button field (see layout.learn_button_field).
BUTTON_NAMES = {1: "button 1 — the A button in the LEFT-hand cluster on the base",
                8: "button 8 — the Y button in the RIGHT-hand cluster on the base"}


class Api:
    """Everything the page can call. Every method returns plain JSON-able data
    and never raises — errors come back as {"error": "..."} so the UI can show
    them instead of dying silently.

    Every data attribute is underscore-prefixed on purpose. pywebview walks
    the PUBLIC attributes of this object to expose nested namespaces to
    JavaScript; handing it the Window (a .NET form) or the vJoy DLL (ctypes,
    infinite attribute space) sends it into unbounded recursion. Methods only.
    """

    def __init__(self, config_path: Optional[str] = None):
        path = config_path or os.path.join(ROOT, "hosas.toml")
        _first_settings(path)
        self._config_path = config_path
        #: sentences about damaged files that were put right, shown once
        self._notices: list = []
        self._refit = False                 # the layout was replaced and must be made to fit
        self._cfg = _load_settings(path, self._notices.append)
        self._layouts = {}
        for d in self._cfg.devices:
            self._layouts[d.role] = self._load_layout(d.role)
        self._vjoys = {d: VJoy(d) for d in self._cfg.vjoy_ids()}
        self._vjoy_error: Optional[str] = None
        self._sticks = {}
        self._stick_errors = {}
        self._overlay = overlay_files.Overlay(ROOT, self._overlay_layout)
        self._overlay_error: Optional[str] = None
        self._overlay_names: dict = {}
        self._overlay_stop = threading.Event()
        self._overlay_lock = threading.RLock()
        self._router: Optional[Router] = None
        self._calibrator: Optional[Calibrator] = None
        self._calibrating_role: Optional[str] = None
        self._scratch: Optional[ReportLayout] = None
        self._maps = devicemap.Maps(os.path.join(ROOT, "bindstudio", "devices", "maps"))
        self._registry = Registry(os.path.join(ROOT, "bindstudio", "devices", "registry.json"))
        self._plugged: set = set()          # keys of the last scan
        self._watcher = None                # Watcher while the naming screen is open
        self._store = ProfileStore(PROFILES_DIR)
        self._profile = None
        self._profile_path = DEFAULT_PROFILE
        self._binds_path: Optional[str] = DEFAULT_BINDS
        self._profile_error: Optional[str] = None
        self._bootstrap_profiles()
        self._routes = []
        self._join_summary = {}
        self._window = None
        self._started = lambda: None        # the page is up; studio.main() stops its watch on the start
        self._restart_args: list = []
        self._updates = updates.Updates(ROOT, APP_VERSION, self._close_for_update)
        self._capture_base = None
        self._last_flips = []
        self._lock = threading.Lock()
        self._visible_cache = ([], 0.0)     # (serials, when) - hid.enumerate is slow
        self._vjoy_info_cache = {}

    # ------------------------------------------------------------ layouts

    def _load_layout(self, role: str) -> ReportLayout:
        """This device's own layout; a VelocityOne without one borrows the
        shared VelocityOne file; any other model starts empty (calibrate)."""
        dev = next((d for d in self._cfg.devices if d.role == role), None)
        same_model = dev is None or not dev.vid or (dev.vid, dev.pid) == VELOCITYONE
        paths = [layout_path_for(role)] + ([LAYOUT_PATH] if same_model else [])
        for path in paths:
            if os.path.isfile(path):
                try:
                    lay = ReportLayout.load(path)
                except (ValueError, TypeError, AttributeError, KeyError):
                    aside = set_aside(path)
                    self._notices.append(f"What {role_word(role)} was taught was damaged and is kept as {os.path.basename(aside)}. "
                                         "If its buttons look wrong now, teach it again under Controllers.")
                    continue
                if lay.name != SELF_DESCRIBED:
                    lay.name = f"velocityone-{role}" if same_model else f"layout-{role}"
                return lay
        return ReportLayout(f"velocityone-{role}" if same_model else f"layout-{role}")

    def _read_from_device(self, role: str) -> bool:
        """No layout for this device yet: take the one it describes itself, and
        name its controls when it is a model we know. True when that worked."""
        stick = self._sticks.get(role)
        layout = self._layout_of(role)
        described = getattr(stick, "descriptor", b"")
        if layout.axes or layout.buttons or not described:
            return False
        layout = layout_from(described, SELF_DESCRIBED)
        if layout is None:
            return False
        try:
            os.makedirs(LAYOUT_DIR, exist_ok=True)
            layout.save(layout_path_for(role))
        except OSError:                          # a full disk: it is read again next time
            pass
        self._layouts[role] = layout
        if self._router:
            self._router.set_layout(role, layout)
        self._name_controls(role, self._known_names(role))
        return True

    def _known_names(self, role: str) -> dict:
        """What this model's controls are called, by the numbers they have here."""
        dev = self._device(role)
        native = layout_from(getattr(self._sticks.get(role), "descriptor", b""))
        if native is None or not known.lookup(*self._ids(dev)).get("controls") and self._layout_of(role).name != SELF_DESCRIBED:
            return {}
        out = {}
        for ident, name in known.names_for(*self._ids(dev), self._klass(dev), native).items():
            here = self._moved_to(ident, native, self._layout_of(role))
            if here:
                out[here] = name
        return out

    @staticmethod
    def _moved_to(ident: str, there, here) -> Optional[str]:
        """"button.5" in one layout -> the number the same button has in another."""
        kind, _, number = ident.partition(".")
        key = devicemap.key_of(there, kind, int(number))
        found = devicemap.find(here, key) if key else None
        return f"{found[0]}.{found[1]}" if found else None

    def _name_controls(self, role: str, names: dict) -> None:
        from hosas.config import add_labels
        if add_labels(self._config_path or os.path.join(ROOT, "hosas.toml"), role, names):
            self._cfg = load_config(self._config_path)

    @staticmethod
    def _klass(dev) -> str:
        vid, pid = dev.vid or VELOCITYONE[0], dev.pid or VELOCITYONE[1]
        return class_of(vid, pid, dev.name or "")

    def _layout_of(self, role: str) -> ReportLayout:
        if role not in self._layouts:
            self._layouts[role] = self._load_layout(role)
        return self._layouts[role]

    @property
    def _layout(self) -> ReportLayout:
        """Any layout, for capability checks (is anything calibrated at all)."""
        best = None
        for lay in self._layouts.values():
            if best is None or len(lay.axes) + len(lay.buttons) > len(best.axes) + len(best.buttons):
                best = lay
        return best if best is not None else ReportLayout("velocityone")

    # ------------------------------------------------------------ profiles

    def _bootstrap_profiles(self) -> None:
        """First run: turn the example files into the first real profile."""
        try:
            for name in self._store.repair():
                self._notices.append(f'The details of the layout "{name}" were damaged and have been rebuilt from its files.')
            if not self._store.list():
                if os.path.isfile(DEFAULT_PROFILE):
                    self._store.create(FIRST_PROFILE, "elite-dangerous", DEFAULT_PROFILE,
                                       binds_from=DEFAULT_BINDS if os.path.isfile(DEFAULT_BINDS) else None,
                                       notes="created from examples/ on first run")
            self._name_old_games()
            active = self._store.active()
            if active is not None:
                self._use(active)
        except Exception as exc:              # keep the app usable on the example files
            self._profile_error = _say(exc)

    def _name_old_games(self) -> None:
        """Before 1.2 every game without a binds file was "Other game", and it
        showed Star Citizen's names whenever Star Citizen was installed. The
        layout in use becomes Star Citizen's, so nothing it shows changes. The
        others may be for any game, so they wait for the person to say."""
        active = self._store.active()
        for p in self._store.list():
            if p.game != OTHER or p.game_name is not None:
                continue
            p.game_name, source = "", overlay_files.read_names(p.folder)["source"]
            if source == "star-citizen" or source == "auto" and active and p.name == active.name and self._sc_file():
                p.game = "star-citizen"
            p.save(touch=False)

    def _use(self, profile) -> None:
        self._profile = profile
        self._profile_path = profile.routing_path
        self._binds_path = profile.binds_path if profile.game_info["binds"] else None

    def _profile_state(self) -> dict:
        try:
            self._adopt_default_game_folder()
            return {
                "profile_info": self._profile.summary() if self._profile else None,
                "profiles": [p.summary() for p in self._store.list()],
                "games": [{"id": k, "label": v["label"], "binds": v["binds"]} for k, v in GAMES.items()],
                "profile_error": self._profile_error,
            }
        except Exception as exc:
            return {"profile_info": None, "profiles": [], "games": [], "profile_error": str(exc)}

    def _adopt_default_game_folder(self) -> None:
        """A profile with no game folder takes the standard one the moment it
        exists (Elite creates it on first run), so nobody has to Change… it."""
        p = self._profile
        if p is None or p.deploy_to or not p.game_info["binds"]:
            return
        from hosas.binds import default_bindings_dir
        found = default_bindings_dir()
        if found:
            try:
                self._use(self._store.set_paths(p.name, deploy_to=found))
            except Exception:
                pass

    def _switch(self, profile) -> dict:
        """Make ``profile`` the one the engine runs and the editor edits."""
        self._store.set_active(profile.name)
        self._use(profile)
        self._load_routes(self._profile_path)
        return {**self.state(), "ok": True}

    def profile_select(self, name: str) -> dict:
        try:
            return self._switch(self._store.get(name))
        except Exception as exc:
            return {"error": _say(exc)}

    def profile_new(self, name: str, game: str, keep_binds: bool = True) -> dict:
        """New profile for ``game`` (one of GAMES, or any name the user typed),
        starting from the current profile's routing (the physical -> vJoy table
        is about the sticks, not the game)."""
        try:
            src = self._profile
            game, game_name = game_list.find(game)
            p = self._store.create(
                name, game, src.routing_path if src else DEFAULT_PROFILE,
                binds_from=(src.binds_path if src and src.binds_path else DEFAULT_BINDS),
                keep_binds=bool(keep_binds), game_name=game_name,
                deploy_to=(src.deploy_to if src and src.game == game else None))
            st = self._switch(p)
            if not p.game_info["binds"]:                 # "any game": the whole stick, 1:1
                filled = self.fill_vjoy()
                if filled.get("added"):
                    st = filled
                    st["note"] = f"new routing-only profile — {len(filled['added'])} extra control(s) routed so the game sees every button and axis 1:1"
            return st
        except Exception as exc:
            return {"error": _say(exc)}

    def games(self) -> dict:
        """What the "which game?" list suggests: the known ones, the ones on this PC, popular ones."""
        try:
            return game_list.suggestions()
        except Exception as exc:
            return {"error": _say(exc)}

    def profile_set_game(self, game: str) -> dict:
        """This layout is for another game: a known one, or any name typed."""
        try:
            if not self._profile:
                return {"error": "make a layout first"}
            self._use(self._store.set_game(self._profile.name, *game_list.find(game)))
            return {**self.state(), "ok": True}
        except Exception as exc:
            return {"error": _say(exc)}

    def layout_fit(self) -> dict:
        """End of setup: make the layout belong to the controllers just named.

        The starter layout was made on two VelocityOnes, so it knows them by
        their ids and nobody else's. Untouched, it is rewritten once for the
        controllers that are here: a VelocityOne in the left or right hand
        takes over what that hand does, everything else starts empty, and every
        control reaches its own virtual controller under its own number. After
        that, or with any other layout, only a controller without a single
        route is added. Nothing anyone set up is changed."""
        try:
            if self._profile is None or not self._cfg.devices:
                return self.state()
            roles = {d.role: d for d in self._cfg.devices}
            starter = os.path.isfile(DEFAULT_PROFILE) and filecmp.cmp(DEFAULT_PROFILE, self._profile_path, shallow=False)
            if starter:
                self._adopt_starter(roles)
            spec, template = self._spec()
            if starter:
                spec.vjoy_device_id = min(self._cfg.vjoy_ids())
                spec.entries = [e for e in spec.entries if e.device in roles]
                for e in spec.entries:
                    dev = self._cfg.vjoy_for_role(e.device)
                    e.device_id = 0 if dev == spec.vjoy_device_id else dev
                    e.vjoy = e.input_id
            have = set() if starter else {e.device for e in spec.entries}
            added = [x for d in roles.values() if d.role not in have for x in self._fill_one_to_one(spec, d.role)]
            if starter or added:
                self._write(spec, template)
            else:
                self._load_routes(self._profile_path)      # the names may be new
            return {**self.state(), "ok": True}
        except Exception as exc:
            return {"error": _say(exc)}

    def _adopt_starter(self, roles: dict) -> None:
        """Put our ids where the starter layout has the ids it was made with."""
        try:
            with open(STARTER_DEVICES, "r", encoding="utf-8") as fh:
                ids = json.load(fh)
        except (OSError, ValueError):
            return
        with open(self._profile_path, "r", encoding="utf-8") as fh:
            text = fh.read()
        for role, guid in ids.items():
            d = roles.get(role)
            if d is not None and (d.vid or VELOCITYONE[0], d.pid or VELOCITYONE[1]) == VELOCITYONE:
                text = re.sub(re.escape(guid), d.guid, text, flags=re.I)
        with replacing(self._profile_path) as fh:
            fh.write(text)

    def profile_clone(self, new_name: str) -> dict:
        try:
            return self._switch(self._store.clone(self._profile.name, new_name))
        except Exception as exc:
            return {"error": _say(exc)}

    def profile_rename(self, new_name: str) -> dict:
        try:
            return self._switch(self._store.rename(self._profile.name, new_name))
        except Exception as exc:
            return {"error": _say(exc)}

    def profile_delete(self) -> dict:
        """Archive (never destroy) the current profile, then switch to another."""
        try:
            gone = self._profile.name
            dest = self._store.delete(gone)
            st = self._switch(self._store.active())
            st["note"] = f"{gone} moved to {dest}"
            return st
        except Exception as exc:
            return {"error": _say(exc)}

    def profile_deploy(self) -> dict:
        """Save to game: copy the binds file where the game reads it."""
        try:
            res = self._store.deploy(self._profile.name)
            self._use(self._store.get(self._profile.name))
            st = self.state()
            st["ok"] = True
            st["note"] = (f"saved {os.path.basename(res['target'])} to the game folder"
                          + (f" (previous copy kept as {os.path.basename(res['backup'])})" if res["backup"] else "")
                          + f" — in Elite pick the preset '{res['preset']}' under Options › Controls")
            return st
        except Exception as exc:
            return {"error": _say(exc)}

    def game_check(self) -> dict:
        """Everything that decides whether the game sees what the app sends:
        game folder, the file the game has vs this profile, DeviceIndex in it,
        which preset the game has selected, vJoy device capabilities."""
        try:
            p = self._profile
            if p is None:
                return {"error": "no profile"}
            checks = []

            def add(ok, what, detail="", fix=""):
                checks.append({"ok": ok, "what": what, "detail": detail, "fix": fix})

            if not p.game_info["binds"]:
                add(None, "routing-only profile", "the game reads vJoy directly; bind inside the game")
                return {"ok": True, "checks": checks}
            # game folder
            if not p.deploy_to or not os.path.isdir(p.deploy_to):
                add(False, "game folder", "not set / not found", "Change… and pick Elite's Bindings folder, then Save to game")
                return {"ok": True, "checks": checks}
            add(True, "game folder", p.deploy_to)
            # deployed copy
            target = p.deployed_path()
            if not target or not os.path.isfile(target):
                add(False, "binds in game folder", f"{os.path.basename(target or '')} is not there",
                    "Save to game")
                deployed_text = None
            else:
                with open(target, "r", encoding="utf-8", errors="replace") as fh:
                    deployed_text = fh.read()
                with open(p.binds_path, "r", encoding="utf-8", errors="replace") as fh:
                    mine = fh.read()
                same = deployed_text == mine
                add(same, "game has this exact version",
                    "identical" if same else "the game's copy differs from this profile", "" if same else "Save to game")
                n_idx = deployed_text.count("DeviceIndex=")
                n_vjoy = deployed_text.count('Device="vJoy"')
                phys = [f"{(d.vid or VELOCITYONE[0]):04X}{(d.pid or VELOCITYONE[1]):04X}" for d in self._cfg.devices]
                n_phys = sum(deployed_text.upper().count(f'DEVICE="{x}"') for x in set(phys))
                if n_phys:
                    add(False, "physical sticks bound in the game's copy",
                        f"{n_phys} binding(s) on Device=\"{phys[0]}\" (the raw VelocityOne) - the game can see the sticks and captured them directly",
                        "hide the sticks from the game (HidHide cloak ON with BindStudio whitelisted), then Save to game; never bind in-game")
                add(n_idx > 0 or len(self._cfg.vjoy_ids()) < 2, "DeviceIndex in the game's copy",
                    f"{n_idx} of {n_vjoy} vJoy bindings carry DeviceIndex",
                    "" if n_idx else "the game is reading a single-device file - Save to game")
            # schema of our own file
            try:
                from hosas.binds import parse_binds as _pb, schema_of as _so
                sch = _so(_pb(p.binds_path))
                add(sch["device_index_capable"], "preset schema",
                    f"{sch['generation']} ({sch['elements']} entries)",
                    "" if sch["device_index_capable"] else "legacy 1.x shape: Elite will never write DeviceIndex for it - "
                    "Rebase on a preset the current game wrote (Check game › game presets › Rebase)")
            except Exception:
                pass
            # selected preset
            sel = p.selected_presets()
            if sel:
                for ver, names in sel.items():
                    ok = p.preset in [n.strip() for n in names.split(",")]
                    add(ok, f"preset selected in Elite ({ver})", names or "(empty)",
                        "" if ok else f"in Elite: Options › Controls › choose '{p.preset}' and Apply")
            else:
                add(None, "preset selected in Elite", "no StartPreset file found - pick the preset in Options › Controls")
            # vJoy devices
            for d in self._vjoy_devices():
                info = d.get("info") or {}
                if not info:
                    add(False, f"vJoy {d['device']}", "driver not loaded / device missing", "Set up vJoy…")
                    continue
                add(not d.get("mismatch"), f"vJoy {d['device']} ({', '.join(d['roles']) or 'unused'})",
                    f"{len(info.get('axes', []))} axes · {info.get('buttons')} buttons · {info.get('povs')} POV · {info.get('status')}",
                    d.get("mismatch") or "")
                if d.get("twin"):
                    add(False, f"vJoy {d['device']} twins", f"identical capabilities to vJoy {d['twin']}",
                        "give one device a different button count (vJoyConf), then restart Elite")
            add(bool(self._router and self._router.enabled), "engine", "ON" if (self._router and self._router.enabled) else "OFF",
                "" if (self._router and self._router.enabled) else "turn ENGINE ON before testing in the game")
            return {"ok": True, "checks": checks}
        except Exception as exc:
            return {"error": _say(exc)}

    def game_presets(self) -> dict:
        """Every .binds preset in the game folder, newest first."""
        try:
            p = self._profile
            if p is None or not p.deploy_to or not os.path.isdir(p.deploy_to):
                return {"error": "game folder not set"}
            files = [f for f in os.listdir(p.deploy_to) if f.lower().endswith(".binds")]
            files.sort(key=lambda f: -os.path.getmtime(os.path.join(p.deploy_to, f)))
            return {"ok": True, "presets": [{"file": f, "modified": time.strftime("%H:%M", time.localtime(os.path.getmtime(os.path.join(p.deploy_to, f))))}
                                             for f in files]}
        except Exception as exc:
            return {"error": _say(exc)}

    def game_analyze(self, filename: str) -> dict:
        """Read a preset the GAME wrote (you bound things in-game with each
        stick) and work out what Elite thinks the devices are: which
        DeviceIndex it gave the functions this profile puts on each stick.
        Distinct indices -> Elite tells the sticks apart (and we learn the
        mapping); one index for everything -> Elite merged them.
        A copy lands in profiles/_from_game/ for inspection."""
        try:
            from hosas import join
            from hosas.binds import parse_binds
            from hosas.gremlin import parse_profile
            p = self._profile
            if p is None or not p.deploy_to:
                return {"error": "game folder not set"}
            src = os.path.join(p.deploy_to, os.path.basename(filename))
            if not os.path.isfile(src):
                return {"error": f"{filename} not found in the game folder"}
            keep = os.path.join(PROFILES_DIR, "_from_game")
            os.makedirs(keep, exist_ok=True)
            copy = os.path.join(keep, os.path.basename(src))
            shutil.copy2(src, copy)
            game = parse_binds(copy)
            # which role does this profile put each function on?
            prof = parse_profile(self._profile_path)
            mine = join.build(prof, parse_binds(self._binds_path), self._cfg) if self._binds_path else None
            fn_role = {}
            if mine:
                for c in mine.chains:
                    for b in c.bindings:
                        fn_role[b.function] = self._cfg.role_for(c.physical.device_id)
            physical_names = {f"{(d.vid or VELOCITYONE[0]):04X}{(d.pid or VELOCITYONE[1]):04X}".upper(): d
                              for d in self._cfg.devices}
            physical_hits = [b for b in game.bindings
                             if (b.device or "").strip().upper() in physical_names]
            rows, per_role = [], {}
            for b in game.vjoy_bindings(self._cfg.vjoy_aliases):
                idx = getattr(b, "device_index", 0) or 0
                role = fn_role.get(b.function)
                rows.append({"function": b.function, "label": names.function(b.function), "key": b.key,
                             "device": b.device, "index": idx, "expected_role": role})
                if role:
                    per_role.setdefault(role, {}).setdefault(str(idx), 0)
                    per_role[role][str(idx)] += 1
            indices = sorted({r["index"] for r in rows})
            has_attr = any("DeviceIndex" in ln for ln in open(copy, encoding="utf-8", errors="replace"))
            if physical_hits:
                names = sorted({(b.device or "").strip() for b in physical_hits})
                verdict = (f"Elite bound the PHYSICAL sticks ({', '.join(names)} = your VelocityOnes, not vJoy) - "
                           f"{len(physical_hits)} binding(s). The game can see the raw sticks, so in-game capture "
                           f"grabs them, and it merges two identical sticks into one device. Hide them from the game "
                           f"(HidHide cloak ON, BindStudio whitelisted) or never bind in-game: Save to game and fly.")
            else:
                verdict = ("no vJoy bindings in that preset" if not rows else
                           "Elite merged the two vJoy devices: every binding carries the same DeviceIndex"
                           if len(indices) < 2 else
                           "Elite tells them apart: two DeviceIndex values in use")
            suggestion = None
            if len(indices) >= 2 and per_role:
                # majority index per role -> elite_index mapping for our vJoy devices
                learned = {}
                for role, counts in per_role.items():
                    idx = int(max(counts.items(), key=lambda kv: kv[1])[0])
                    learned[self._cfg.vjoy_for_role(role)] = idx
                current = {d: self._cfg.elite_index_for(d) for d in self._cfg.vjoy_ids()}
                if learned and learned != {k: current.get(k) for k in learned}:
                    suggestion = {"learned": learned, "current": current}
            from hosas.binds import schema_of
            schema = schema_of(game)
            if not schema["device_index_capable"]:
                verdict = (f"LEGACY-SHAPED preset ({schema['elements']} entries, {schema['version'] or 'no version'}): "
                           f"Elite runs it in 1.x compatibility mode and cannot write DeviceIndex - this is why the two "
                           f"vJoy devices merge. Rebase the profile on a preset the current game wrote (4.0). ") + verdict
            result = {"ok": True, "file": copy, "verdict": verdict, "indices": indices, "has_device_index_attr": has_attr,
                      "physical_bindings": len(physical_hits), "schema": schema,
                      "per_role": per_role, "rows": rows[:60], "total": len(rows), "suggestion": suggestion,
                      "devices_in_file": sorted(game.devices_referenced())}
            with open(os.path.join(keep, os.path.basename(src) + ".analysis.json"), "w", encoding="utf-8") as fh:
                json.dump(result, fh, indent=2)
            return result
        except Exception as exc:
            return {"error": _say(exc)}

    def profile_rebase(self, filename: str) -> dict:
        """Rebuild this profile's binds on a preset the GAME wrote (its current
        schema), keeping every function where it is. A legacy 1.x-shaped
        preset - which is what the original FlightStick-Dual.binds was, and
        what every file derived from it stayed - is loaded by Elite in a
        compatibility mode that never writes DeviceIndex; a 4.0-shaped one
        can tell two vJoy devices apart. The result is <Preset>.<ver>.binds,
        e.g. HOSAS.4.0.binds, and becomes the profile's binds file."""
        try:
            from hosas import generate
            from hosas.binds import adapt_functions, parse_binds, schema_of, split_filename, write_binds
            p = self._profile
            if p is None or not p.deploy_to:
                return {"error": "game folder not set"}
            src = os.path.join(p.deploy_to, os.path.basename(filename))
            if not os.path.isfile(src):
                return {"error": f"{filename} not found in the game folder"}
            template = parse_binds(src)
            schema = schema_of(template)
            if not schema["device_index_capable"]:
                return {"error": f"{filename} is itself a legacy-shaped preset ({schema['elements']} entries) - "
                                 "pick one the current game wrote (in Elite: choose a stock preset, change one "
                                 "binding, Apply -> it writes Custom.4.0.binds)"}
            _, major, minor = split_filename(src)
            major = major or template.major_version or "4"
            minor = minor or template.minor_version or "0"
            spec, _old = self._spec()
            desired = adapt_functions(generate.to_bindings(spec, self._cfg), template)
            missing = sorted({b.function for b in desired} - set(template.functions))
            new_name = f"{p.name}.{major}.{minor}.binds"
            out = os.path.join(p.folder, new_name)
            # keep the old file
            archive = os.path.join(p.folder, "archive")
            os.makedirs(archive, exist_ok=True)
            if p.binds_path and os.path.isfile(p.binds_path):
                shutil.copy2(p.binds_path, os.path.join(archive, os.path.basename(p.binds_path) + "." + time.strftime("%Y%m%d-%H%M%S") + ".legacy.bak"))
                if os.path.abspath(p.binds_path) != os.path.abspath(out):
                    os.remove(p.binds_path)
            write_binds(template, desired, out, preset_name=p.name)
            self._use(self._store.set_paths(p.name, binds=out))
            self._summarise_join()
            st = self.state()
            st["ok"] = True
            st["note"] = (f"rebased on {filename} ({schema['generation']} schema, {schema['elements']} entries) -> {new_name}; "
                          f"{len(desired)} bindings placed"
                          + (f"; {len(missing)} function(s) the template lacks were appended: {', '.join(missing[:6])}" if missing else "")
                          + ". Save to game, then in Elite pick the preset '" + p.name + "' and restart.")
            st["schema"] = schema
            return st
        except Exception as exc:
            return {"error": _say(exc)}

    def apply_learned_index(self, learned: dict) -> dict:
        """Write [vjoy.elite_index] from what the game showed, regenerate binds."""
        try:
            from hosas.config import set_elite_index
            mapping = {int(k): int(v) for k, v in dict(learned).items()}
            cfg_path = self._config_path or os.path.join(ROOT, "hosas.toml")
            set_elite_index(cfg_path, mapping)
            self._cfg = load_config(self._config_path)
            spec, template = self._spec()
            self._write(spec, template)
            st = self.state(); st["ok"] = True
            st["note"] = "Elite DeviceIndex mapping updated from the game's own file: " + ", ".join(f"vJoy {k} → index {v}" for k, v in sorted(mapping.items())) + ". Save to game, restart Elite."
            return st
        except Exception as exc:
            return {"error": _say(exc)}

    def profile_pull(self) -> dict:
        """Bring the game's copy (edited in-game) into this profile."""
        try:
            from hosas.binds import parse_binds, schema_of
            res = self._store.pull(self._profile.name)
            self._use(self._store.get(self._profile.name))
            self._summarise_join()
            st = self.state()
            st["ok"] = True
            if not res["changed"]:
                st["note"] = "the game's copy is identical to the profile - nothing to pull"
                return st
            b = parse_binds(self._binds_path)
            phys = [x.device for x in b.bindings
                    if (x.device or "").strip().upper() in {f"{(d.vid or VELOCITYONE[0]):04X}{(d.pid or VELOCITYONE[1]):04X}" for d in self._cfg.devices}]
            st["note"] = (f"pulled the game's copy into the profile (previous kept as {os.path.basename(res['backup'])}); "
                          f"{len(b.vjoy_bindings(self._cfg.vjoy_aliases))} vJoy bindings"
                          + (f"; WARNING {len(phys)} binding(s) went to the PHYSICAL sticks - HidHide's cloak was off" if phys else "")
                          + ("" if schema_of(b)["device_index_capable"] else "; legacy-shaped file - Rebase it"))
            return st
        except Exception as exc:
            return {"error": _say(exc)}

    def pick_deploy_dir(self) -> dict:
        try:
            start = (self._profile.deploy_to if self._profile and self._profile.deploy_to else None)
            path = self._pick_folder("Folder the game reads its binds from", start)
            if path:
                self._use(self._store.set_paths(self._profile.name, deploy_to=path))
            return self.state()
        except Exception as exc:
            return {"error": _say(exc)}

    def _limits(self, device_id: Optional[int] = None) -> dict:
        buttons = self._cfg.buttons_for(device_id) if device_id else self._cfg.vjoy_buttons
        return {"axis": 8, "button": min(buttons, self._cfg.elite_button_limit), "hat": 4}

    def align_vjoy(self) -> dict:
        """Physical N = Joy_N on every stick (device-per-stick rule)."""
        try:
            spec, template = self._spec()
            changed = sum(editor.align_one_to_one(spec, d.role, self._limits(self._cfg.vjoy_for_role(d.role)))
                          for d in self._cfg.devices)
            if changed:
                self._write(spec, template)
            st = self.state()
            st["ok"] = True
            st["note"] = (f"{changed} vJoy number(s) re-aligned 1:1 with the sticks — Save to game"
                          if changed else "already 1:1 — nothing to change")
            return st
        except Exception as exc:
            return {"error": _say(exc)}

    def _fill_one_to_one(self, spec, role: Optional[str] = None) -> list:
        added = []
        for d in self._cfg.devices:
            if role and d.role != role:
                continue
            dev = self._cfg.vjoy_for_role(d.role)
            added += editor.fill_one_to_one(spec, d.role, {"axes": d.axes, "buttons": d.buttons, "hats": d.hats},
                                            device=dev, limits=self._limits(dev), povs=self._cfg.povs_for(dev))
        return added

    def fill_vjoy(self) -> dict:
        """Route every physical control 1:1 onto its vJoy device - button 9 ->
        Joy_9, thumb X -> Rx... - so a game with no settings file ("any game")
        sees the whole stick, not just the controls Elite happened to use."""
        try:
            spec, template = self._spec()
            added = self._fill_one_to_one(spec)
            if added:
                self._write(spec, template)
            st = self.state()
            st["ok"] = True
            st["added"] = added
            st["note"] = (f"{len(added)} control(s) now reach vJoy 1:1 ({', '.join(added[:6])}{'…' if len(added) > 6 else ''})"
                          if added else "every physical control already reaches vJoy")
            return st
        except Exception as exc:
            return {"error": _say(exc)}

    def set_target(self, role, kind, number, vjoy) -> dict:
        """Manual vJoy number for one control (swaps if taken)."""
        try:
            spec, template = self._spec()
            swapped = editor.set_target(spec, role, kind, int(number), int(vjoy))
            self._write(spec, template)
            st = self.state()
            st["ok"] = True
            if swapped:
                st["note"] = (f"swapped with {names.control(swapped[1], swapped[2], self._cfg.labels.get((swapped[0], swapped[1], swapped[2]), ''))} "
                              f"on {swapped[0]} — Elite keys changed for both: Save to game")
            return st
        except Exception as exc:
            return {"error": _say(exc)}

    def split_vjoy(self) -> dict:
        """One vJoy device per stick: RIGHT -> 1, LEFT -> 2, numbered 1:1 with
        the physical controls, every axis and hat routed. Updates hosas.toml,
        rewrites both files of the active profile, reloads the engine."""
        try:
            from hosas.split import split_per_stick
            from hosas.config import set_vjoy_per_stick
            cfg_path = self._config_path or os.path.join(ROOT, "hosas.toml")
            changed = set_vjoy_per_stick(cfg_path, {"RIGHT": 1, "LEFT": 2}, povs_per_device={2: 1},
                                         buttons=32, buttons_per_device={2: 31})
            self._cfg = load_config(self._config_path)
            spec, template = self._spec()
            summary = split_per_stick(spec, self._cfg)
            self._write(spec, template)
            self._rebuild_vjoys()
            st = self.state()
            st["ok"] = True
            st["note"] = (f"split: RIGHT → vJoy 1, LEFT → vJoy 2; {summary['moved']} routes renumbered 1:1, "
                          f"{len(summary['added'])} axes/hats added"
                          + (f"; hosas.toml updated ({changed} lines)" if changed else "")
                          + ". Now run the vJoy setup if device 2 does not exist yet, then Save to game.")
            return st
        except Exception as exc:
            return {"error": _say(exc)}

    def swap_elite_index(self) -> dict:
        """The game has the sticks the wrong way round: swap which vJoy device
        is Elite's DeviceIndex 0 and rewrite the binds accordingly."""
        try:
            from hosas.config import set_elite_index
            ids = self._cfg.vjoy_ids()
            if len(ids) < 2:
                return {"error": "only one vJoy device is in use - nothing to swap"}
            cur = {d: self._cfg.elite_index_for(d) for d in ids}
            a, b = ids[0], ids[1]
            new = dict(cur); new[a], new[b] = cur[b], cur[a]
            cfg_path = self._config_path or os.path.join(ROOT, "hosas.toml")
            set_elite_index(cfg_path, new)
            self._cfg = load_config(self._config_path)
            spec, template = self._spec()
            self._write(spec, template)
            st = self.state()
            st["ok"] = True
            st["note"] = ("Elite DeviceIndex swapped: " + ", ".join(f"vJoy {d} → index {i}" for d, i in sorted(new.items()))
                          + ". Binds rewritten — Save to game, then restart the game.")
            return st
        except Exception as exc:
            return {"error": _say(exc)}

    def vjoy_setup(self) -> dict:
        """Configure vJoy devices 1 and 2 for two sticks via vJoyConfig.exe
        (needs admin - Windows asks). Device 2 gets one POV so Elite never
        mistakes the two for twins."""
        try:
            from bindstudio.vjoysetup import run_setup
            was_on = bool(self._router and self._router.enabled)
            if was_on:                          # vJoy won't change a controller that is in use
                self._router.toggle(False)
            try:
                done = run_setup(self._cfg)
            finally:
                until = time.time() + (10 if sys.platform == "win32" else 0)
                while True:                     # Windows takes a moment to bring them up
                    self._rebuild_vjoys()
                    right = not self._vjoy_error and all(d["info"] and not d["mismatch"] for d in self._vjoy_devices())
                    if right or time.time() > until:
                        break
                    time.sleep(1)
                if was_on:
                    self._router.toggle(True)
            if sys.platform == "win32" and not right:
                return {"error": "vJoy did not take the change. Close Joystick Gremlin and any game, then try again. "
                                 "If it still says this, restart Windows once."}
            return {"ok": True, **done}
        except Exception as exc:
            return {"error": str(exc)}

    def hidhide_status(self) -> dict:
        """Is HidHide installed, are we whitelisted, are the sticks hidden?"""
        try:
            from bindstudio import hidhide
            return hidhide.status(self._cfg, ignored=self._ignored())
        except Exception as exc:
            return {"error": _say(exc)}

    def hidhide_setup(self) -> dict:
        """Whitelist this app in HidHide, hide the configured sticks, cloak
        on - one UAC prompt. Replaces the manual HidHide UI steps."""
        try:
            from bindstudio import hidhide
            return {"ok": True, **hidhide.run_setup(self._cfg, ignored=self._ignored())}
        except Exception as exc:
            return {"error": str(exc)}

    def hidhide_allow(self) -> dict:
        """Let this app see controllers that are hidden already."""
        try:
            from bindstudio import hidhide
            hidhide.allow_app()
            return {"ok": True}
        except Exception as exc:
            return {"error": str(exc)}

    def vjoy_pulse(self, device_id: int, seconds: float = 6.0) -> dict:
        """Hold button 1 of one vJoy device for a few seconds. With the game's
        binding capture open ("press a key..."), nothing physical moving, the
        game records THIS device - which reveals the DeviceIndex it gives it
        (Analyse the preset afterwards)."""
        try:
            v = self._vjoys.get(int(device_id))
            if v is None:
                return {"error": f"vJoy device {device_id} is not configured"}
            if not (self._router and self._router.enabled):
                return {"error": "turn the engine on first"}
            import threading

            def _go():
                try:
                    v.set_button(1, True)
                    time.sleep(max(0.5, min(10.0, float(seconds))))
                    v.set_button(1, False)
                except Exception:
                    pass
            threading.Thread(target=_go, daemon=True).start()
            return {"ok": True}
        except Exception as exc:
            return {"error": _say(exc)}

    # ------------------------------------------------------------ sharing

    def profile_export(self, author: str = "", notes: str = "") -> dict:
        """Save the active profile as a .bindstudio package (share / backup)."""
        try:
            from bindstudio.share import EXT, export_package
            if self._profile is None:
                return {"error": "no profile"}
            path = self._pick_save(f"{self._profile.name}{EXT}", ("Bind Studio package (*.bindstudio)",),
                                   start=self._profile.folder)
            if not path:
                return {"ok": False}
            out = export_package(self._profile, self._cfg, self._layouts, path, author=author, notes=notes,
                                 app_version=APP_VERSION)
            return {"ok": True, "path": out,
                    "note": f"saved {os.path.basename(out)} — devices matched by model (vid:pid), no serials inside"}
        except Exception as exc:
            return {"error": _say(exc)}

    def package_pick(self) -> dict:
        """Choose a package and report how it fits this PC (no changes yet)."""
        try:
            from bindstudio.share import inspect_package
            path = self._pick("Bind Studio package", ("Bind Studio package (*.bindstudio)",),
                              start=self._profile.folder if self._profile else None)
            if not path:
                return {"ok": False}
            info = inspect_package(path, self._cfg)
            return {"ok": True, **info}
        except (AttributeError, KeyError, TypeError, json.JSONDecodeError):
            return {"error": "This package is damaged or was made by something else."}
        except Exception as exc:
            return {"error": _say(exc)}

    def package_import(self, path: str, name: str, install_layouts: bool = True) -> dict:
        try:
            from bindstudio.share import import_package
            res = import_package(path, self._store, self._cfg, name, LAYOUT_DIR, install_layouts=bool(install_layouts))
            for role in res["layouts_installed"]:
                self._layouts[role] = self._load_layout(role)
                if self._router:
                    self._router.set_layout(role, self._layouts[role])
            st = self._switch(self._store.get(res["profile"]))
            st["note"] = (f"imported as '{res['profile']}': {len(res['matches'])} device(s) matched"
                          + (f", layouts installed for {', '.join(res['layouts_installed'])}" if res["layouts_installed"] else "")
                          + (f"; NOT matched: {', '.join(m['product'] or m['package_role'] for m in res['missing'])}" if res["missing"] else "")
                          + ". Check it under Controllers, then save it to the game.")
            return st
        except (AttributeError, KeyError, TypeError, json.JSONDecodeError):
            return {"error": "This package is damaged or was made by something else."}
        except Exception as exc:
            return {"error": _say(exc)}

    def _pick_save(self, filename: str, types, start: Optional[str] = None) -> Optional[str]:
        if self._window is None:
            return None
        import webview
        directory = start if start and os.path.isdir(start) else ""
        result = self._window.create_file_dialog(webview.SAVE_DIALOG, directory=directory,
                                                 save_filename=filename, file_types=types)
        if result:
            return result[0] if isinstance(result, (list, tuple)) else result
        return None

    # ------------------------------------------------------------ devices

    def devices_scan(self) -> dict:
        """Every game controller visible now, merged into the registry."""
        try:
            try:
                seen = enumerate_controllers(self._known_ids())
            except HidError as exc:
                return {"error": str(exc)}
            self._plugged = {r["key"] for r in self._registry.merge(seen) if r["present"]}
            return {"ok": True, "devices": self.devices()["devices"]}
        except Exception as exc:
            return {"error": _say(exc)}

    def _named(self) -> dict:
        """The controllers that have a role: (vid, pid, serial) -> role."""
        return {(*self._ids(d), d.serial): d.role for d in self._cfg.devices}

    def _known_ids(self) -> set:
        """Ids that must stay as they are: controllers with a role, and those someone chose about."""
        return set(self._named()) | {(r["vid"], r["pid"], r.get("serial", "")) for r in self._registry.devices.values() if "ignored" in r}

    def _ignored(self) -> list:
        """The controllers this app leaves alone: {key, vid, pid, path}, path only when plugged in."""
        rows = [r for r in self.devices()["devices"] if r["ignored"]]
        if not rows:
            return []
        try:
            paths = {device_key(c["vid"], c["pid"], c["serial"]): c["path"] for c in enumerate_controllers(self._known_ids())}
        except HidError:
            paths = {}
        return [{"key": r["key"], "vid": r["vid"], "pid": r["pid"], "path": paths.get(r["key"])} for r in rows]

    def _decorate_devices(self, rows: list) -> list:
        from bindstudio.engine.hid_reader import is_virtual
        by_id = self._named()
        out = []
        for r in rows:
            if is_virtual(r.get("vid", 0), r.get("pid", 0)):     # our own vJoy devices, remembered by an older scan
                continue
            role = by_id.get((r.get("vid", 0), r.get("pid", 0), r.get("serial", "")))
            out.append({**r, "role": role, "role_word": role_word(role) if role else None, "path": None,
                        "xinput": bool(r.get("xinput")), "ignored": not role and self._registry.is_ignored(r)})
        return out

    def devices(self) -> dict:
        used = [self._cfg.vjoy_for_role(d.role) for d in self._cfg.devices]
        return {"devices": self._decorate_devices(self._registry.rows(self._plugged)), "roles": [d.role for d in self._cfg.devices],
                "next_vjoy": (max(used) + 1) if used else 1, "ignore_xbox": self._registry.ignore_xbox}

    def device_ignore(self, key: str, on: bool = True) -> dict:
        """Leave a controller alone: it is not offered, watched or hidden. Or use it after all."""
        try:
            row = next((r for r in self.devices()["devices"] if r["key"] == key), None)
            if row is None:
                return {"error": "That controller is not known here. Press Look again first."}
            if on and row["role"]:
                return {"error": f"It is your {row['role_word']}. Remove it under Controllers first."}
            self._registry.set_ignored(key, bool(on))
            return self.devices()
        except Exception as exc:
            return {"error": _say(exc)}

    def devices_ignore_xbox(self, on: bool) -> dict:
        """Leave every Xbox controller alone, or offer them like any other."""
        try:
            self._registry.set_ignore_xbox(bool(on))
            return self.devices()
        except Exception as exc:
            return {"error": _say(exc)}

    def device_remove(self, role: str) -> dict:
        """Take a controller out of use. What it was taught and what its buttons
        do in the layouts is kept for when it comes back; until then it is
        ignored. ``key`` in the answer is for device_unhide()."""
        try:
            dev = self._device(role)
            if self._calibrating_role == role:
                return {"error": "It is being taught right now. Finish or cancel that first."}
            path = self._config_path or os.path.join(ROOT, "hosas.toml")
            word, was_on = role_word(role), bool(self._router and self._router.enabled)
            if self._router:
                self._router.toggle(False)
            remove_role(path, role)
            self._cfg = load_config(self._config_path)
            _keep_settings(path, self._cfg)
            key = self._registry.remember(*self._ids(dev), dev.serial, dev.name)
            self._registry.set_ignored(key, True)
            stick = self._sticks.pop(role, None)
            self._layouts.pop(role, None)
            self._stick_errors.pop(role, None)
            self._fit_router()
            if stick is not None:
                stick.close()
            self._rebuild_vjoys()
            self._load_routes(self._profile_path)
            if was_on and self._cfg.devices:
                self._router.toggle(True)
            return {**self.state(), "ok": True, "key": key, "note": f"{word[:1].upper() + word[1:]} removed. Its buttons are kept in case you add it again."}
        except Exception as exc:
            return {"error": _say(exc)}

    def device_unhide(self, key: str) -> dict:
        """Take an ignored controller off HidHide's list, so games see it again."""
        try:
            from bindstudio import hidhide
            dev = next((d for d in self._ignored() if d["key"] == key), None)
            if dev is None:
                return {"error": "Only a controller that Bind Studio ignores can be shown to games again."}
            return {"ok": True, "shown": hidhide.unhide(self._cfg, dev)}
        except Exception as exc:
            return {"error": _say(exc)}

    def _fit_router(self) -> None:
        """The router follows the controllers after one came or went."""
        if self._router:
            from bindstudio.engine.router import StickState
            self._router.state = {r: self._router.state.get(r) or StickState() for r in self._sticks}
            self._router.sticks = self._sticks
            self._router.layouts = dict(self._layouts)

    def devices_watch(self, on: bool) -> dict:
        """Naming screen: watch every visible controller so 'wiggle the one in
        your left hand' can tell which it was. off releases the handles."""
        try:
            from bindstudio.engine.hid_reader import Watcher
            if self._watcher is not None:
                self._watcher.close()
                self._watcher = None
            if not on:
                return {"ok": True, "watching": 0}
            left_alone = {r["key"] for r in self.devices()["devices"] if r["ignored"]}
            seen = enumerate_controllers(self._known_ids())
            for c in seen:
                c["key"] = device_key(c["vid"], c["pid"], c["serial"])
            seen = [c for c in seen if c["key"] not in left_alone]
            self._watcher = Watcher().open(seen)
            return {"ok": True, "watching": len(self._watcher._devs), "errors": self._watcher.errors}
        except Exception as exc:
            return {"error": _say(exc)}

    def devices_moved(self) -> dict:
        """Keys of controllers that moved since the last call (needs devices_watch(True))."""
        if self._watcher is None:
            return {"moved": []}
        try:
            return {"moved": self._watcher.poll()}
        except Exception as exc:
            return {"error": _say(exc)}

    def role_words(self) -> dict:
        """Plain-English role ids and words per device class, for the naming screen."""
        return {"classes": {k: [{"id": i, "word": w} for i, w in v] for k, v in ROLE_WORDS.items()},
                "taken": [d.role for d in self._cfg.devices]}

    def device_nickname(self, key: str, nickname: str) -> dict:
        try:
            self._registry.set_nickname(key, nickname)
            return self.devices()
        except Exception as exc:
            return {"error": _say(exc)}

    def device_add(self, key: str, role: str, vjoy: Optional[int] = None) -> dict:
        """Make a registered controller a role: hosas.toml gets a [[devices]]
        block (ids, serial, synthetic GUID, its own vJoy device); the engine
        opens it; calibrate it next."""
        try:
            dev = self._registry.get(key)
            if dev is None:
                return {"error": f"unknown device {key} — Scan first"}
            used = [self._cfg.vjoy_for_role(d.role) for d in self._cfg.devices]
            # a removed controller had this job: its place in the layouts, and its virtual controller, go on
            before = next((d for d in self._cfg.removed if d.role == role_name(role)), None)
            if before and not vjoy and (before.vjoy or self._cfg.vjoy_device_id) not in used:
                vjoy = before.vjoy or self._cfg.vjoy_device_id
            vjoy = int(vjoy or ((max(used) + 1) if used else 1))     # first device -> vJoy 1
            if vjoy > 16:
                return {"error": "vJoy stops at 16 virtual controllers, and each of your controllers uses one."}
            cfg_path = self._config_path or os.path.join(ROOT, "hosas.toml")
            # What the teach screen asks for depends on what kind of thing it is:
            # pedals have a few axes and no buttons, a button box the reverse.
            klass = class_of(dev["vid"], dev["pid"], dev.get("product", ""), dev.get("manufacturer", ""), dev.get("usage", 0))
            caps = self._caps_from_device(dev) or CAPS_BY_CLASS.get(klass, CAPS_BY_CLASS["other"])
            if before and (*self._ids(before), before.serial) == (dev["vid"], dev["pid"], dev.get("serial", "")):
                remove_role(cfg_path, before.role, back=True)
                from hosas import config as hosas_config
                hosas_config.set_vjoy_per_stick(cfg_path, {before.role: vjoy})
            else:
                if before:
                    self._replace_removed(cfg_path, before, dev)
                add_role_to_config(cfg_path, role, dev, vjoy, guid=before.guid if before else None, **caps)
            self._registry.set_ignored(key, False)
            self._cfg = load_config(self._config_path)
            # Elite merges vJoy devices with identical capabilities into one.
            # Give every device after the first its own button count (31, 30, ...)
            # unless the config already says otherwise.
            from hosas import config as hosas_config
            if vjoy > 1 and vjoy not in self._cfg.buttons_per_device:
                hosas_config.set_vjoy_per_stick(cfg_path, {role_name(role): vjoy},
                                                buttons_per_device={vjoy: max(1, self._cfg.vjoy_buttons - (vjoy - 1))})
                self._cfg = load_config(self._config_path)
            self._layouts[role_name(role)] = self._load_layout(role_name(role))
            was_on = bool(self._router and self._router.enabled)
            if self._router:
                self._router.toggle(False)
            self._open_sticks()
            knows = self._read_from_device(role_name(role))
            self._rebuild_vjoys()
            self._load_routes(self._profile_path)
            self._fit_router()
            if self._router and was_on:
                self._router.toggle(True)
            st = self.state()
            st["ok"] = True
            st["note"] = (f"{role_name(role)} added → vJoy {vjoy} (enable device {vjoy} in vJoyConf if it does "
                          f"not exist). " + ("Its axes and buttons were read from the device itself." if knows else
                          "Now Calibrate it: axes, hat, then tap its buttons in the order you want."))
            return st
        except Exception as exc:
            return {"error": _say(exc)}

    def _replace_removed(self, cfg_path: str, before, dev: dict) -> None:
        """Another controller takes the job of a removed one. Of the same model
        it also takes what that one was taught; of another model that is set aside."""
        other = self._ids(before) != (dev["vid"], dev["pid"])
        if other:
            shutil.copyfile(cfg_path, cfg_path + ".bak")
            if os.path.isfile(layout_path_for(before.role)):
                os.replace(layout_path_for(before.role), layout_path_for(before.role) + ".bak")
        forget_removed(cfg_path, before.role, labels=other)

    @staticmethod
    def _caps_from_device(dev: dict) -> Optional[dict]:
        """How many axes, buttons and hats, from the device itself."""
        stick = Stick(dev.get("serial", ""), dev["vid"], dev["pid"])
        try:
            stick.open()
        except HidError:
            return None
        finally:
            stick.close()
        layout = layout_from(stick.descriptor)
        if layout is None:
            return None
        return {"axes": max([n for n in layout.axes if n <= 8], default=0), "buttons": max(layout.buttons, default=0), "hats": len(layout.hats)}

    # ------------------------------------------------------------ photo maps

    def device_map(self, role: str) -> dict:
        """One device's picture and what is where on it (the picture itself:
        device_photo). ``twin``: another device of the same model with a map."""
        try:
            dev = self._device(role)
            found = self._maps.get(role)
            layout = self._layout_of(role)
            twin = next((d.role for d in self._cfg.devices if d.role != role and self._ids(d) == self._ids(dev) and self._maps.get(d.role)["rev"]), None)
            return {"role": role, "rev": found["rev"], "spots": devicemap.spots_out(found["spots"], layout),
                    "word": role_word(role), "name": dev.name, "klass": self._klass(dev),
                    "axes": sorted(layout.axes), "buttons": sorted(layout.buttons), "hats": sorted(layout.hats),
                    "labels": _labels_for(self._cfg, role), "twin": twin and {"role": twin, "word": role_word(twin)}}
        except Exception as exc:
            return {"error": _say(exc)}

    def device_photo(self, role: str) -> dict:
        import base64
        try:
            raw = self._maps.photo(role)
            return {"photo": "data:image/jpeg;base64," + base64.b64encode(raw).decode() if raw else None}
        except Exception as exc:
            return {"error": _say(exc)}

    def device_map_save(self, role: str, spots: list, photo: Optional[str] = None) -> dict:
        """``photo`` (a JPEG data URL) only when the picture changed too."""
        try:
            self._device(role)
            before = self._maps.get(role)
            if photo is None and not before["rev"]:
                return {"error": "add a photo first"}
            self._maps.save(role, devicemap.spots_in(spots, self._layout_of(role), before["spots"]),
                            devicemap.photo_bytes(photo) if photo else None)
            return self.device_map(role)
        except Exception as exc:
            return {"error": f"The photo could not be saved: {exc}"}

    def device_map_remove(self, role: str) -> dict:
        try:
            self._maps.remove(role)
            return self.device_map(role)
        except Exception as exc:
            return {"error": _say(exc)}

    def device_map_copy(self, role: str, source: str) -> dict:
        """The same picture and places for a second device of the same model."""
        try:
            if self._ids(self._device(role)) != self._ids(self._device(source)):
                return {"error": "those are two different models"}
            self._maps.save(role, self._maps.get(source)["spots"], self._maps.photo(source))
            return self.device_map(role)
        except Exception as exc:
            return {"error": _say(exc)}

    def device_map_export(self, role: str) -> dict:
        try:
            dev = self._device(role)
            found = self._maps.get(role)
            path = self._pick_save(re.sub(r"[^\w .-]+", "", dev.name or role).strip() + devicemap.EXT, (f"Bind Studio device (*{devicemap.EXT})",))
            if not path:
                return {"ok": False}
            vid, pid = self._ids(dev)
            path = devicemap.write_file(path, vid=vid, pid=pid, name=title_of({"vid": vid, "pid": pid, "product": dev.name}), klass=self._klass(dev),
                                        spots=found["spots"], photo=self._maps.photo(role), layout=self._layout_of(role), labels=_labels_for(self._cfg, role))
            return {"ok": True, "path": path}
        except Exception as exc:
            return {"error": f"The file could not be saved: {exc}"}

    def device_map_import(self, role: str) -> dict:
        """Put a shared device file on this device. It has to be the same model."""
        try:
            dev = self._device(role)
            path = self._pick("Bind Studio device", (f"Bind Studio device (*{devicemap.EXT})",))
            if not path:
                return {"ok": False}
            got = devicemap.read_file(path)
            if (got["vid"], got["pid"]) != self._ids(dev):
                return {"error": f"That file is for the {got['name']}. This is a different controller."}
            layout = self._layout_of(role)
            if not layout.axes and not layout.buttons:
                os.makedirs(LAYOUT_DIR, exist_ok=True)
                got["layout"].save(layout_path_for(role))
                self._layouts[role] = got["layout"]
                if self._router:
                    self._router.set_layout(role, got["layout"])
            # names go with the control, whatever number it has here
            here, there = self._layout_of(role), got["layout"]
            names = {}
            for ident, name in got["labels"].items():
                mine = self._moved_to(ident, there, here)
                if mine:
                    names[mine] = name
            self._name_controls(role, names)
            if got["photo"]:
                self._maps.save(role, got["spots"], got["photo"])
            return {**self.device_map(role), "ok": True}
        except Exception as exc:
            return {"error": str(exc)[:1].upper() + str(exc)[1:]}

    def _device(self, role: str):
        dev = next((d for d in self._cfg.devices if d.role == role), None)
        if dev is None:
            raise ValueError(f"no such device: {role}")
        return dev

    @staticmethod
    def _ids(dev) -> tuple:
        return (dev.vid or VELOCITYONE[0], dev.pid or VELOCITYONE[1])

    def open_profile_folder(self) -> dict:
        try:
            if self._profile and hasattr(os, "startfile"):
                os.startfile(self._profile.folder)  # type: ignore[attr-defined]
                return {"ok": True}
            return {"error": "no profile folder to open"}
        except Exception as exc:
            return {"error": str(exc)}

    # ------------------------------------------------------------ lifecycle

    def boot(self) -> dict:
        """Open sticks, load vJoy, build the router, start the thread."""
        self._started()
        # first, so that a version that can't start its engine can still be replaced by the next one
        updated = self._updates.after_update()
        self._updates.watch()
        try:
            self._open_sticks()
            for role in list(self._sticks):
                self._read_from_device(role)
            self._load_vjoys()
            self._mend_binds()
            self._load_routes(self._profile_path)
            self._router = Router(self._sticks, dict(self._layouts), self._vjoys, self._routes)
            self._router.on_return = self._read_from_device
            if self._refit:
                self._refit = False
                self.layout_fit()
            self._router.start()
            if self._overlay.settings["on"]:
                self._overlay_start()
            notices, self._notices = self._notices, []
            return {**self.state(), "notices": notices, "updated": updated}
        except Exception:
            return {"error": traceback.format_exc()}

    def _load_vjoys(self) -> None:
        """Load the vJoy DLL once per device; the first failure is THE error
        (no driver), a per-device problem shows in that device's status."""
        self._vjoy_error = None
        self._vjoy_info_cache = {}
        for d, v in sorted(self._vjoys.items()):
            try:
                v.load()
            except VJoyError as exc:
                self._vjoy_error = str(exc)
                break

    def _rebuild_vjoys(self) -> None:
        """After hosas.toml changed which devices the sticks use."""
        if self._router and self._router.enabled:
            self._router.toggle(False)
        self._vjoys = {d: VJoy(d) for d in self._cfg.vjoy_ids()}
        self._load_vjoys()
        if self._router:
            self._router.vjoys = dict(self._vjoys)
            self._router.vjoy_outs = {d: {"axes": {}, "buttons": {}, "povs": {}} for d in self._vjoys}
            self._router.integrated = {}

    def _open_sticks(self) -> None:
        self._sticks, self._stick_errors = {}, {}
        for dev in self._cfg.devices:
            stick = (Stick(dev.serial, dev.vid or VELOCITYONE[0], dev.pid or VELOCITYONE[1])
                     if dev.serial or dev.vid else None)      # many controllers have no serial number at all
            if stick is None:
                self._stick_errors[dev.role] = "no serial in hosas.toml — run spikes/identify_sticks.py"
                continue
            try:
                stick.open()
            except HidError:                 # Stick.problem says why
                pass
            self._sticks[dev.role] = stick   # kept even if closed, so it can reconnect

    def reconnect(self) -> dict:
        """Re-open missing sticks and re-probe vJoy (after a driver/device change)."""
        try:
            for role, stick in self._sticks.items():
                if not stick.connected:
                    try:
                        stick.open()
                        self._read_from_device(role)
                    except HidError:              # Stick.problem says why
                        pass
            if self._vjoy_error or any(not getattr(v, "_dll", None) for v in self._vjoys.values()):
                self._load_vjoys()
            self._vjoy_info_cache = {}
            return self.state()
        except Exception:
            return {"error": traceback.format_exc()}

    def shutdown(self) -> None:
        self._updates.stop()
        self._overlay_stop.set()
        self._overlay.stop()
        if self._router:
            self._router.stop()
        for stick in self._sticks.values():
            stick.close()
        path = self._config_path or os.path.join(ROOT, "hosas.toml")
        try:
            _keep_settings(path, load_config(path))
        except (OSError, ValueError, TypeError, AttributeError, KeyError):
            pass

    # ------------------------------------------------------------ overlay and 3D view

    def _names_source(self, chosen: str, folder_file: str) -> tuple:
        """(source in use, Star Citizen file or None) for the active layout. A
        layout takes names from its own game or from the user, never from another game."""
        game = self._profile.game if self._profile else ""
        own_reader = {"elite-dangerous": "elite", "star-citizen": "star-citizen"}.get(game, "own")
        source = "own" if chosen == "own" else own_reader
        return source, self._sc_file(folder_file) if source == "star-citizen" else None

    def _sc_file(self, chosen: Optional[str] = None) -> Optional[str]:
        chosen = self._overlay.settings.get("sc_file", "") if chosen is None else chosen
        return chosen if chosen and os.path.isfile(chosen) else starcitizen.find_actionmaps()

    def _overlay_layout(self, settings: dict) -> dict:
        """Everything the overlay and the 3D view write next to a control."""
        folder = self._profile.folder if self._profile else ""
        mine = overlay_files.read_names(folder)
        source, sc_file = self._names_source(mine["source"], settings.get("sc_file", ""))
        found, problem = None, None
        ids = self._cfg.vjoy_ids()
        if source == "star-citizen":
            try:
                if not sc_file:
                    raise OSError("Star Citizen's binds file was not found. Start the game once, or choose the file yourself.")
                found = starcitizen.read(sc_file, ids)
                if settings.get("sc_swap") and len(ids) >= 2:
                    a, b = sorted(ids)[:2]
                    found[a], found[b] = found.get(b, {}), found.get(a, {})
            except (OSError, ValueError, SyntaxError) as exc:       # SyntaxError: a half-written XML file
                found, problem = {}, str(exc)
        elif source == "own":
            found = {}
        rows = self.bindings()
        if rows.get("error"):
            problem = problem or rows["error"]
        controls = overlay_files.controls_from_rows(rows.get("rows") or [])
        devices = []
        for d in self._cfg.devices:
            if d.role not in controls or settings.get("show") not in ("all", d.role):
                continue
            v1 = (d.vid or VELOCITYONE[0], d.pid or VELOCITYONE[1]) == VELOCITYONE and "velocityone" in (d.name or "velocityone").lower()
            word = role_word(d.role)
            devices.append({"role": d.role, "title": word[:1].upper() + word[1:], "vjoy": controls[d.role][0]["vjoy"], "velocityone": v1,
                            "places": overlay_files.places(self._layout_of(d.role), d.orientation) if v1 else {}})
        order = {"LEFT": 0, "RIGHT": 2}
        devices.sort(key=lambda d: order.get(d["role"], 1))
        self._overlay_names = {"source": source, "chosen": mine["source"], "file": sc_file, "problem": problem, "own": len(mine["names"])}
        return overlay_files.build(controls, devices, settings, names=found, own=mine["names"])

    def _overlay_start(self) -> None:
        self._overlay_error = self._overlay.start()
        if self._overlay_error is None:
            self._overlay_stop.clear()
            threading.Thread(target=self._overlay_watch, args=(self._overlay_stop,), daemon=True).start()

    def _overlay_watch(self, stop) -> None:
        """While the overlay is up, follow changes to the layout and to the
        game's own binds (saved from inside the game)."""
        while not stop.wait(3.0) and self._overlay.running:
            try:
                with self._overlay_lock:
                    self._overlay.refresh()
            except Exception:
                pass

    def overlay_state(self) -> dict:
        """For the Overlay and 3D pages: settings, names, and what is drawn."""
        try:
            with self._overlay_lock:
                running = self._overlay.running
                if self._overlay.settings["on"] and not running and self._overlay_error is None and self._overlay._proc is not None:
                    self._overlay._proc = None               # closed from its own menu
                    self._overlay.change({"on": False})
                layout = self._overlay.refresh() if running else self._overlay_layout(self._overlay.settings)
                everything = self._overlay_layout({**self._overlay.settings, "show": "all", "unused": True, "minor": True})
                return {"settings": {k: v for k, v in self._overlay.settings.items() if k != "cmd"},
                        "running": running, "problem": self._overlay_error, "names": dict(self._overlay_names),
                        "window": self._overlay.window(), "layout": layout, "all": everything,
                        "available": overlay_files.find_exe(ROOT) is not None}
        except Exception as exc:
            return {"error": _say(exc)}

    def overlay_set(self, patch: dict) -> dict:
        with self._overlay_lock:
            was = self._overlay.running
            self._overlay.change(patch if isinstance(patch, dict) else {})
            on = self._overlay.settings["on"]
            if on and not was:
                self._overlay_start()
                if self._overlay_error:
                    self._overlay.change({"on": False})
            elif was and not on:
                self._overlay_stop.set()
                self._overlay.stop()
            return self.overlay_state()

    def overlay_command(self, do: str, value: str = "") -> dict:
        """lock | unlock | spot (top-left ... bottom-right) - done once by the window."""
        if do not in ("lock", "unlock", "spot"):
            return {"error": f"unknown overlay command: {do}"}
        with self._overlay_lock:
            self._overlay.command(do, str(value))
        return self.overlay_state()

    def overlay_name(self, role: str, kind: str, number: int, direction: Optional[str], text: Optional[str]) -> dict:
        """The user's own name for a control in this layout; None goes back to
        the game's name."""
        try:
            if not self._profile:
                return {"error": "make a layout first"}
            data = overlay_files.read_names(self._profile.folder)
            ident = overlay_files.label_id(role, kind, int(number), direction)
            if text is None:
                data["names"].pop(ident, None)
            else:
                data["names"][ident] = str(text).strip()[:60]
            overlay_files.write_names(self._profile.folder, data)
            return self.overlay_state()
        except Exception as exc:
            return {"error": _say(exc)}

    def overlay_source(self, source: str) -> dict:
        """Where this layout's names come from: auto (its game) or own (only what the user types)."""
        if source not in overlay_files.SOURCES or not self._profile:
            return {"error": "that is not a place names can come from"}
        data = overlay_files.read_names(self._profile.folder)
        overlay_files.write_names(self._profile.folder, {**data, "source": source})
        return self.overlay_state()

    def overlay_pick_file(self) -> dict:
        """Choose Star Citizen's actionmaps.xml by hand."""
        path = self._pick("Star Citizen binds (actionmaps.xml)", ("Star Citizen binds (*.xml)",))
        if path:
            self._overlay.change({"sc_file": path})
        return self.overlay_state()

    def bring_over(self) -> dict:
        """Copy layouts and taught controllers from an older copy, then start
        fresh so everything is read again."""
        from bindstudio.bringover import bring_over
        try:
            folder = self._pick_folder("The older copy of Bind Studio")
            if not folder:
                return {"ok": False}
            count = bring_over(folder, ROOT)
        except Exception as exc:
            return {"error": str(exc)}
        if getattr(sys, "frozen", False):
            threading.Timer(1.5, self._restart).start()
        return {"ok": True, "layouts": count, "restarts": bool(getattr(sys, "frozen", False))}

    def _restart(self) -> None:
        import subprocess
        from bindstudio.studio import single
        single.release()
        self.shutdown()                      # let go of the sticks and vJoy before the new one takes them
        env = {**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"}
        subprocess.Popen([sys.executable, *self._restart_args], env=env, close_fds=True)
        os._exit(0)

    # ------------------------------------------------------------ updates

    def update_check(self) -> dict:
        self._updates.check()
        return self.state()

    def update_set(self, patch: dict) -> dict:
        """auto: look for new versions by itself. tests: offer test versions too."""
        try:
            self._updates.change(patch if isinstance(patch, dict) else {})
            return self.state()
        except Exception as exc:
            return {"error": _say(exc)}

    def update_install(self) -> dict:
        try:
            self._updates.install()
            return self.state()
        except Exception as exc:
            return {"error": _say(exc)}

    def update_page(self) -> dict:
        """What's new, in the browser."""
        import webbrowser
        offer = self._updates.view()["offer"]
        webbrowser.open(offer["page"] if offer else updates.REPO + "/releases")
        return {"ok": True}

    def _close_for_update(self) -> None:
        """The installer is running and waits for this app to go away. The
        mutex it watches (studio/single.py) goes with the process, not before."""
        try:
            self.shutdown()
        finally:
            os._exit(0)

    def save_picture(self, data_url: str) -> dict:
        """The 3D view's picture, saved where the user says."""
        import base64
        try:
            head, _, body = str(data_url).partition(",")
            if head != "data:image/png;base64":
                return {"error": "that is not a picture"}
            path = self._pick_save("my-sticks.png", ("Picture (*.png)",))
            if not path:
                return {"ok": False}
            with open(path, "wb") as fh:
                fh.write(base64.b64decode(body))
            return {"ok": True, "path": path}
        except Exception as exc:
            return {"error": f"The picture could not be saved: {exc}"}

    # ------------------------------------------------------------ routing

    def _load_routes(self, path: str) -> None:
        try:
            self._routes = routes_from_profile(path, self._cfg)
        except Exception:
            if not self._profile or path != self._profile.routing_path:
                raise
            self._mend_routing(path)
            self._routes = routes_from_profile(path, self._cfg)
        here = {d.role for d in self._cfg.devices}
        gone = {d.role for d in self._cfg.removed} - here      # kept in the file, not played
        self._routes = [r for r in self._routes if r.role not in gone]
        self._profile_path = path
        if self._router:
            self._router.set_routes(self._routes)
        self._summarise_join()

    def _mend_routing(self, path: str) -> None:
        """The layout's routing file is lost or damaged: the newest earlier
        version that can be read takes its place, else the starter layout."""
        from hosas.gremlin import parse_profile
        name = self._profile.name
        if os.path.isfile(path):
            set_aside(path)
        if self._earlier(path, [], parse_profile):
            self._notices.append(f'The layout "{name}" was damaged. An earlier version of it is back, so check your last changes.')
            return
        shutil.copyfile(DEFAULT_PROFILE, path)
        self._refit = True
        self._notices.append(f'The layout "{name}" was damaged and had no earlier version, so its buttons start from the standard layout.')

    def _earlier(self, path: str, others: list, read) -> bool:
        """Put the newest readable earlier version of ``path`` in its place."""
        archive, base = os.path.join(os.path.dirname(path), "archive"), os.path.basename(path)
        saved = sorted((f for f in (os.listdir(archive) if os.path.isdir(archive) else []) if f.startswith(base + ".")), reverse=True)
        for source in [os.path.join(archive, f) for f in saved] + [o for o in others if o and os.path.isfile(o)]:
            try:
                read(source)
            except Exception:
                continue
            shutil.copyfile(source, path)
            return True
        return False

    def _mend_binds(self) -> None:
        """The same for the file with the game's bindings; the copy in the game
        folder counts too. With no other copy the damaged file stays."""
        from hosas.binds import parse_binds
        p, path = self._profile, self._binds_path
        if not p or not path or path != p.binds_path or not os.path.isfile(path):
            return
        try:
            parse_binds(path)
            return
        except Exception:
            pass
        aside = set_aside(path)
        if self._earlier(path, [p.deployed_path()], parse_binds):
            self._notices.append(f'The bindings of "{p.name}" were damaged. An earlier version is back, so check your last changes.')
        else:
            os.replace(aside, path)
            self._notices.append(f'The bindings of "{p.name}" are damaged and there is no earlier version. '
                                 "Under Layouts, take them from the game or from another preset.")

    def _summarise_join(self) -> None:
        """Reuse the hosas core for the chain/gap summary shown in the header."""
        try:
            from hosas import join
            from hosas.binds import parse_binds
            from hosas.gremlin import parse_profile
            profile = parse_profile(self._profile_path)
            binds = parse_binds(self._binds_path) if self._binds_path and os.path.isfile(self._binds_path) else None
            model = join.build(profile, binds, self._cfg)
            self._join_summary = {
                "chains": len(model.bound_chains()),
                "wasted": len(model.wasted),
                "dead": len(model.dead),
                "mappings": len(profile.mappings),
            }
        except Exception as exc:
            self._join_summary = {"error": str(exc)}

    def load_profile(self, path: str) -> dict:
        try:
            self._load_routes(path)
            if self._profile:
                self._use(self._store.set_paths(self._profile.name, routing=path))
            return self.state()
        except Exception as exc:
            return {"error": _say(exc)}

    def load_binds(self, path: str) -> dict:
        try:
            self._binds_path = path
            if self._profile:
                self._use(self._store.set_paths(self._profile.name, binds=path))
            self._summarise_join()
            return self.state()
        except Exception as exc:
            return {"error": _say(exc)}

    def pick_profile(self) -> dict:
        path = self._pick("Routing table (Joystick Gremlin profile)", ("Gremlin profile (*.xml)",),
                          start=self._profile_path)
        return self.load_profile(path) if path else self.state()

    def pick_binds(self) -> dict:
        path = self._pick("Game binds file", ("Elite binds (*.binds)",), start=self._binds_path)
        return self.load_binds(path) if path else self.state()

    def _pick(self, title: str, types, start: Optional[str] = None) -> Optional[str]:
        """File dialog opening in the folder of ``start`` (a file or folder)."""
        if self._window is None:
            return None
        import webview
        directory = ""
        if start:
            directory = start if os.path.isdir(start) else os.path.dirname(start)
            if not os.path.isdir(directory):
                directory = ""
        result = self._window.create_file_dialog(webview.OPEN_DIALOG, directory=directory,
                                                 file_types=types)
        if result:
            return result[0] if isinstance(result, (list, tuple)) else result
        return None

    def _pick_folder(self, title: str, start: Optional[str] = None) -> Optional[str]:
        if self._window is None:
            return None
        import webview
        directory = start if start and os.path.isdir(start) else ""
        result = self._window.create_file_dialog(webview.FOLDER_DIALOG, directory=directory)
        if result:
            return result[0] if isinstance(result, (list, tuple)) else result
        return None

    # ------------------------------------------------------------ engine

    def toggle(self, on: bool) -> dict:
        if self._router is None:
            return {"error": "engine not started"}
        if on and self._vjoy_error:
            self._router.error = self._vjoy_error
            return self.state()
        if on and not self._cfg.devices:
            self._router.error = "No controller has been named yet. Add one under Controllers."
            return self.state()
        if on and not (self._layout.axes or self._layout.buttons):
            self._router.error = "The app doesn't know this controller's buttons yet. Teach it under Controllers."
            return self.state()
        self._router.toggle(bool(on))
        return self.state()

    # ------------------------------------------------------------ calibration

    def calibrate_start(self, role: str) -> dict:
        role = str(role)
        if self._router is None or role not in self._sticks:
            return {"error": f"no stick for role {role}"}
        if not self._sticks[role].connected:
            return {"error": f"{role} stick is not visible — HidHide cloak on?"}
        dev = self._cfg.device_for(next(d.guid for d in self._cfg.devices if d.role == role))
        # Learn into a scratch layout; the live one keeps decoding until this
        # finishes. Cancel throws the scratch away and nothing is lost.
        self._scratch = ReportLayout(f"velocityone-{role}")
        self._calibrator = Calibrator(self._scratch, calibration_steps(
            axes=dev.axes, buttons=dev.buttons, hats=dev.hats,
            axis_names=self._axis_names(role), button_names=BUTTON_NAMES))
        self._calibrating_role = role
        self._router.tap = (role, self._calibrator.feed)
        return self.state()

    def relearn(self, role: str, kind: str, number: int) -> dict:
        """Recalibrate one control without touching the rest of the layout."""
        role = str(role)
        if self._router is None or role not in self._sticks:
            return {"error": f"no stick for role {role}"}
        if not self._sticks[role].connected:
            return {"error": f"{role} stick is not visible — HidHide cloak on?"}
        number = int(number)
        dev = self._cfg.device_for(next(d.guid for d in self._cfg.devices if d.role == role))
        # Work on a copy. The live layout - and its buttons - stay exactly as
        # they are until the relearn actually succeeds.
        self._scratch = ReportLayout.from_dict(self._layout_of(role).to_dict())
        if kind == "axis":
            self._scratch.axes.pop(number, None)
        elif kind == "hat":
            self._scratch.hats.pop(number, None)
        elif kind == "button":
            self._scratch.buttons.clear()
        self._calibrator = Calibrator(self._scratch, relearn_steps(
            kind, number, axis_names=self._axis_names(role), buttons=dev.buttons, button_names=BUTTON_NAMES))
        self._calibrating_role = role
        self._router.tap = (role, self._calibrator.feed)
        return self.state()

    def calibrate_next(self, skip: bool = False) -> dict:
        if self._calibrator is None:
            return {"error": "not calibrating"}
        result = self._calibrator.advance(skip=bool(skip))
        if self._calibrator.done:
            self._finish_calibration()
        st = self.state()
        st["calibration_result"] = result
        if getattr(self, "_last_flips", None):
            st["polarity_note"] = self._last_flips
            self._last_flips = []
        return st

    def calibrate_cancel(self) -> dict:
        if self._router:
            self._router.tap = None
        self._calibrator = None
        self._calibrating_role = None
        self._scratch = None          # the live layout was never touched
        return self.state()

    def _finish_calibration(self) -> None:
        """Merge what the scratch layout learned into the live one, keeping
        anything the scratch did not (re)learn, then save with a backup.

        Two things can change *meaning* in a relearn, and both are reconciled
        so the game keeps behaving exactly as before:
        * an axis's polarity flipped  -> Elite's Inverted flag flips with it
        * button numbers moved to other physical buttons (tap order) -> the
          routes and the labels follow the physical button
        """
        scratch = self._scratch
        role = self._calibrating_role or "LEFT"
        flipped, renum = [], {}
        live = self._layout_of(role)
        if scratch is not None:
            merged = ReportLayout.from_dict(live.to_dict())
            merged.name = scratch.name or merged.name
            merged.report_len = scratch.report_len or merged.report_len
            for k, spec in scratch.axes.items():
                old = merged.axes.get(k)
                if old is not None and bool(old.invert) != bool(spec.invert):
                    flipped.append(k)
            merged.axes.update(scratch.axes)
            merged.hats.update(scratch.hats)
            if scratch.buttons:
                old_by_bit = {(b.byte, b.bit): n for n, b in merged.buttons.items()}
                new_by_bit = {(b.byte, b.bit): n for n, b in scratch.buttons.items()}
                for bit, old_n in old_by_bit.items():
                    new_n = new_by_bit.get(bit)
                    if new_n is not None and new_n != old_n:
                        renum[old_n] = new_n
                merged.buttons = dict(scratch.buttons)
            self._layouts[role] = merged
            if self._router:
                self._router.set_layout(role, merged)
            live = merged
        os.makedirs(LAYOUT_DIR, exist_ok=True)
        path = layout_path_for(role)
        if os.path.isfile(path):
            shutil.copy2(path, path + ".bak")
        live.save(path)
        if self._router:
            self._router.tap = None
        self._calibrator = None
        self._calibrating_role = None
        self._scratch = None
        self._last_flips = []
        if role and (flipped or renum) and self._profile_path:
            try:
                spec, template = self._spec()
                notes = []
                fns = []
                for k in flipped:
                    fns += editor.flip_inverted(spec, role, "axis", int(k))
                if flipped:
                    notes.append(f"{role} axis polarity changed: " + ", ".join(str(k) for k in flipped)
                                 + (f" — Elite Inverted flipped on {', '.join(fns)}" if fns else ""))
                moved = editor.renumber(spec, role, "button", renum) if renum else 0
                aligned = 0
                if renum:
                    pairs = ", ".join(f"{a}→{b}" for a, b in sorted(renum.items()))
                    notes.append(f"{role} buttons renumbered by tap order ({pairs}); "
                                 f"{moved} route(s) followed their physical button")
                    # A device per stick keeps physical N = Joy_N: re-align, so the
                    # game's keys change (functions do not) - Save to game after.
                    if len(self._cfg.vjoy_ids()) > 1:
                        aligned = editor.align_one_to_one(spec, role, self._limits(self._cfg.vjoy_for_role(role)))
                        if aligned:
                            notes.append(f"vJoy numbers kept 1:1 with the stick ({aligned} changed) — "
                                         f"Elite keys moved with them: Save to game")
                    cfg_path = self._config_path or os.path.join(ROOT, "hosas.toml")
                    try:
                        from hosas.config import renumber_labels
                        n = renumber_labels(cfg_path, role, "button", renum)
                        if n:
                            self._cfg = load_config(self._config_path)
                            notes.append(f"{n} label(s) followed too")
                    except Exception as exc:
                        notes.append(f"labels not updated: {exc}")
                if fns or moved or aligned:
                    self._write(spec, template)
                self._last_flips = notes
            except Exception as exc:          # never lose a calibration over this
                self._last_flips = [f"layout saved, but routes/binds not updated: {exc}"]
        try:
            self._name_controls(role, self._known_names(role))
        except Exception:                    # names are nice to have
            pass

    # ------------------------------------------------------------ state

    def state(self) -> dict:
        snap = self._router.snapshot() if self._router else {"enabled": False, "sticks": {}, "vjoy": {}}
        cal = None
        if self._calibrator is not None:
            step = self._calibrator.current
            cal = {
                "role": self._calibrating_role,
                "index": self._calibrator.index,
                "total": len(self._calibrator.steps),
                "prompt": step["prompt"] if step else "done",
                "kind": step["kind"] if step else None,
                "samples": len(self._calibrator.samples),
                "log": self._calibrator.log[-6:],
                "auto": bool(step and step["kind"] in ("button", "button-first", "button-check", "hat")),
                "collect": bool(step and step["kind"] == "button-all"),
                "progress": self._calibrator.progress,
                "armed": self._calibrator.armed,
            }
        return {
            **snap,
            "version": APP_VERSION,
            "update": self._updates.view(),
            "profile": self._profile_path,
            "binds": self._binds_path,
            **self._profile_state(),
            "join": self._join_summary,
            "vjoy_error": self._vjoy_error,
            "vjoy_info": self._vjoy_info(),
            "vjoy_devices": self._vjoy_devices(),
            "stick_errors": {**self._stick_errors, **{r: s.problem for r, s in list(self._sticks.items())
                                                      if not s.connected and getattr(s, "problem", "")}},
            "layout": {
                "axes": len(self._layout.axes), "buttons": len(self._layout.buttons),
                "hats": len(self._layout.hats),
                "saved": any(os.path.isfile(layout_path_for(r)) for r in self._layouts) or os.path.isfile(LAYOUT_PATH),
            },
            "layouts": {r: {"axes": len(l.axes), "buttons": len(l.buttons), "hats": len(l.hats),
                            "own": os.path.isfile(layout_path_for(r)), "auto": l.name == SELF_DESCRIBED,
                            "axis_numbers": sorted(l.axes)}
                        for r, l in self._layouts.items()},
            "calibration": cal,
            "roles": [d.role for d in self._cfg.devices],
            "caps": {d.role: {"axes": d.axes, "buttons": d.buttons, "hats": d.hats, "name": d.name,
                              "klass": self._klass(d), "word": role_word(d.role)}
                     for d in self._cfg.devices},
            "orientation": {d.role: d.orientation for d in self._cfg.devices},
            "labels": {d.role: {f"{k[1]}.{k[2]}": v for k, v in self._cfg.labels.items() if k[0] == d.role}
                       for d in self._cfg.devices},
            "visible": [s["serial"] for s in self._safe_enumerate()],
        }

    def _safe_enumerate(self):
        """Serials currently visible. A USB enumeration costs tens of
        milliseconds on Windows, so this is refreshed at most every 2 s -
        state() is polled ~25 times a second and must stay cheap."""
        import time
        serials, when = self._visible_cache
        if time.time() - when < 2.0:
            return serials
        try:
            serials = enumerate_sticks()
        except Exception:
            serials = []
        self._visible_cache = (serials, time.time())
        return serials

    def _vjoy_info(self, device_id: Optional[int] = None):
        """Describe one vJoy device (default: the lowest). Cached; only the
        status (which can change when Gremlin grabs a device) is refreshed."""
        if self._vjoy_error is not None:
            return None
        if device_id is None:
            device_id = min(self._vjoys) if self._vjoys else 1
        v = self._vjoys.get(device_id)
        if v is None or not getattr(v, "_dll", None):
            return None
        info = self._vjoy_info_cache.get(device_id)
        if info is None:
            try:
                info = self._vjoy_info_cache[device_id] = v.describe()
            except Exception:
                return None
        try:
            info["status"] = v.status()
        except Exception:
            pass
        return info

    def _vjoy_devices(self) -> list:
        """One entry per configured vJoy device, with which stick(s) use it."""
        out = []
        for d in sorted(self._vjoys):
            info = self._vjoy_info(d)
            want = {"buttons": self._cfg.buttons_for(d), "povs": self._cfg.povs_for(d)}
            mismatch = None
            if info:
                if info.get("buttons") != want["buttons"] or info.get("povs") != want["povs"]:
                    mismatch = (f"driver has {info.get('buttons')} buttons / {info.get('povs')} POVs, config expects "
                                f"{want['buttons']} / {want['povs']} — in vJoyConf set device {d} to "
                                f"{want['buttons']} buttons, {want['povs']} POV, or run Set up vJoy…")
            out.append({
                "device": d,
                "roles": self._cfg.roles_for_vjoy(d),
                "elite_index": self._cfg.elite_index_for(d),
                "info": info,
                "want": want,
                "mismatch": mismatch,
            })
        twins = self._cfg.twins()
        for row in out:
            row["twin"] = next((p for p in twins if row["device"] in p), None)
        return out

    def _axis_names(self, role: str) -> dict:
        """Axis names for this stick from hosas.toml (orientation-aware)."""
        names = dict(AXIS_NAMES)
        for (r, kind, num), label in self._cfg.labels.items():
            if r == role and kind == "axis":
                names[num] = label
        return names

    # ------------------------------------------------------------ editing
    # Every edit: current files -> spec -> edit -> generate BOTH files ->
    # reload routes into the running engine. The previous files are archived.

    def _spec(self):
        from hosas import generate, join
        from hosas.binds import parse_binds
        from hosas.gremlin import parse_profile
        profile = parse_profile(self._profile_path)
        binds = parse_binds(self._binds_path) if self._binds_path and os.path.isfile(self._binds_path) else None
        return generate.spec_from_model(join.build(profile, binds, self._cfg)), binds

    def _write(self, spec, template) -> None:
        import time
        from hosas import generate
        stamp = time.strftime("%Y%m%d-%H%M%S")
        archive = os.path.join(os.path.dirname(self._profile_path), "archive")
        os.makedirs(archive, exist_ok=True)
        for path in (self._profile_path, self._binds_path):
            if path and os.path.isfile(path):
                base = os.path.basename(path)
                shutil.copy2(path, os.path.join(archive, f"{base}.{stamp}.bak"))
        generate.generate(spec, self._cfg, gremlin_out=self._profile_path,
                          binds_out=self._binds_path if template is not None else None,
                          binds_template=template)
        if self._profile:
            try:
                self._profile.save()          # bumps "updated"
            except OSError:
                pass
        self._load_routes(self._profile_path)

    def bindings(self) -> dict:
        """Every routed control with what it does - the editable list."""
        try:
            from hosas import join
            from hosas.binds import function_kinds, parse_binds
            from hosas.gremlin import parse_profile
            profile = parse_profile(self._profile_path)
            binds = parse_binds(self._binds_path) if self._binds_path and os.path.isfile(self._binds_path) else None
            model = join.build(profile, binds, self._cfg)
            kinds = function_kinds(binds) if binds is not None else {}
            rows = []
            devices = sorted({m.target.device_id for m in profile.mappings}) or [1]
            have_half = {(id(c.mapping), c.half) for c in model.chains if c.half}
            chains = []
            for c in model.chains:
                chains.append(c)
                # an axis is also two buttons (its ends): offer both, bound or not
                if c.target.input_type == "axis" and not c.half:
                    for h in ("Pos", "Neg"):
                        if (id(c.mapping), h) not in have_half:
                            chains.append(join.Chain(c.mode, c.mapping, c.target, [], half=h))
            for c in chains:
                ph = c.physical
                label = self._cfg.label_for(ph)
                rows.append({
                    "role": self._cfg.role_for(ph.device_id), "kind": ph.input_type,
                    "number": ph.input_id, "label": label,
                    "control": names.control(ph.input_type, ph.input_id, label, c.direction, c.half),
                    "direction": c.direction, "vjoy": c.target_label(), "key": c.elite_key(),
                    "sees": names.sees(c.target.input_type, c.target.input_id, c.direction,
                                       device=c.target.device_id, devices=len(devices), half=c.half),
                    "device": c.target.device_id,
                    "target": c.target.input_id,
                    "half": c.half,
                    "functions": [b.function for b in c.bindings],
                    "function_labels": [names.function(b.function) for b in c.bindings],
                    "inverted": any(getattr(b, "inverted", False) for b in c.bindings),
                })
            functions = sorted(
                [{"name": n, "kind": k, **{x: y for x, y in names.describe_function(n).items() if x != "name"}}
                 for n, k in kinds.items() if k != "setting"],
                key=lambda f: (names.CATEGORY_ORDER.index(f["category"])
                               if f["category"] in names.CATEGORY_ORDER else 99, f["label"].lower()))
            spec0 = self._spec()[0]
            limit = min(self._cfg.vjoy_buttons, self._cfg.elite_button_limit)
            free_buttons = editor.free_vjoy(spec0, "button", limit)
            free_by_device = {str(d): editor.free_vjoy(spec0, "button", min(self._cfg.buttons_for(d), self._cfg.elite_button_limit), device=d)
                              for d in spec0.devices()}
            # who holds which vJoy number, per (device, kind) - for the target picker
            taken = {}
            for r in rows:
                if r["direction"] or r.get("half"):
                    continue
                taken.setdefault(f"{r['device']}.{r['kind']}", {})[str(r["target"])] = r["control"]
            return {"rows": rows, "functions": functions, "free_buttons": free_buttons,
                    "free_by_device": free_by_device, "taken": taken,
                    "limits": self._limits(),
                    "povs": {str(d): self._cfg.povs_for(d) for d in spec0.devices()},
                    "buttons": {str(d): min(self._cfg.buttons_for(d), self._cfg.elite_button_limit) for d in spec0.devices()},
                    "has_binds": binds is not None, "categories": names.CATEGORY_ORDER,
                    "devices": devices}
        except Exception as exc:
            return {"error": _say(exc)}

    def _needs_binds(self) -> Optional[dict]:
        if not self._binds_path:
            return {"error": "this profile has no game binds file — the game sees vJoy directly, "
                             "so bind these keys inside the game (or make an Elite profile)"}
        return None

    def set_function(self, role, kind, number, function, direction=None, half=None) -> dict:
        """``direction`` for a hat (Up/Right/Down/Left); ``half`` (Pos/Neg) to
        put a button-type function on one end of an axis."""
        if self._needs_binds():
            return self._needs_binds()
        try:
            spec, template = self._spec()
            editor.set_function(spec, role, kind, int(number), function or None, direction, half=half)
            self._write(spec, template)
            return {**self.state(), "ok": True}
        except Exception as exc:
            return {"error": _say(exc)}

    def set_inverted(self, role, kind, number, inverted) -> dict:
        if self._needs_binds():
            return self._needs_binds()
        try:
            spec, template = self._spec()
            editor.set_inverted(spec, role, kind, int(number), bool(inverted))
            self._write(spec, template)
            return {**self.state(), "ok": True}
        except Exception as exc:
            return {"error": _say(exc)}

    def move_route(self, src_role, src_kind, src_number, dst_role, dst_kind, dst_number) -> dict:
        try:
            spec, template = self._spec()
            per_stick = len(self._cfg.vjoy_ids()) > 1
            editor.move_route(spec, (src_role, src_kind, int(src_number)),
                              (dst_role, dst_kind, int(dst_number)),
                              device_for_role=self._cfg.vjoy_for_role if per_stick else None,
                              limit=min(self._cfg.vjoy_buttons, self._cfg.elite_button_limit))
            self._write(spec, template)
            return {**self.state(), "ok": True}
        except Exception as exc:
            return {"error": _say(exc)}

    def route_control(self, role, kind, number, vjoy) -> dict:
        try:
            spec, template = self._spec()
            editor.route_control(spec, role, kind, int(number), int(vjoy),
                                 device=self._cfg.vjoy_for_role(role))
            self._write(spec, template)
            return {**self.state(), "ok": True}
        except Exception as exc:
            return {"error": _say(exc)}

    # "Press the control you want": snapshot the sticks, then report the
    # first control that changes. Runs off the router's decoded state, so it
    # needs a calibrated layout - which is also what makes it exact.

    def capture_start(self) -> dict:
        if self._router is None:
            return {"error": "engine not started"}
        self._capture_base = {
            role: (dict(st.axes), dict(st.buttons), dict(st.hats))
            for role, st in self._router.state.items()
        }
        return {"ok": True}

    def capture_poll(self) -> dict:
        if self._router is None or self._capture_base is None:
            return {"found": None}
        for role, st in self._router.state.items():
            axes0, btns0, hats0 = self._capture_base.get(role, ({}, {}, {}))
            for n, v in st.buttons.items():
                if v and not btns0.get(n):
                    return {"found": {"role": role, "kind": "button", "number": n}}
            for n, v in st.axes.items():
                if abs(v - axes0.get(n, v)) > 0.5:
                    return {"found": {"role": role, "kind": "axis", "number": n}}
            for n, v in st.hats.items():
                if v is not None and hats0.get(n) is None:
                    return {"found": {"role": role, "kind": "hat", "number": n, "direction": v}}
        return {"found": None}

    def capture_stop(self) -> dict:
        self._capture_base = None
        self._last_flips = []
        return {"ok": True}

    @staticmethod
    def _file_url(path: str) -> str:
        """pywebview serves the FIRST window's folder over its little HTTP server;
        a second window living in another folder would 404 there. A file:// URL
        loads it directly (the JS bridge is injected either way)."""
        return "file:///" + os.path.abspath(path).replace("\\", "/")

    def open_studio(self) -> dict:
        """Open the guided app (Studio) in a second window, sharing this
        engine - both windows edit the same profiles and see the same sticks."""
        try:
            import webview
            from bindstudio.studio import UI_PATH as STUDIO_UI
            webview.create_window("Bind Studio", self._file_url(STUDIO_UI), js_api=self, width=1280, height=860, min_size=(820, 600))
            return {"ok": True}
        except Exception as exc:
            return {"error": str(exc)}

    def open_console(self) -> dict:
        """Open the technical console in a second window (from Studio)."""
        try:
            import webview
            webview.create_window("Bind Studio console", self._file_url(UI_PATH), js_api=self, width=1240, height=860, min_size=(900, 600))
            return {"ok": True}
        except Exception as exc:
            return {"error": str(exc)}

    def open_planner(self) -> dict:
        try:
            import webview
            page = os.path.join(ROOT, "hosas-bind-planner.html")
            if not os.path.isfile(page):
                return {"error": "The bind planner is not part of this install."}
            webview.create_window("HOSAS Bind Planner", self._file_url(page),
                                  width=1360, height=900)
            return {"ok": True}
        except Exception as exc:
            return {"error": str(exc)}


def self_check(out_path: Optional[str] = None) -> int:
    """``BindStudio.exe --check [file]``: no window - load the engine, list what
    it can see, write a short report (to ``file`` or %TEMP%\\bindstudio-check.txt)
    and exit 0 when the essentials import. A packaged build's smoke test, and
    the first thing to ask for in a support ticket."""
    import json
    import tempfile
    report = {"frozen": bool(getattr(sys, "frozen", False)), "root": ROOT, "exe": sys.executable, "ok": True}
    try:
        import hid  # noqa: F401
        report["hid"] = "ok"
    except Exception as exc:
        report["hid"] = f"FAIL {exc}"; report["ok"] = False
    try:
        import webview  # noqa: F401
        report["webview"] = "ok"
    except Exception as exc:
        report["webview"] = f"FAIL {exc}"; report["ok"] = False
    try:
        api = Api()
        st = api.state()
        report["roles"] = st.get("roles")
        report["visible_controllers"] = len(enumerate_controllers())
        report["vjoy_error"] = st.get("vjoy_error")
        report["profile"] = (st.get("profile_info") or {}).get("name")
        report["studio_ui"] = os.path.isfile(__import__("bindstudio.studio", fromlist=["UI_PATH"]).UI_PATH)
        report["console_ui"] = os.path.isfile(UI_PATH)
        report["overlay_program"] = overlay_files.find_exe(ROOT)
        report["viewer_3d"] = os.path.isfile(os.path.join(HERE, "studio", "viewer3d.js"))
        report["photo_page"] = os.path.isfile(os.path.join(HERE, "studio", "photo.js"))
        report["known_example"] = known.lookup(0x044F, 0xB10A).get("name")
        report["icon"] = __import__("bindstudio.studio", fromlist=["icon_path"]).icon_path()
        api.shutdown()
    except Exception as exc:
        report["engine"] = f"FAIL {type(exc).__name__}: {exc}"; report["ok"] = False
    out_path = out_path or os.path.join(tempfile.gettempdir(), "bindstudio-check.txt")
    with open(out_path, "w", encoding="utf-8") as fh:
        json.dump(report, fh, indent=2, default=str)
    try:
        print(json.dumps(report, indent=2, default=str))
    except Exception:
        pass
    return 0 if report["ok"] else 1


def setup_check(out_path: str) -> int:
    """``BindStudio.exe --check-setup file``: do what a new user does in setup,
    with the controllers that are plugged in, and write what happened. Needs an
    empty data folder (start it with LOCALAPPDATA set to a new one): it never
    runs on settings that name a controller. Drivers and games are only read."""
    report: dict = {"root": ROOT, "ok": False, "steps": []}

    def step(name: str, result, **facts) -> dict:
        error = (result or {}).get("error")
        report["steps"].append({"step": name, "error": error, **facts})
        return result or {}

    api = Api()
    api._overlay.settings["on"] = False
    try:
        if api._cfg.devices:
            raise RuntimeError("this folder is in use already; start with an empty one")
        step("start", api.boot())
        found = [d for d in step("look for controllers", api.devices_scan()).get("devices", []) if d["present"]]
        words, taken = api.role_words()["classes"], set()
        # the check can't create virtual controllers, so it names as many as there are; gamepads last
        found = [d for d in found if "vjoy" not in (d.get("product") or "").lower()]
        ready = sum(VJoy(n).load().status() == "free" for n in range(1, 17))
        report["found"], report["virtual_controllers_ready"] = [d["title"] for d in found], ready
        for d in sorted(found, key=lambda d: d["klass"] == "pad")[:ready]:
            role = next((w["id"] for w in words.get(d["klass"], []) if w["id"] not in taken), "DEVICE")
            taken.add(role)
            st = step(f"name {d['title']}", api.device_add(d["key"], role), role=role)
            report["steps"][-1]["controls"] = {k: v for k, v in ((st.get("layouts") or {}).get(role) or {}).items() if k in ("axes", "buttons", "hats")}
        for game, info in GAMES.items():
            have = next((p for p in api.state()["profiles"] if p["game"] == game), None)
            step(f"game {info['label']}", api.profile_select(have["name"]) if have else api.profile_new(info["label"], game, True))
            step("layout", api.layout_fit())
            rows = step("bindings", api.bindings()).get("rows", [])
            report["steps"][-1].update(controls=len(rows), bound=sum(bool(r.get("functions")) for r in rows),
                                       routes={r: sum(x.role == r for x in api._routes) for r in sorted({x.role for x in api._routes})})
        st = api.state()
        report["virtual_controllers"] = [{k: d.get(k) for k in ("id", "mismatch", "twin")} for d in st.get("vjoy_devices") or []]
        step("engine on", api.toggle(True))
        time.sleep(2)
        st = api.state()
        report["engine"] = {"on": st.get("enabled"), "updates_a_second": st.get("fps"), "error": st.get("error"),
                            "connected": {r: s.connected for r, s in api._router.state.items()},
                            "reports": {r: s.reports for r, s in api._router.state.items()}}
        api.toggle(False)
        report["ok"] = bool(st.get("enabled")) and not any(x["error"] for x in report["steps"])
    except Exception:
        report["failed"] = traceback.format_exc()
    finally:
        api.shutdown()
    with open(out_path, "w", encoding="utf-8") as fh:
        json.dump(report, fh, indent=1, default=str)
    return 0 if report["ok"] else 1


def window_check(out_path: str) -> int:
    """``BindStudio.exe --check-window file``: open the app in a window nobody
    sees, walk to the overlay, the 3D view and the photo map, write what happened to ``file``
    and the 3D picture next to it. Leaves the engine and the overlay off."""
    import base64
    import json
    import webview
    from bindstudio.studio import UI_PATH as studio_ui
    api = Api()
    api._overlay.settings["on"] = False
    window = webview.create_window("Bind Studio check", studio_ui, js_api=api, width=1280, height=860, hidden=True)
    api._window = window
    report = {"ok": False}

    def walk():
        try:
            window.events.loaded.wait(20)
            time.sleep(4)
            window.evaluate_js("window.__e=[]; window.onerror=(m)=>{__e.push(String(m))}; showMode('app'); nav('overlay'); 1")
            time.sleep(1.5)
            report["overlay_names"] = window.evaluate_js("document.querySelectorAll('#ov-fit .ovc').length")
            window.evaluate_js("nav('controllers', 'three'); 1")
            time.sleep(2)
            report["three"] = window.evaluate_js("document.getElementById('three-msg') ? document.getElementById('three-msg').textContent : 'drawn'")
            window.evaluate_js("nav('controllers', 'photo'); 1")
            time.sleep(2)
            report["photo"] = window.evaluate_js("document.querySelector('#ph-stage image') ? 'drawn, ' + document.querySelectorAll('#ph-stage text').length + ' names' : document.getElementById('ph-stage').textContent")
            report["model_marks"] = window.evaluate_js("A.three ? Object.keys(A.three.picture().spots).length : 0")
            report["fonts"] = window.evaluate_js("[...document.fonts].filter(f=>f.status==='loaded').map(f=>f.family).join(', ')")
            report["script_errors"] = window.evaluate_js("JSON.stringify(window.__e)")
            window.evaluate_js("if (A.three) { A.three.draw(); A.three.still().then(d => { window.__p = d; }); } 1")
            time.sleep(1.5)
            data = window.evaluate_js("window.__p || ''") or ""
            if data.startswith("data:image/png;base64,"):
                with open(os.path.splitext(out_path)[0] + ".png", "wb") as fh:
                    fh.write(base64.b64decode(data.split(",", 1)[1]))
            report["ok"] = report["script_errors"] == "[]" and "Outfit" in report["fonts"]
        except Exception as exc:
            report["error"] = _say(exc)
        finally:
            with open(out_path, "w", encoding="utf-8") as fh:
                json.dump(report, fh, indent=2)
            api.shutdown()
            window.destroy()

    webview.start(walk)
    return 0 if report["ok"] else 1


def buttons_check(out_path: str) -> int:
    """``BindStudio.exe --check-buttons file``: press every button on every page
    of the real app and write down what went wrong. It changes and deletes
    things, so it only runs on a copy of the data named by BINDSTUDIO_HOME.
    What leaves the app (file pickers, administrator prompts, the overlay, the
    game folder) is answered with "cancelled"."""
    if os.path.normcase(os.environ.get("BINDSTUDIO_HOME", "")) != os.path.normcase(ROOT):
        return 2
    import webview
    from bindstudio.studio import UI_PATH as studio_ui

    class Pressed(Api):
        def _no(self, *_a) -> dict:
            return {"ok": False}
        vjoy_setup = hidhide_setup = hidhide_allow = device_unhide = open_console = open_profile_folder = profile_deploy = _no
        update_check = update_install = update_page = _no

        def _pick(self, *_a, **_k): return None
        _pick_save = _pick_folder = _pick

        def _overlay_start(self): pass

    api = Pressed()
    api._overlay.settings["on"] = False
    window = webview.create_window("Bind Studio check", studio_ui, js_api=api, width=1280, height=860, x=-6000, y=0, focus=False)
    api._window = window
    report: dict = {"ok": False, "pages": {}}
    script = """(async () => {
      const wait = ms => new Promise(r => setTimeout(r, ms)), out = {}, errors = [];
      window.onerror = m => { errors.push(String(m)); };
      window.addEventListener('unhandledrejection', e => errors.push('promise: ' + (e.reason && e.reason.message || e.reason)));
      window.confirm = () => true; window.prompt = () => 'Pressed'; window.alert = () => {};
      showMode('app');
      for (const page of ['home','controllers three','controllers photo','controllers list','overlay','settings']) {
        nav(...page.split(' ')); await wait(700);
        const pressed = [], said = new Set(), seen = new Set(), root = document.getElementById('app') || document.body;
        for (let i = 0; i < 90; i++) {
          const name = b => (b.id || '') + '|' + (b.dataset.act || b.dataset.mode || '') + '|' + b.textContent.trim().slice(0, 30);
          const b = [...root.querySelectorAll('button, .acc > .head, select')].find(b => b.offsetParent && !b.disabled && !seen.has(name(b)) && !(b.id || '').startsWith('nav-') && !b.closest('.side'));
          if (!b) break;
          seen.add(name(b)); pressed.push(b.textContent.trim().slice(0, 30));
          try { if (b.tagName === 'SELECT') { b.selectedIndex = b.options.length - 1; b.dispatchEvent(new Event('change', {bubbles: true})); } else b.click(); }
          catch (e) { errors.push(page + ' ' + name(b) + ': ' + e.message); }
          await wait(140);
          document.querySelectorAll('.msg.err').forEach(m => said.add(m.textContent.replace('✕', '').trim().slice(0, 200)));
          if (A.mode !== 'app') { showMode('app'); nav(...page.split(' ')); await wait(200); }
        }
        out[page] = {pressed, said: [...said], errors: errors.splice(0)}; window.__buttons = JSON.stringify(out);
      }
      window.__pressed = true;
    })(); 1"""

    def walk():
        try:
            window.events.loaded.wait(20)
            time.sleep(3)
            window.evaluate_js(script)
            until = time.time() + 100
            while time.time() < until and not window.evaluate_js("!!window.__pressed"):
                time.sleep(1)
            report["pages"] = json.loads(window.evaluate_js("window.__buttons || '{}'"))
            state = api.state()
            report["after"] = {"error": state.get("error"), "layouts": [p["name"] for p in state["profiles"]], "roles": state["roles"]}
            report["ok"] = len(report["pages"]) == 6 and not any(p["errors"] for p in report["pages"].values())
        except Exception as exc:
            report["error"] = _say(exc)
        finally:
            with open(out_path, "w", encoding="utf-8") as fh:
                json.dump(report, fh, indent=1, ensure_ascii=False)
            api.shutdown()
            window.destroy()

    webview.start(walk)
    return 0 if report["ok"] else 1


def main(argv=None) -> int:
    """``python -m bindstudio`` opens the console; ``--studio`` opens the guided
    app instead (a frozen BindStudio.exe defaults to Studio; ``--console``
    brings the console back). Either window can open the other."""
    try:
        import webview
    except ImportError:
        print("pywebview is not installed:  pip install pywebview hidapi")
        return 2
    args = list(sys.argv[1:] if argv is None else argv)
    if "--check" in args:
        return self_check(args[args.index("--check") + 1] if len(args) > args.index("--check") + 1 else None)
    if "--check-setup" in args:
        return setup_check(args[args.index("--check-setup") + 1])
    if "--check-start" in args:
        from bindstudio.studio import main as studio_main
        return studio_main(*args[args.index("--check-start") + 1:][:2])
    if "--check-update" in args:
        from bindstudio.studio import main as studio_main
        return studio_main(args[args.index("--check-update") + 1], update=True)
    if "--check-buttons" in args:
        return buttons_check(args[args.index("--check-buttons") + 1])
    if "--check-window" in args:
        return window_check(args[args.index("--check-window") + 1])
    studio = ("--studio" in args) or (getattr(sys, "frozen", False) and "--console" not in args)
    if studio:
        from bindstudio.studio import main as studio_main
        return studio_main()

    api = Api()
    window = webview.create_window(
        "Bind Studio console", UI_PATH, js_api=api, width=1240, height=860, min_size=(900, 600),
    )
    from bindstudio.studio import icon_path
    api._window = window
    window.events.closed += api.shutdown
    webview.start(icon=icon_path())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
