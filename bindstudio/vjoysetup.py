"""Configure vJoy for two sticks with vJoy's own command-line tool.

vJoy ships ``vJoyConfig.exe`` next to the driver. It needs administrator
rights, so the commands run through one elevated console (Windows shows a
single UAC prompt). Device 1: 8 axes, 32 buttons, 2 POVs. Device 2: 8 axes,
**31** buttons, 1 POV. Elite identifies a device by VID/PID plus its
capabilities and merges identical twins into one device - the documented
cure is a different button count, so that is what the config carries.
"""

from __future__ import annotations

import os
import subprocess
import sys
from typing import List, Optional

AXES = "x y z rx ry rz sl0 sl1"


def find_vjoyconfig() -> Optional[str]:
    for p in (
        os.environ.get("VJOYCONFIG"),
        r"C:\Program Files\vJoy\x64\vJoyConfig.exe",
        r"C:\Program Files (x86)\vJoy\x64\vJoyConfig.exe",
        r"C:\Program Files\vJoy\vJoyConfig.exe",
    ):
        if p and os.path.isfile(p):
            return p
    return None


def commands(cfg, exe: str = "vJoyConfig.exe") -> List[str]:
    """One vJoyConfig line per device the config uses."""
    out = []
    for d in cfg.vjoy_ids():
        povs = cfg.povs_for(d)
        buttons = min(int(cfg.buttons_for(d) if hasattr(cfg, "buttons_for") else getattr(cfg, "vjoy_buttons", 32)), 128)
        out.append(f'"{exe}" {d} -f -a {AXES} -b {buttons} -p {povs}')
    return out


def run_setup(cfg, dry_run: bool = False) -> dict:
    """Run the commands elevated and wait. Returns what ran."""
    exe = find_vjoyconfig()
    cmds = commands(cfg, exe or "vJoyConfig.exe")
    if dry_run or sys.platform != "win32":
        return {"dry_run": True, "commands": cmds, "exe": exe}
    if exe is None:
        raise FileNotFoundError(
            "vJoyConfig.exe not found (usually C:\\Program Files\\vJoy\\x64). "
            "Is vJoy installed? Set VJOYCONFIG to its path if it lives elsewhere.")
    batch = " && ".join(cmds)
    # PowerShell elevates and waits; one UAC prompt for the whole batch. No console
    # windows of its own (the app may run under pythonw, which has none to share).
    ps = ("Start-Process -FilePath cmd.exe -Verb RunAs -Wait -WindowStyle Hidden -ArgumentList "
          + "'/c " + batch.replace("'", "''") + "'")
    proc = subprocess.run(["powershell", "-NoProfile", "-Command", ps],
                          capture_output=True, text=True, timeout=180,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip() or proc.stdout.strip() or "vJoyConfig failed")
    return {"commands": cmds, "exe": exe,
            "note": "vJoy devices reconfigured. Toggle the engine off and on (or Reconnect) so it "
                    "picks the new devices up; if the game was open, restart it."}
