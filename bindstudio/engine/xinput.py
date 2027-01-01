"""Xbox controllers, read through XInput.

Windows lists an Xbox controller as a HID device (its path holds ``&IG_``),
but never sends its input there: a program that reads that device waits for
ever. SDL says the same and leaves these to another driver. So this asks
XInput, and hands the answer on as the HID report the controller describes,
the one DirectInput games know: A is button 1, both triggers share an axis.

XboxPad has the methods of a hidapi device that hid_reader uses.
"""

from __future__ import annotations

import ctypes
import struct
import sys
from typing import List, Optional, Tuple

#: What Windows' own HID side of an Xbox controller says it has: five axes, 16 buttons, a hat.
DESCRIPTOR = bytes.fromhex(
    "05010905a1010900a10009300931150025ff350045ff751095028102c00900a10009330934150025ff751095028102c00900a1000932"
    "150025ff751095018102c005091901291015002501750195104500810205010939150125083500463b10650e7504950181427504950181"
    "03750895028103c0")

SLOTS = range(4)
#: XInput's bits in the order of the HID buttons: A B X Y LB RB View Menu, left and right stick press.
_BUTTONS = (0x1000, 0x2000, 0x4000, 0x8000, 0x0100, 0x0200, 0x0020, 0x0010, 0x0040, 0x0080)
#: (right - left, up - down) of the D-pad -> the hat, 1 = up and on clockwise, 0 = nothing
_HAT = {(0, 1): 1, (1, 1): 2, (1, 0): 3, (1, -1): 4, (0, -1): 5, (-1, -1): 6, (-1, 0): 7, (-1, 1): 8}


class _Gamepad(ctypes.Structure):
    _fields_ = [("buttons", ctypes.c_uint16), ("lt", ctypes.c_uint8), ("rt", ctypes.c_uint8),
                ("lx", ctypes.c_int16), ("ly", ctypes.c_int16), ("rx", ctypes.c_int16), ("ry", ctypes.c_int16)]


class _State(ctypes.Structure):
    _fields_ = [("packet", ctypes.c_uint32), ("pad", _Gamepad)]


_dll = None


def _library():
    global _dll
    if _dll is None and sys.platform == "win32":
        for name in ("xinput1_4", "xinput1_3", "xinput9_1_0"):
            try:
                _dll = ctypes.WinDLL(name)
                break
            except OSError:
                continue
    return _dll


def read(slot: int) -> Optional[Tuple[int, tuple]]:
    """(packet number, (buttons, lt, rt, lx, ly, rx, ry)) of one of XInput's
    four places, None when nothing is there."""
    dll = _library()
    state = _State()
    if dll is None or dll.XInputGetState(slot, ctypes.byref(state)) != 0:
        return None
    p = state.pad
    return state.packet, (p.buttons, p.lt, p.rt, p.lx, p.ly, p.rx, p.ry)


def is_xinput(path) -> bool:
    """Is this HID path the one of a controller that only XInput can read?"""
    text = path.decode("utf-8", "replace") if isinstance(path, (bytes, bytearray)) else str(path or "")
    return "&ig_" in text.lower()


def report(buttons: int, lt: int, rt: int, lx: int, ly: int, rx: int, ry: int) -> bytes:
    """One HID report as DESCRIPTOR lays it out (it has no report id)."""
    bits = sum(1 << n for n, mask in enumerate(_BUTTONS) if buttons & mask)
    way = (bool(buttons & 8) - bool(buttons & 4), bool(buttons & 1) - bool(buttons & 2))
    # HID counts down and towards you as up; the left trigger pulls the shared axis up, the right one down
    return struct.pack("<5HHB2x", lx + 32768, 32767 - ly, rx + 32768, 32767 - ry, 32768 + (lt - rt) * 128,
                       bits, _HAT.get(way, 0))


class XboxPad:
    """``paths``: every XInput controller Windows lists. XInput does not say
    which of its places is which HID device, so with several plugged in they
    are matched in order."""

    def __init__(self, paths):
        self._paths = sorted(paths)
        self._slot: Optional[int] = None
        self._packet: Optional[int] = None

    def open_path(self, path) -> None:
        here = [s for s in SLOTS if read(s) is not None]
        at = self._paths.index(path) if path in self._paths else 0
        if at >= len(here):
            raise OSError("XInput does not see it")
        self._slot = here[at]

    def set_nonblocking(self, _on) -> None:
        pass

    def get_report_descriptor(self) -> List[int]:
        return list(DESCRIPTOR)

    def read(self, _length: int) -> List[int]:
        """The state now, or [] when nothing changed since the last call."""
        if self._slot is None:
            raise ValueError("not open")
        got = read(self._slot)
        if got is None:
            raise OSError("unplugged")
        packet, state = got
        if packet == self._packet:
            return []
        self._packet = packet
        return list(report(*state))

    def close(self) -> None:
        self._slot = self._packet = None
