#!/usr/bin/env python3
"""SPIKE — untested. Written on Linux against the documented vJoy SDK; run on
the Windows PC with vJoy installed and watch joy.cpl while it runs.

Question it answers: can we drive the vJoy device ourselves, without Gremlin?
If this works, the output half of a Phase 2 engine is a small file.

    python spikes/feed_vjoy.py            # device 1, 5 seconds
    python spikes/feed_vjoy.py 2 10       # device 2, 10 seconds

Needs: 64-bit Python (to load the x64 DLL) and vJoy installed. The DLL is
normally at  C:\\Program Files\\vJoy\\x64\\vJoyInterface.dll ; set VJOY_DLL to
override. Close Joystick Gremlin first — only one process may own a device.

What it does: acquires the device, sweeps axis X from min to max and back,
toggles button 1 every half second, spins POV 1 through the compass, then
releases the device and resets it.
"""

from __future__ import annotations

import ctypes
import math
import os
import sys
import time
from ctypes import wintypes

# HID usages for the eight vJoy axes, in vJoy order (matches Gremlin's 1..8)
HID_USAGE = {
    1: 0x30,  # X
    2: 0x31,  # Y
    3: 0x32,  # Z
    4: 0x33,  # Rx
    5: 0x34,  # Ry
    6: 0x35,  # Rz
    7: 0x36,  # Slider  (Elite: Joy_UAxis)
    8: 0x37,  # Dial    (Elite: Joy_VAxis)
}
AXIS_MIN, AXIS_MAX = 0x0001, 0x8000
STATUS = {0: "OWN (already ours)", 1: "FREE", 2: "BUSY (another process owns it — close Gremlin)",
          3: "MISSING (not configured in vJoyConf)", 4: "UNKNOWN"}


def load_dll() -> ctypes.WinDLL:
    candidates = [
        os.environ.get("VJOY_DLL"),
        r"C:\Program Files\vJoy\x64\vJoyInterface.dll",
        r"C:\Program Files (x86)\vJoy\x64\vJoyInterface.dll",
        "vJoyInterface.dll",
    ]
    last = None
    for path in candidates:
        if not path:
            continue
        try:
            dll = ctypes.WinDLL(path)
            print(f"  loaded {path}")
            return dll
        except OSError as exc:
            last = exc
    raise SystemExit(f"could not load vJoyInterface.dll ({last}). "
                     "Is vJoy installed? Is this Python 64-bit?")


def bind(dll: ctypes.WinDLL):
    """Declare the handful of SDK calls we use, with proper C signatures."""
    dll.vJoyEnabled.restype = wintypes.BOOL
    dll.GetVJDStatus.argtypes = [wintypes.UINT]
    dll.GetVJDStatus.restype = ctypes.c_int
    dll.AcquireVJD.argtypes = [wintypes.UINT]
    dll.AcquireVJD.restype = wintypes.BOOL
    dll.RelinquishVJD.argtypes = [wintypes.UINT]
    dll.RelinquishVJD.restype = None
    dll.ResetVJD.argtypes = [wintypes.UINT]
    dll.ResetVJD.restype = wintypes.BOOL
    dll.SetAxis.argtypes = [wintypes.LONG, wintypes.UINT, wintypes.UINT]
    dll.SetAxis.restype = wintypes.BOOL
    dll.SetBtn.argtypes = [wintypes.BOOL, wintypes.UINT, ctypes.c_ubyte]
    dll.SetBtn.restype = wintypes.BOOL
    dll.SetContPov.argtypes = [wintypes.DWORD, wintypes.UINT, ctypes.c_ubyte]
    dll.SetContPov.restype = wintypes.BOOL
    dll.GetVJDAxisExist.argtypes = [wintypes.UINT, wintypes.UINT]
    dll.GetVJDAxisExist.restype = wintypes.BOOL
    dll.GetVJDButtonNumber.argtypes = [wintypes.UINT]
    dll.GetVJDButtonNumber.restype = ctypes.c_int
    dll.GetVJDContPovNumber.argtypes = [wintypes.UINT]
    dll.GetVJDContPovNumber.restype = ctypes.c_int
    dll.GetVJDDiscPovNumber.argtypes = [wintypes.UINT]
    dll.GetVJDDiscPovNumber.restype = ctypes.c_int
    dll.DriverMatch.argtypes = [ctypes.POINTER(wintypes.WORD), ctypes.POINTER(wintypes.WORD)]
    dll.DriverMatch.restype = wintypes.BOOL


