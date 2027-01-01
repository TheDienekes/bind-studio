"""Open a physical stick by USB serial and hand back its latest raw report.

Identity by serial is the result of spikes/identify_sticks.py: the two
VelocityOnes carry unique serials, stable across reboots and ports, which is
the only thing that reliably tells two identical sticks apart.
"""

from __future__ import annotations

import hashlib
import re
import threading
from typing import Optional

from bindstudio.engine import xinput

VELOCITYONE = (0x10F5, 0x7055)
REPORT_LEN = 256


#: HID usages that mean "game controller": joystick, gamepad, multi-axis.
GAME_USAGES = (4, 5, 8)


class HidError(Exception):
    pass


def _hid():
    try:
        import hid
    except ImportError:
        raise HidError("hidapi is not installed:  pip install hidapi") from None
    return hid


def _open_path(hid, path):
    """An open, non-blocking device. An Xbox controller is read through XInput,
    because Windows never sends its input to the HID device."""
    if xinput.is_xinput(path):
        dev = xinput.XboxPad({i["path"] for i in hid.enumerate() if xinput.is_xinput(i.get("path"))})
    else:
        dev = hid.device()
    dev.open_path(path)
    dev.set_nonblocking(True)
    return dev


def enumerate_sticks(vid: int = VELOCITYONE[0], pid: int = VELOCITYONE[1]):
    """[{serial, path, product}] for every joystick interface of that model."""
    hid = _hid()
    out = []
    for info in hid.enumerate(vid, pid):
        if info.get("usage_page") != 1 or info.get("usage") not in GAME_USAGES:
            continue
        out.append({
            "serial": (info.get("serial_number") or "").strip(),
            "path": info["path"],
            "product": info.get("product_string") or "",
        })
    return out


#: Virtual devices we create ourselves (vJoy) - never a "new controller" to set up.
VIRTUAL_VIDPIDS = {(0x1234, 0xBEAD)}


def is_virtual(vid: int, pid: int) -> bool:
    return (int(vid or 0), int(pid or 0)) in VIRTUAL_VIDPIDS


def _where(path) -> tuple:
    r"""(which part of a controller, which USB socket) from a Windows path like
    ``\\\\?\\hid#vid_10f5&pid_7055&mi_00&col01#7&1a2b3c4d&0&0000#{...}``."""
    text = path.decode("utf-8", "replace") if isinstance(path, (bytes, bytearray)) else str(path or "")
    bits = text.lower().split("#")
    if len(bits) < 3:
        return "", text
    return "&".join(re.findall(r"(?:mi|col)_?\w+", bits[1])), bits[2]


def port_serial(serial: str, path) -> str:
    """A stand-in for the serial number of a controller that shares its number
    (or the lack of one) with another of the same model: the socket it is in."""
    return f"{serial}@{hashlib.sha1(_where(path)[1].encode()).hexdigest()[:8]}"


def enumerate_controllers(known=()):
    """Every game controller interface Windows can see, any make:
    [{vid, pid, product, manufacturer, serial, path, usage}] - one entry per
    (vid, pid, serial, usage), so a device with several interfaces lists once.

    Two of the same model without a serial number of their own are told apart
    by the socket they are in (port_serial). ``known`` holds the (vid, pid,
    serial) already in use, so that one of a pair is still recognised when the
    other is unplugged."""
    hid = _hid()
    found = [i for i in hid.enumerate()
             if i.get("usage_page") == 1 and i.get("usage") in GAME_USAGES
             and not is_virtual(i.get("vendor_id"), i.get("product_id"))]
    ids = lambda i: (i.get("vendor_id"), i.get("product_id"), (i.get("serial_number") or "").strip())
    sockets = {}
    for i in found:
        part, socket = _where(i.get("path"))
        sockets.setdefault((*ids(i), i.get("usage"), part), set()).add(socket)
    pairs = {k[:3] for k, where in sockets.items() if len(where) > 1}
    taken = {tuple(k) for k in known}
    seen, out = set(), []
    for info in found:
        vid, pid, serial = ids(info)
        by_port = port_serial(serial, info.get("path"))
        if (vid, pid, by_port) in taken or ((vid, pid, serial) in pairs and (vid, pid, serial) not in taken):
            serial = by_port
        key = (vid, pid, serial, info.get("usage"))
        if key in seen:
            continue
        seen.add(key)
        out.append({
            "vid": int(info.get("vendor_id") or 0),
            "pid": int(info.get("product_id") or 0),
            "product": (info.get("product_string") or "").strip(),
            "manufacturer": (info.get("manufacturer_string") or "").strip(),
            "serial": serial,
            "path": info.get("path"),
            "usage": int(info.get("usage") or 0),
            "xinput": xinput.is_xinput(info.get("path")),
        })
    out.sort(key=lambda d: (d["product"].lower(), d["serial"]))
    return out


