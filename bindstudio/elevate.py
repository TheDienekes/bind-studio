"""Run commands as administrator, behind one Windows permission prompt."""

from __future__ import annotations

import subprocess
from typing import List

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
REFUSED = 1223                    # what Windows answers when the user says no


def script(cmds: List[str]) -> str:
    """The PowerShell that asks, runs all of ``cmds`` and waits.

    ``/s`` and the quotes around the whole line matter: without them cmd.exe
    drops the first and the last quote of a line that starts with one, and a
    second quoted path on the same line makes it run nothing at all. ``&``
    and not ``&&``: whether it worked is read back from the driver afterwards,
    one command that had nothing to do must not stop the others."""
    line = '/s /c "' + " & ".join(cmds) + '"'
    return ("try { Start-Process -FilePath cmd.exe -Verb RunAs -Wait -WindowStyle Hidden -ErrorAction Stop -ArgumentList '"
            + line.replace("'", "''") + "' } catch { $said = $_.Exception.Message; "
            # the answer "no" only comes back as text, in the language of this Windows
            f"if ($said.Contains((New-Object ComponentModel.Win32Exception {REFUSED}).Message)) {{ exit {REFUSED} }}; "
            "[Console]::Error.WriteLine($said); exit 1 }")


def run(cmds: List[str]) -> None:
    proc = subprocess.run(["powershell", "-NoProfile", "-Command", script(cmds)], stdin=subprocess.DEVNULL,
                          capture_output=True, text=True, timeout=180, creationflags=NO_WINDOW)
    if proc.returncode == REFUSED:
        raise RuntimeError("Windows asked for permission and the answer was no. Nothing was changed.")
    if proc.returncode:
        raise RuntimeError(proc.stderr.strip() or proc.stdout.strip() or "Windows could not run it.")
