"""Hide the physical sticks from the game, automatically.

HidHide (Nefarius, BSD-3) is a kernel filter driver: a game that is not on
its whitelist cannot open a hidden HID device. BindStudio must be ON the
whitelist (it reads the sticks), the sticks must be on the hide-list, and
the cloak must be on. Doing that by hand in HidHide's UI is where every new
user gets lost - so the app does it with ``HidHideCLI.exe``, which the
HidHide README explicitly offers to third-party installers.

We only ADD to HidHide's configuration (our exe, our devices) and never
clear anything, as the README asks.

The process image matters: HidHide whitelists .exe files. Frozen
(BindStudio.exe) that is us; from source it is the Python interpreter that
runs us - which works, but a Store Python changes path on every update.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from typing import Dict, List, Optional

from bindstudio import elevate

#: Registry keys HidHide documents for package integration.
REG_VERSION = r"HKCR\Installer\Dependencies\NSS.Drivers.HidHide.x64"
REG_PATH = r"HKCR\SOFTWARE\Nefarius Software Solutions e.U.\Nefarius Software Solutions e.U. HidHide"

DEFAULT_CLI = r"C:\Program Files\Nefarius Software Solutions\HidHide\x64\HidHideCLI.exe"

#: vJoy's virtual devices must never be hidden (the game has to see them).
VJOY_VIDPID = (0x1234, 0xBEAD)


def find_cli() -> Optional[str]:
    """HidHideCLI.exe, or None when HidHide is not installed."""
    env = os.environ.get("HIDHIDECLI")
    if env and os.path.isfile(env):
        return env
    if os.path.isfile(DEFAULT_CLI):
        return DEFAULT_CLI
    if sys.platform == "win32":
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT,
                                r"SOFTWARE\Nefarius Software Solutions e.U.\Nefarius Software Solutions e.U. HidHide") as k:
                base, _ = winreg.QueryValueEx(k, "Path")
            for cand in (os.path.join(base, "x64", "HidHideCLI.exe"), os.path.join(base, "HidHideCLI.exe")):
                if os.path.isfile(cand):
                    return cand
        except OSError:
            pass
    return None


def this_process_image() -> str:
    """The .exe HidHide must whitelist so *we* can still read the sticks."""
    return os.path.abspath(sys.executable)


#: Under pythonw (no console of our own) every console child would pop its own
#: black window. CREATE_NO_WINDOW keeps HidHideCLI / vJoyConfig / powershell silent.
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _run(cli: str, *args: str, timeout: float = 20) -> str:
    # no stdin on purpose: with an open one HidHideCLI waits for more commands and never ends
    proc = subprocess.run([cli, *args], stdin=subprocess.DEVNULL, capture_output=True, text=True,
                          timeout=timeout, creationflags=NO_WINDOW)
    return (proc.stdout or "") + (proc.stderr or "")


def instance_paths_for(gaming_json: str, vidpids) -> List[str]:
    """Device instance paths from ``HidHideCLI --dev-gaming`` output for the
    given (vid, pid) models. Parses the JSON; falls back to scanning the text
    for HID\\VID_..&PID_.. paths if the shape is not what we expect."""
    wanted = {f"VID_{v:04X}&PID_{p:04X}" for v, p in vidpids}
    found: List[str] = []

    def walk(node):
        if isinstance(node, dict):
            path = node.get("deviceInstancePath")
            if isinstance(path, str) and any(w in path.upper() for w in wanted):
                if node.get("present", True) is not False:
                    found.append(path)
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    try:
        walk(json.loads(gaming_json))
    except ValueError:
        pass
    if not found:
        for m in re.finditer(r'HID\\\\?VID_[0-9A-Fa-f]{4}&PID_[0-9A-Fa-f]{4}[^"\s]*', gaming_json):
            path = m.group(0).replace("\\\\", "\\")
            if any(w in path.upper() for w in wanted):
                found.append(path)
    out, seen = [], set()
    for p in found:
        k = p.upper()
        if k not in seen:
            seen.add(k)
            out.append(p)
    return out


def models_to_hide(cfg) -> List[tuple]:
    """(vid, pid) of every physical device role in the config - never vJoy."""
    from bindstudio.engine.hid_reader import VELOCITYONE
    out = []
    for d in cfg.devices:
        vp = (d.vid or VELOCITYONE[0], d.pid or VELOCITYONE[1])
        if vp != VJOY_VIDPID and vp not in out:
            out.append(vp)
    return out


def commands(cli: str, image: str, instance_paths: List[str], cloak: bool = True,
             inverse: bool = False, self_listed: bool = False) -> List[str]:
    """The CLI lines that make the sticks invisible to the game but not to us.
    Normal mode: put us on the allow list. Inverse mode: the list is the BLOCK
    list, so we must NOT be on it (remove ourselves if a normal-mode setup put
    us there). Then hide the sticks and switch the cloak on. Add-only otherwise."""
    cmds = []
    if inverse:
        if self_listed:
            cmds.append(f'"{cli}" --app-unreg "{image}"')
    else:
        cmds.append(f'"{cli}" --app-reg "{image}"')
    for p in instance_paths:
        cmds.append(f'"{cli}" --dev-hide "{p}"')
    if cloak:
        cmds.append(f'"{cli}" --cloak-on')
    return cmds


def _inverse(cli: str) -> bool:
    """HidHide's 'inverse application cloak': the list is programs that are
    BLOCKED (the games), everyone else sees the devices. Normal mode: the
    list is programs ALLOWED (us), everyone else is blind."""
    try:
        return "on" in _run(cli, "--inv-state").lower()
    except Exception:
        return False


def status(cfg, cli: Optional[str] = None) -> Dict:
    """What HidHide currently knows, without changing anything.

    ``app_listed`` means "this app can see the devices" in either mode: on the
    allow list (normal) or NOT on the block list (inverse)."""
    cli = cli or find_cli()
    st: Dict = {"installed": cli is not None, "cli": cli, "image": this_process_image(),
                "frozen": bool(getattr(sys, "frozen", False)), "inverse": False, "blocked": [],
                "cloak": None, "app_listed": None, "hidden": [], "to_hide": [], "error": None}
    if not cli or sys.platform != "win32":
        return st
    try:
        st["cloak"] = "on" in _run(cli, "--cloak-state").lower()
        st["inverse"] = _inverse(cli)
        apps = _run(cli, "--app-list")
        on_list = st["image"].lower() in apps.lower()
        st["app_listed"] = (not on_list) if st["inverse"] else on_list
        if st["inverse"]:
            st["blocked"] = [ln.strip().strip('"') for ln in apps.splitlines() if ln.strip().lower().endswith(".exe")]
        hidden = _run(cli, "--dev-list")
        st["hidden"] = [ln.strip().strip('"') for ln in hidden.splitlines() if "VID_" in ln.upper()]
        gaming = _run(cli, "--dev-gaming")
        want = instance_paths_for(gaming, models_to_hide(cfg))
        hidden_up = {h.upper() for h in st["hidden"]}
        st["to_hide"] = [p for p in want if p.upper() not in hidden_up]
        st["all_hidden"] = bool(want) and not st["to_hide"]
    except Exception as exc:                       # CLI missing pieces, old version...
        st["error"] = f"{type(exc).__name__}: {exc}"
    return st


def _run_elevated(cmds: List[str]) -> None:
    """All of it behind one Windows permission prompt."""
    elevate.run(cmds)


def allow_app() -> None:
    """Only let this app see hidden devices; hide nothing new. For a fresh
    install on a PC where the sticks are hidden already."""
    cli = find_cli()
    if cli is None:
        raise FileNotFoundError("HidHide is not installed.")
    image = this_process_image()
    inverse = _inverse(cli)
    cmds = commands(cli, image, [], cloak=False, inverse=inverse, self_listed=image.lower() in _run(cli, "--app-list").lower())
    if cmds:
        _run_elevated(cmds)
        if not inverse and image.lower() not in _run(cli, "--app-list").lower():
            raise RuntimeError("HidHide did not take Bind Studio onto its list. Restart Windows once, then try again.")


def for_installer(allow: bool) -> int:
    """``BindStudio.exe --hidhide-allow`` / ``--hidhide-forget``: put this app
    on HidHide's allowed list, or take it off. The installer runs it, so there
    is no permission prompt here. It never stops an install: without HidHide,
    or before the restart its driver needs, the app offers the same later."""
    try:
        cli = find_cli()
        if cli is None:
            return 0
        image = this_process_image()
        listed = image.lower() in _run(cli, "--app-list").lower()
        # in inverse mode the list is the programs that are blocked: stay off it
        want = allow and not _inverse(cli)
        if want != listed:
            _run(cli, "--app-reg" if want else "--app-unreg", image)
    except Exception:
        pass
    return 0


def run_setup(cfg, dry_run: bool = False) -> Dict:
    """Whitelist this app, hide every configured physical stick, cloak on.
    One elevated console (one UAC prompt), like vjoysetup."""
    cli = find_cli()
    image = this_process_image()
    if dry_run or sys.platform != "win32":
        cmds = commands(cli or "HidHideCLI.exe", image, ["HID\\VID_10F5&PID_7055\\example"])
        return {"dry_run": True, "commands": cmds, "cli": cli, "image": image}
    if cli is None:
        raise FileNotFoundError(
            "HidHide is not installed (HidHideCLI.exe not found). Install it from "
            "github.com/nefarius/HidHide/releases and run this again.")
    gaming = _run(cli, "--dev-gaming")
    paths = instance_paths_for(gaming, models_to_hide(cfg))
    if not paths:
        raise RuntimeError("HidHide lists no connected device matching the configured sticks - "
                           "plug them in (and check Devices › Scan sees them) first.")
    inverse = _inverse(cli)
    self_listed = image.lower() in _run(cli, "--app-list").lower()
    cmds = commands(cli, image, paths, inverse=inverse, self_listed=self_listed)
    _run_elevated(cmds)
    after = status(cfg, cli)
    if after["error"] or not (after["app_listed"] and after["cloak"] and after.get("all_hidden")):
        raise RuntimeError("HidHide did not take the change. Restart Windows once, then try again."
                           + (f" ({after['error']})" if after["error"] else ""))
    if inverse:
        note = (f"HidHide is in inverse mode: only the programs on its list are blocked. {len(paths)} stick interface(s) hidden, cloak on"
                + (", and this app removed from the block list" if self_listed else "")
                + ". Make sure the game's .exe is on HidHide's list, and restart the game if it was running.")
    else:
        note = (f"HidHide: this app allowed ({os.path.basename(image)}), {len(paths)} stick interface(s) hidden, cloak on. "
                "Hiding applies when a program next opens the devices: restart the game if it was running.")
        if not getattr(sys, "frozen", False):
            note += " You are running from source, so the allowed program is the Python interpreter - a Store Python update changes that path; the packaged exe is a permanent entry."
    return {"commands": cmds, "cli": cli, "image": image, "hidden": paths, "note": note}
