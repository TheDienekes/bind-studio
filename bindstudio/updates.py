"""New versions, straight from the releases on GitHub.

Bind Studio asks GitHub which releases there are, and offers the newest one.
Nothing is downloaded or installed until the user presses Update. Then it
fetches that release's installer, checks it against the SHA-256 GitHub keeps
for the file, and starts it. The installer waits until the app has closed,
replaces the program and opens the app again. Layouts and settings live in the
data folder, which the installer never touches.

What makes a release show up here:

* the tag is the version, ``v1.4.0``; a test version is ``v1.4.0-beta.1`` or
  has "pre-release" ticked on GitHub, and only goes to people who asked for it
* the installer ``BindStudio-Setup-1.4.0.exe`` is attached to it
* it is published; GitHub doesn't show drafts to anyone else
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import ssl
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from typing import Callable, List, Optional

from hosas.files import replacing

REPO = "https://github.com/TheDienekes/bind-studio"
FEED = "https://api.github.com/repos/TheDienekes/bind-studio/releases?per_page=30"
DOWNLOADS = REPO + "/releases/download/"
EVERY = 24 * 3600                 # seconds between looks while the app stays open
BIGGEST = 500 * 1024 * 1024       # an installer is about 30 MB
RUNNING = "Local\\BindStudio.Updating"       # the installer holds this once Windows let it start
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

_VERSION = re.compile(r"v?(\d{1,6})\.(\d{1,6})\.(\d{1,6})(?:-([0-9A-Za-z]+(?:\.[0-9A-Za-z]+)*))?")


def order(version: str) -> Optional[tuple]:
    """Something to compare versions by, None when it isn't one. 1.4.0-beta.2
    comes before 1.4.0-beta.10, and both before 1.4.0."""
    m = _VERSION.fullmatch(str(version or ""))
    if not m:
        return None
    pre = m.group(4)
    parts = tuple((0, int(p), "") if p.isdecimal() else (1, 0, p) for p in pre.split(".")) if pre else ()
    return (int(m.group(1)), int(m.group(2)), int(m.group(3)), 0 if pre else 1, parts)


def usable(release: dict) -> Optional[dict]:
    """One entry of GitHub's list as an offer, or None when something we need
    is missing. A release without a checksum is never offered."""
    try:
        version = str(release["tag_name"]).removeprefix("v")
        if order(version) is None or release.get("draft"):
            return None
        name = f"BindStudio-Setup-{version}.exe"
        asset = next(a for a in release["assets"] if a["name"] == name)
        kind, _, digest = str(asset.get("digest") or "").partition(":")
        if (kind != "sha256" or not re.fullmatch(r"[0-9a-f]{64}", digest) or not 0 < int(asset["size"]) <= BIGGEST
                or asset["browser_download_url"] != f"{DOWNLOADS}{release['tag_name']}/{name}"):
            return None
        return {"version": version, "test": bool(release.get("prerelease")) or "-" in version, "name": name,
                "url": asset["browser_download_url"], "sha256": digest, "size": int(asset["size"]),
                "page": f"{REPO}/releases/tag/{release['tag_name']}"}
    except (KeyError, TypeError, ValueError, StopIteration, AttributeError):
        return None


def newest(releases: List[dict], have: str, tests: bool) -> Optional[dict]:
    """The best offer that is newer than ``have``."""
    offers = [o for o in map(usable, releases if isinstance(releases, list) else []) if o and (tests or not o["test"])]
    best = max(offers, key=lambda o: order(o["version"]), default=None)
    return best if best and order(best["version"]) > (order(have) or ()) else None


def _get(url: str, headers: Optional[dict] = None):
    request = urllib.request.Request(url, headers={"User-Agent": "BindStudio", **(headers or {})})
    try:
        return urllib.request.urlopen(request, timeout=20)
    except urllib.error.URLError as exc:
        if sys.platform != "win32" or not isinstance(exc.reason, ssl.SSLCertVerificationError):
            raise
        # A new Windows fetches root certificates only when a Windows program
        # first needs them, and Python just reads the ones that are there.
        curl = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "curl.exe")
        subprocess.run([curl, "-sIL", "--max-time", "20", url], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, timeout=30, creationflags=NO_WINDOW)
        return urllib.request.urlopen(request, timeout=20)


def _why(exc: Exception) -> str:
    if isinstance(exc, RuntimeError):
        return str(exc)
    if isinstance(exc, urllib.error.HTTPError):
        return "GitHub is busy. Try again in an hour." if exc.code in (403, 429) else f"GitHub answered with error {exc.code}. Try again later."
    if isinstance(exc, (urllib.error.URLError, TimeoutError, ConnectionError)):
        return "GitHub can't be reached. Check your internet connection."
    return f"{type(exc).__name__}: {exc}"


def sha256_of(path: str) -> str:
    with open(path, "rb") as fh:
        return hashlib.file_digest(fh, "sha256").hexdigest()


def installed_copy() -> bool:
    """Only what our installer put there can be updated by it: not the source
    tree, and not an exe somebody built or copied by hand."""
    return bool(getattr(sys, "frozen", False)) and sys.platform == "win32" and \
        os.path.isfile(os.path.join(os.path.dirname(os.path.abspath(sys.executable)), "unins000.exe"))


def _installer_running() -> bool:
    import ctypes
    from ctypes import wintypes
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.OpenMutexW.argtypes, k.OpenMutexW.restype = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR], wintypes.HANDLE
    k.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = k.OpenMutexW(0x00100000, False, RUNNING)           # SYNCHRONIZE
    if handle:
        k.CloseHandle(handle)
        return True
    return ctypes.get_last_error() == 5                         # it is there, but belongs to the administrator


class Updates:
    """``close`` is called once the installer is running and must end the app."""

    def __init__(self, root: str, have: str, close: Callable[[], None]):
        self._folder = os.path.join(root, "updates")
        self._file = os.path.join(self._folder, "settings.json")
        self._have, self._close = have, close
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._releases: list = []
        self._offer: Optional[dict] = None
        self._state, self._done, self._error, self._checked = "idle", 0, None, None
        saved = self._read()
        self._auto, self._tests = saved.get("auto") is not False, saved.get("tests") is True

    def _read(self) -> dict:
        try:
            with open(self._file, encoding="utf-8") as fh:
                data = json.load(fh)
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _save(self, **more) -> None:
        os.makedirs(self._folder, exist_ok=True)
        with replacing(self._file) as fh:
            json.dump({"auto": self._auto, "tests": self._tests, **more}, fh, indent=1)

    # ---------------------------------------------------------------- for the page

    def view(self) -> dict:
        with self._lock:
            offer = self._offer
            return {"have": self._have, "state": self._state, "error": self._error, "auto": self._auto, "tests": self._tests,
                    "checked": self._checked, "can": installed_copy(),
                    "progress": round(100 * self._done / offer["size"]) if offer and self._state == "downloading" else None,
                    "offer": {k: offer[k] for k in ("version", "test", "page")} if offer else None}

    def change(self, patch: dict) -> None:
        with self._lock:
            if isinstance(patch.get("auto"), bool):
                self._auto = patch["auto"]
            if isinstance(patch.get("tests"), bool) and self._state not in ("downloading", "starting"):
                self._tests = patch["tests"]
                self._offer = newest(self._releases, self._have, self._tests)
            self._save()

    # ---------------------------------------------------------------- looking

    def after_update(self) -> Optional[str]:
        """Called once at the start: says how the last update ended."""
        wanted = self._read().get("installing")
        if not wanted:
            return None
        try:
            self._save()
        except OSError:
            pass
        if order(self._have) and order(wanted) and order(self._have) >= order(wanted):
            return f"Bind Studio is now version {self._have}. Your layouts are as you left them."
        return f"The update to {wanted} didn't finish, so this is still {self._have}. Your layouts are as you left them. You can try again under Settings."

    def tidy(self) -> bool:
        """Remove installers that are done. False: one is still in use, because
        the installer that opened this app needs a moment to end itself."""
        with self._lock:
            if self._state in ("downloading", "starting"):
                return True
            try:
                for name in os.listdir(self._folder):
                    if name.startswith("BindStudio-Setup-"):
                        os.remove(os.path.join(self._folder, name))
            except FileNotFoundError:
                pass
            except OSError:
                return False
            return True

    def watch(self) -> None:
        def run():
            for _ in range(20):                      # let the window come up first
                if self._stop.wait(3):
                    return
                if self.tidy():
                    break
            while True:
                if self._auto:
                    self.check(quiet=True)
                if self._stop.wait(EVERY):
                    return
        threading.Thread(target=run, daemon=True).start()

    def stop(self) -> None:
        self._stop.set()

    def check(self, quiet: bool = False) -> None:
        """``quiet``: nobody asked, so being offline is not worth a message."""
        with self._lock:
            if self._state != "idle":
                return
            self._state, self._error = "checking", None
        found, error = None, None
        try:
            with _get(FEED, {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}) as answer:
                found = json.loads(answer.read(20 * 1024 * 1024))
            if not isinstance(found, list):
                raise RuntimeError("GitHub's answer could not be read. Try again later.")
        except Exception as exc:
            error = _why(exc)
        with self._lock:
            self._state = "idle"
            if error is None:
                self._releases, self._checked = found, time.time()
                self._offer = newest(found, self._have, self._tests)
            elif not quiet:
                self._error = error

    # ---------------------------------------------------------------- installing

    def install(self) -> None:
        """Start the update in the background; view() says how it goes."""
        if not installed_copy():
            raise RuntimeError("This copy of Bind Studio wasn't put here by the installer. Get the new version from the download page.")
        with self._lock:
            if self._state != "idle":
                return
            if not self._offer:
                raise RuntimeError("There is no newer version.")
            self._state, self._error, self._done = "downloading", None, 0
            offer = self._offer
        threading.Thread(target=self._install, args=(offer,), daemon=True).start()

    def _install(self, offer: dict) -> None:
        try:
            path = self._download(offer)
            with self._lock:
                self._state = "starting"
            self._save(installing=offer["version"])
            self._launch(path)
        except Exception as exc:
            try:
                self._save()
            except OSError:
                pass
            with self._lock:
                self._state, self._error = "idle", _why(exc)
            return
        self._close()

    def _download(self, offer: dict) -> str:
        os.makedirs(self._folder, exist_ok=True)
        path = os.path.join(self._folder, offer["name"])
        if os.path.isfile(path) and sha256_of(path) == offer["sha256"]:
            return path
        part, digest, done = path + ".part", hashlib.sha256(), 0
        try:
            with _get(offer["url"]) as answer, open(part, "wb") as fh:
                while block := answer.read(256 * 1024):
                    done += len(block)
                    if done > offer["size"]:
                        break
                    digest.update(block)
                    fh.write(block)
                    self._done = done
            if done != offer["size"] or digest.hexdigest() != offer["sha256"]:
                raise RuntimeError("The download didn't match the file on GitHub, so it was thrown away. Try again.")
            os.replace(part, path)
        finally:
            if os.path.exists(part):
                os.remove(part)
        return path

    def _launch(self, path: str, patience: float = 300) -> None:
        """Start the installer and wait until it really runs: first Windows asks
        for permission, and when the answer is no the app just stays open."""
        env = {**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"}      # it opens the new version, which must not think it is part of this one
        proc = subprocess.Popen([path, "/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/NORESTARTAPPLICATIONS", "/UPDATE=1",
                                 "/LOG=" + os.path.join(self._folder, "install.log")],
                                env=env, close_fds=True, cwd=self._folder)
        end = time.time() + patience
        while time.time() < end:
            if _installer_running():
                return
            if proc.poll() is not None:
                break
            time.sleep(0.2)
        else:
            proc.kill()
        raise RuntimeError("The update didn't start, because Windows didn't get permission for it. Nothing was changed.")
