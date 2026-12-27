"""vJoy output through the SDK DLL. Lifted from spikes/feed_vjoy.py, which
ran on the real device: driver 0x0219, 8 axes, 64 buttons, 2 POVs, 116 fps.
"""

from __future__ import annotations

import ctypes
import os
import sys
from typing import Optional

#: HID usages for the eight vJoy axes, in vJoy order (matches Gremlin's 1..8)
HID_USAGE = {1: 0x30, 2: 0x31, 3: 0x32, 4: 0x33, 5: 0x34, 6: 0x35, 7: 0x36, 8: 0x37}
AXIS_MIN, AXIS_MAX = 0x0001, 0x8000
STATUS = {0: "own", 1: "free", 2: "busy", 3: "missing", 4: "unknown"}

POV_NEUTRAL = 0xFFFFFFFF


class VJoyError(Exception):
    pass


class VJoy:
    """One acquired vJoy device. Use as a context manager or call release()."""

    def __init__(self, device_id: int = 1, dll_path: Optional[str] = None):
        self.device_id = device_id
        self._dll = None
        self._owned = False
        self._dll_path = dll_path
        self.driver_version = 0
        self.dll_version = 0

    # ------------------------------------------------------------ loading

    @staticmethod
    def candidates(explicit: Optional[str] = None):
        return [
            p for p in (
                explicit,
                os.environ.get("VJOY_DLL"),
                r"C:\Program Files\vJoy\x64\vJoyInterface.dll",
                r"C:\Program Files (x86)\vJoy\x64\vJoyInterface.dll",
                "vJoyInterface.dll",
            ) if p
        ]

    def load(self):
        if sys.platform != "win32":
            raise VJoyError("vJoy only exists on Windows")
        if ctypes.sizeof(ctypes.c_void_p) != 8:
            raise VJoyError("64-bit Python is needed to load the x64 vJoy DLL")
        last = None
        for path in self.candidates(self._dll_path):
            try:
                self._dll = ctypes.WinDLL(path)
                break
            except OSError as exc:
                last = exc
        if self._dll is None:
            raise VJoyError(f"vJoyInterface.dll not found ({last}); is vJoy installed?")
        self._bind()
        if not self._dll.vJoyEnabled():
            raise VJoyError("vJoy driver is not enabled")
        from ctypes import wintypes
        dll_ver, drv_ver = wintypes.WORD(0), wintypes.WORD(0)
        self._dll.DriverMatch(ctypes.byref(dll_ver), ctypes.byref(drv_ver))
        self.driver_version, self.dll_version = drv_ver.value, dll_ver.value
        return self

    def _bind(self):
        from ctypes import wintypes
        d = self._dll
        d.vJoyEnabled.restype = wintypes.BOOL
        d.GetVJDStatus.argtypes = [wintypes.UINT]; d.GetVJDStatus.restype = ctypes.c_int
        d.AcquireVJD.argtypes = [wintypes.UINT]; d.AcquireVJD.restype = wintypes.BOOL
        d.RelinquishVJD.argtypes = [wintypes.UINT]; d.RelinquishVJD.restype = None
        d.ResetVJD.argtypes = [wintypes.UINT]; d.ResetVJD.restype = wintypes.BOOL
        d.SetAxis.argtypes = [wintypes.LONG, wintypes.UINT, wintypes.UINT]; d.SetAxis.restype = wintypes.BOOL
        d.SetBtn.argtypes = [wintypes.BOOL, wintypes.UINT, ctypes.c_ubyte]; d.SetBtn.restype = wintypes.BOOL
        d.SetContPov.argtypes = [wintypes.DWORD, wintypes.UINT, ctypes.c_ubyte]; d.SetContPov.restype = wintypes.BOOL
        d.GetVJDAxisExist.argtypes = [wintypes.UINT, wintypes.UINT]; d.GetVJDAxisExist.restype = wintypes.BOOL
        d.GetVJDButtonNumber.argtypes = [wintypes.UINT]; d.GetVJDButtonNumber.restype = ctypes.c_int
        d.GetVJDContPovNumber.argtypes = [wintypes.UINT]; d.GetVJDContPovNumber.restype = ctypes.c_int
        d.DriverMatch.argtypes = [ctypes.POINTER(wintypes.WORD), ctypes.POINTER(wintypes.WORD)]
        d.DriverMatch.restype = wintypes.BOOL

    # ------------------------------------------------------------ lifecycle

    def status(self) -> str:
        return STATUS.get(self._dll.GetVJDStatus(self.device_id), "unknown")

    def describe(self) -> dict:
        d, rid = self._dll, self.device_id
        return {
            "device": rid,
            "status": self.status(),
            "axes": [n for n, u in HID_USAGE.items() if d.GetVJDAxisExist(rid, u)],
            "buttons": d.GetVJDButtonNumber(rid),
            "povs": d.GetVJDContPovNumber(rid),
            "driver": f"0x{self.driver_version:04x}",
        }

    def acquire(self):
        st = self.status()
        if st == "own":
            self._owned = True
            return self
        if st != "free":
            raise VJoyError(f"vJoy device {self.device_id} is {st}"
                            + (": another program is using it. Close Joystick Gremlin, or a second copy of Bind Studio" if st == "busy" else
                               ". Press Set up on the Home page to make it" if st == "missing" else ""))
        if not self._dll.AcquireVJD(self.device_id):
            raise VJoyError("AcquireVJD failed")
        self._owned = True
        self._dll.ResetVJD(self.device_id)
        return self

    def release(self):
        if self._owned and self._dll is not None:
            try:
                self._dll.ResetVJD(self.device_id)
                self._dll.RelinquishVJD(self.device_id)
            finally:
                self._owned = False

    @property
    def owned(self) -> bool:
        return self._owned

    def __enter__(self):
        return self.load().acquire()

    def __exit__(self, *_):
        self.release()

    # ------------------------------------------------------------ writes

    def set_axis(self, number: int, value: float) -> None:
        """value in -1.0 .. 1.0"""
        if number not in HID_USAGE:               # a layout made elsewhere can name a 9th axis
            return
        value = max(-1.0, min(1.0, value))
        raw = int((value + 1.0) / 2.0 * (AXIS_MAX - AXIS_MIN) + AXIS_MIN)
        self._dll.SetAxis(raw, self.device_id, HID_USAGE[number])

    def set_button(self, number: int, pressed: bool) -> None:
        self._dll.SetBtn(bool(pressed), self.device_id, number)

    def set_pov(self, number: int, direction: Optional[int]) -> None:
        """direction 0..7 clockwise from up (hat convention), or None for centre."""
        if direction is None or direction < 0 or direction > 7:
            self._dll.SetContPov(POV_NEUTRAL, self.device_id, number)
        else:
            self._dll.SetContPov(direction * 4500, self.device_id, number)


class FakeVJoy:
    """Records writes instead of making them. Same surface as VJoy."""

    def __init__(self, device_id: int = 1):
        self.device_id = device_id
        self.axes, self.buttons, self.povs = {}, {}, {}
        self._owned = False
        self.acquire_count = 0

    def load(self): return self
    def acquire(self): self._owned = True; self.acquire_count += 1; return self
    def release(self): self._owned = False
    @property
    def owned(self): return self._owned
    def status(self): return "own" if self._owned else "free"
    def describe(self): return {"device": self.device_id, "status": self.status(),
                                "axes": list(range(1, 9)), "buttons": 64, "povs": 2, "driver": "fake"}
    def set_axis(self, n, v): self.axes[n] = max(-1.0, min(1.0, v))
    def set_button(self, n, p): self.buttons[n] = bool(p)
    def set_pov(self, n, d): self.povs[n] = d