class Stick:
    """One physical stick, non-blocking. latest() drains the queue."""

    def __init__(self, serial: str, vid: int = VELOCITYONE[0], pid: int = VELOCITYONE[1]):
        self.serial = serial
        self.vid, self.pid = vid, pid
        self._dev = None
        self._opening = threading.Lock()
        self._last: Optional[bytes] = None
        self.reports = 0
        #: why it is not connected, "" when it is
        self.problem = ""
        #: what the controller says about itself (engine/descriptor.py), b"" = it won't say
        self.descriptor = b""
        self._report_id: Optional[int] = None      # the report its controls are in; None = take them all
        self._pad = False                          # it sends no report ids, so put a 0 in front

    def _ask(self, dev) -> None:
        """Read the descriptor. Two things depend on it: byte 0 is always the
        report id, also for controllers that send none; and reports of another
        kind (battery, vendor data) are not mistaken for the controls."""
        from bindstudio.engine.descriptor import main_report, parse
        try:
            self.descriptor = bytes(dev.get_report_descriptor())
            fields, numbered = parse(self.descriptor)
        except Exception:                          # an old hidapi, or a device that refuses
            return
        if fields:
            self._pad = not numbered
            self._report_id = main_report(fields) if numbered else None

    def _keep(self, data) -> None:
        report = bytes(data)
        if self._pad:
            report = b"\0" + report
        elif self._report_id is not None and report[0] != self._report_id:
            return
        self._last = report
        self.reports += 1

    def open(self):
        with self._opening:
            if self._dev is None:
                try:
                    self._open()
                    self.problem = ""
                except HidError as exc:
                    self.problem = str(exc)
                    raise
        return self

    def _open(self) -> None:
        hid = _hid()
        match = [s for s in enumerate_sticks(self.vid, self.pid)
                 if self.serial in (s["serial"], port_serial(s["serial"], s["path"]))]
        if not match:
            raise HidError(f"no stick with serial {self.serial or '(none)'} is visible "
                           "(unplugged, or HidHide's cloak is on)")
        try:
            dev = _open_path(hid, match[0]["path"])
        except OSError as exc:
            raise HidError(f"Windows would not open the controller: {exc}") from None
        self._ask(dev)
        self._dev = dev

    def close(self):
        dev, self._dev, self._last = self._dev, None, None
        if dev is not None:
            dev.close()

    @property
    def connected(self) -> bool:
        return self._dev is not None

    def latest(self) -> Optional[bytes]:
        """Newest report since the last call, or the previous one if none arrived."""
        dev = self._dev
        if dev is None:
            return self._last
        try:
            for _ in range(64):
                data = dev.read(REPORT_LEN)
                if not data:
                    break
                self._keep(data)
        except (OSError, ValueError):             # pulled out, or the PC slept
            self.problem = "unplugged"
            try:
                self.close()
            except (OSError, ValueError):
                pass
        return self._last


class FakeStick:
    """Test double: feed() reports in, latest() reads them out."""

    def __init__(self, serial: str = "FAKE"):
        self.serial = serial
        self._queue = []
        self._last = None
        self.reports = 0
        self.connected = True

    def open(self): return self
    def close(self): self.connected = False

    def feed(self, report: bytes):
        self._queue.append(bytes(report))

    def latest(self):
        while self._queue:
            self._last = self._queue.pop(0)
            self.reports += 1
        return self._last


class Watcher:
    """Open every visible controller read-only and say which one moved.

    The naming screen asks "wiggle the one in your left hand" before any
    device is a role, so nothing else can identify it. Each device is opened
    non-blocking by path; poll() returns the keys whose latest report differs
    from the one before (buttons and axes both change bytes). Reports are
    never decoded - this only says *which* device, never what it did."""

    def __init__(self):
        self._devs = {}      # key -> hid device
        self._last = {}      # key -> bytes
        self.errors = {}

    def open(self, controllers) -> "Watcher":
        hid = _hid()
        for c in controllers:
            key = c.get("key") or f"{c['vid']:04x}:{c['pid']:04x}:{c.get('serial') or '-'}"
            if key in self._devs or not c.get("path"):
                continue
            try:
                self._devs[key] = _open_path(hid, c["path"])
            except Exception as exc:              # cloaked, busy, or gone
                self.errors[key] = str(exc)
        return self

    def poll(self) -> list:
        """Keys whose report changed since the previous poll."""
        moved = []
        for key, dev in self._devs.items():
            latest = None
            try:
                for _ in range(64):
                    data = dev.read(REPORT_LEN)
                    if not data:
                        break
                    latest = bytes(data)
            except (OSError, ValueError):         # pulled out while being watched
                continue
            if latest is None:
                continue
            prev = self._last.get(key)
            self._last[key] = latest
            if prev is not None and latest != prev:
                moved.append(key)
        return moved

    def close(self) -> None:
        for dev in self._devs.values():
            try:
                dev.close()
            except Exception:
                pass
        self._devs.clear()
        self._last.clear()


class FakeWatcher(Watcher):
    """Test double: feed(key, report) then poll()."""

    def __init__(self):
        super().__init__()
        self._queue = {}

    def open(self, controllers):
        for c in controllers:
            self._devs[c.get("key")] = None
        return self

    def feed(self, key, report: bytes):
        self._queue.setdefault(key, []).append(bytes(report))

    def poll(self):
        moved = []
        for key in self._devs:
            q = self._queue.get(key) or []
            if not q:
                continue
            latest = q[-1]; self._queue[key] = []
            prev = self._last.get(key)
            self._last[key] = latest
            if prev is not None and latest != prev:
                moved.append(key)
        return moved
