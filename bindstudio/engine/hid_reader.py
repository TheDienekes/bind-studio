"""Open a physical stick by USB serial and hand back its latest raw report.

Identity by serial is the result of spikes/identify_sticks.py: the two
VelocityOnes carry unique serials, stable across reboots and ports, which is
the only thing that reliably tells two identical sticks apart.
"""

from __future__ import annotations

from typing import Optional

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


def enumerate_controllers():
    """Every game controller interface Windows can see, any make:
    [{vid, pid, product, manufacturer, serial, path, usage}] - one entry per
    (vid, pid, serial, usage), so a device with several interfaces lists once."""
    hid = _hid()
    seen, out = set(), []
    for info in hid.enumerate():
        if info.get("usage_page") != 1 or info.get("usage") not in GAME_USAGES:
            continue
        if is_virtual(info.get("vendor_id"), info.get("product_id")):
            continue
        key = (info.get("vendor_id"), info.get("product_id"),
               (info.get("serial_number") or "").strip(), info.get("usage"))
        if key in seen:
            continue
        seen.add(key)
        out.append({
            "vid": int(info.get("vendor_id") or 0),
            "pid": int(info.get("product_id") or 0),
            "product": (info.get("product_string") or "").strip(),
            "manufacturer": (info.get("manufacturer_string") or "").strip(),
            "serial": (info.get("serial_number") or "").strip(),
            "path": info.get("path"),
            "usage": int(info.get("usage") or 0),
        })
    out.sort(key=lambda d: (d["product"].lower(), d["serial"]))
    return out


class Stick:
    """One physical stick, non-blocking. latest() drains the queue."""

    def __init__(self, serial: str, vid: int = VELOCITYONE[0], pid: int = VELOCITYONE[1]):
        self.serial = serial
        self.vid, self.pid = vid, pid
        self._dev = None
        self._last: Optional[bytes] = None
        self.reports = 0
        #: what the controller says about itself (engine/descriptor.py), b"" = it won't say
        self.descriptor = b""
        self._report_id: Optional[int] = None      # the report its controls are in; None = take them all
        self._pad = False                          # it sends no report ids, so put a 0 in front

    def _ask(self) -> None:
        """Read the descriptor. Two things depend on it: byte 0 is always the
        report id, also for controllers that send none; and reports of another
        kind (battery, vendor data) are not mistaken for the controls."""
        from bindstudio.engine.descriptor import main_report, parse
        try:
            self.descriptor = bytes(self._dev.get_report_descriptor())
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
        hid = _hid()
        match = [s for s in enumerate_sticks(self.vid, self.pid) if s["serial"] == self.serial]
        if not match:
            raise HidError(f"no stick with serial {self.serial or '(none)'} is visible "
                           "(unplugged, or HidHide's cloak is on)")
        dev = hid.device()
        try:
            dev.open_path(match[0]["path"])
        except OSError as exc:
            raise HidError(f"Windows would not open the controller: {exc}") from None
        dev.set_nonblocking(True)
        self._dev = dev
        self._ask()
        return self

    def close(self):
        if self._dev is not None:
            try:
                self._dev.close()
            finally:
                self._dev = None

    @property
    def connected(self) -> bool:
        return self._dev is not None

    def latest(self) -> Optional[bytes]:
        """Newest report since the last call, or the previous one if none arrived."""
        if self._dev is None:
            return self._last
        for _ in range(64):
            data = self._dev.read(REPORT_LEN)
            if not data:
                break
            self._keep(data)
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
                dev = hid.device()
                dev.open_path(c["path"])
                dev.set_nonblocking(True)
                self._devs[key] = dev
            except Exception as exc:              # cloaked, busy, or gone
                self.errors[key] = str(exc)
        return self

    def poll(self) -> list:
        """Keys whose report changed since the previous poll."""
        moved = []
        for key, dev in self._devs.items():
            latest = None
            for _ in range(64):
                data = dev.read(REPORT_LEN)
                if not data:
                    break
                latest = bytes(data)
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
