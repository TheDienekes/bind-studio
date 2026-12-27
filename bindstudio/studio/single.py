"""One Bind Studio at a time: two engines would fight over the virtual
controllers. Starting it again brings the open window to the front."""

from __future__ import annotations

import sys
import time

NAME = "Local\\BindStudio.OneWindow"
TITLE = "Bind Studio"
_held = None


def _api():
    import ctypes
    from ctypes import wintypes
    k, u = ctypes.WinDLL("kernel32", use_last_error=True), ctypes.WinDLL("user32")
    k.CreateMutexW.argtypes, k.CreateMutexW.restype = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR], wintypes.HANDLE
    k.CloseHandle.argtypes = [wintypes.HANDLE]
    u.FindWindowW.argtypes, u.FindWindowW.restype = [wintypes.LPCWSTR, wintypes.LPCWSTR], wintypes.HWND
    for name in ("IsIconic", "IsHungAppWindow", "SetForegroundWindow"):
        getattr(u, name).argtypes = [wintypes.HWND]
    u.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    u.MessageBoxW.argtypes = [wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.UINT]
    return ctypes, k, u


def claim(wait: float = 6.0) -> bool:
    """True: this is the only copy, go on. False: another one is open and has
    been brought to the front (or, when it hangs, the user has been told)."""
    global _held
    if sys.platform != "win32":
        return True
    ctypes, k, u = _api()
    end = time.time() + wait
    while True:
        handle = k.CreateMutexW(None, False, NAME)
        if handle and ctypes.get_last_error() != 183:        # 183: it exists already
            _held = handle
            return True
        if not handle:
            return True                                      # Windows won't say: better two than none
        k.CloseHandle(handle)
        window = u.FindWindowW(None, TITLE)
        if window and u.IsHungAppWindow(window):
            u.MessageBoxW(None, "Bind Studio is already open but it is not answering.\n\n"
                                "Close it (right-click it in the taskbar, Close window), then start it again.", TITLE, 0x30)
            return False
        if window:
            if u.IsIconic(window):
                u.ShowWindow(window, 9)
            u.SetForegroundWindow(window)
            return False
        if time.time() > end:                                # it is closing, slowly; don't keep the user waiting
            return True
        time.sleep(0.2)


def release() -> None:
    """Before the app restarts itself."""
    global _held
    if _held:
        _api()[1].CloseHandle(_held)
        _held = None