def describe(dll, rid: int) -> None:
    dll_ver, drv_ver = wintypes.WORD(0), wintypes.WORD(0)
    match = dll.DriverMatch(ctypes.byref(dll_ver), ctypes.byref(drv_ver))
    print(f"  driver 0x{drv_ver.value:04x}  dll 0x{dll_ver.value:04x}  "
          f"{'match' if match else 'MISMATCH - reinstall vJoy'}")
    axes = [n for n, usage in HID_USAGE.items() if dll.GetVJDAxisExist(rid, usage)]
    print(f"  device {rid}: status {STATUS.get(dll.GetVJDStatus(rid), '?')}")
    print(f"  axes present: {axes}  ({len(axes)}/8)")
    print(f"  buttons: {dll.GetVJDButtonNumber(rid)}   "
          f"continuous POVs: {dll.GetVJDContPovNumber(rid)}   "
          f"discrete POVs: {dll.GetVJDDiscPovNumber(rid)}")


def main() -> int:
    rid = int(sys.argv[1]) if len(sys.argv) > 1 else 1
    seconds = float(sys.argv[2]) if len(sys.argv) > 2 else 5.0

    print("BindStudio spike: feed vJoy")
    if sys.platform != "win32":
        print("  this only runs on Windows.")
        return 2
    if ctypes.sizeof(ctypes.c_void_p) != 8:
        print("  32-bit Python cannot load the x64 DLL. Use 64-bit Python.")
        return 2

    dll = load_dll()
    bind(dll)
    if not dll.vJoyEnabled():
        print("  vJoy driver is not enabled. Install/enable it, then retry.")
        return 1
    describe(dll, rid)

    status = dll.GetVJDStatus(rid)
    if status not in (0, 1):
        print(f"  cannot acquire: {STATUS.get(status)}")
        return 1
    if not dll.AcquireVJD(rid):
        print("  AcquireVJD failed")
        return 1
    print(f"  acquired device {rid}. Open joy.cpl -> vJoy Device -> Properties and watch.")

    try:
        dll.ResetVJD(rid)
        t0 = time.time()
        frame = 0
        while time.time() - t0 < seconds:
            t = time.time() - t0
            # X sweeps as a sine, Y as a cosine, so the crosshair draws a circle
            x = int((math.sin(t * 2) + 1) / 2 * (AXIS_MAX - AXIS_MIN) + AXIS_MIN)
            y = int((math.cos(t * 2) + 1) / 2 * (AXIS_MAX - AXIS_MIN) + AXIS_MIN)
            dll.SetAxis(x, rid, HID_USAGE[1])
            dll.SetAxis(y, rid, HID_USAGE[2])
            # button 1 toggles every half second
            dll.SetBtn(int(t * 2) % 2 == 0, rid, 1)
            # POV 1 spins: hundredths of a degree, 0..35999
            dll.SetContPov(int((t * 90) % 360) * 100, rid, 1)
            frame += 1
            time.sleep(1 / 120)
        print(f"  {frame} frames in {seconds:.0f}s")
    finally:
        dll.ResetVJD(rid)
        dll.RelinquishVJD(rid)
        print("  released.")

    print()
    print("If joy.cpl showed the crosshair circling, button 1 blinking and the POV")
    print("spinning, the output half of an engine is ~80 lines. Paste this back.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
