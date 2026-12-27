"""The loop: decode every stick, write every mapped input to vJoy.

The routing table is the existing Joystick Gremlin profile. Physical device
GUIDs in the profile are turned into roles (LEFT/RIGHT) through hosas.toml,
and roles into USB serials, so the same file that drives Gremlin drives this.
Gremlin stays optional: toggling the engine off releases vJoy so Gremlin can
take it back.
"""

from __future__ import annotations

import os
import sys
import threading
import time
from dataclasses import dataclass, field
from typing import Dict, List, Optional

# hosas is the config core, one directory up.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from hosas import config as hosas_config  # noqa: E402
from hosas.gremlin import parse_profile  # noqa: E402

from .layout import ReportLayout  # noqa: E402


@dataclass
class Route:
    role: str          # LEFT / RIGHT
    kind: str          # axis / button / hat
    number: int        # physical input number
    vkind: str         # vJoy input type
    vnumber: int       # vJoy input number
    mode: str = "Default"
    axis_mode: str = "absolute"   # Gremlin: absolute | relative
    axis_scaling: float = 1.0
    vdevice: int = 1              # which vJoy device (one per stick is the design)


def routes_from_profile(profile_path: str, cfg, mode: str = "Default") -> List[Route]:
    """Read the Gremlin profile as a routing table."""
    profile = parse_profile(profile_path)
    routes = []
    for m in profile.mappings:
        if m.physical.mode != mode:
            continue
        role = cfg.role_for(m.physical.device_id)
        try:
            scaling = float(m.axis_scaling or 1.0)
        except ValueError:
            scaling = 1.0
        routes.append(Route(role, m.physical.input_type, m.physical.input_id,
                            m.target.input_type, m.target.input_id, m.physical.mode,
                            m.axis_mode or "absolute", scaling,
                            vdevice=int(m.target.device_id or 1)))
    return routes


@dataclass
class StickState:
    connected: bool = False
    axes: Dict[int, float] = field(default_factory=dict)
    buttons: Dict[int, bool] = field(default_factory=dict)
    hats: Dict[int, Optional[int]] = field(default_factory=dict)
    reports: int = 0
    raw: bytes = b""
    raws: Dict[int, int] = field(default_factory=dict)      # last raw axis words
    deltas: Dict[int, float] = field(default_factory=dict)  # last movement per axis


class Router:
    def __init__(self, sticks: Dict[str, object], layout, vjoy,
                 routes: List[Route], hz: int = 250):
        """``vjoy`` is one VJoy-like object or a dict {device id: VJoy}.
        ``layout`` is one ReportLayout shared by every stick, or a dict
        {role: ReportLayout} - two sticks of the same model can still differ
        (the VelocityOne's orientation setting renumbers its buttons), so
        each stick decodes through its own layout."""
        self.sticks = sticks          # role -> Stick (or FakeStick)
        if isinstance(layout, dict):
            self.layouts: Dict[str, ReportLayout] = dict(layout)
            self.layout = next(iter(layout.values())) if layout else ReportLayout("empty")
        else:
            self.layout = layout
            self.layouts = {}
        if isinstance(vjoy, dict):
            self.vjoys: Dict[int, object] = dict(vjoy)
        else:
            self.vjoys = {int(getattr(vjoy, "device_id", 1) or 1): vjoy}
        self.routes = routes
        self.hz = hz
        self.enabled = False
        self.error: Optional[str] = None
        self.state: Dict[str, StickState] = {r: StickState() for r in sticks}
        self.vjoy_outs: Dict[int, dict] = {d: {"axes": {}, "buttons": {}, "povs": {}} for d in self.vjoys}
        #: integrated position of vJoy axes driven by movement (relative / endless)
        self.integrated: Dict[tuple, float] = {}
        self.frames = 0
        self.fps = 0.0
        self._thread: Optional[threading.Thread] = None
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._by_role: Dict[str, List[Route]] = {}
        for r in routes:
            self._by_role.setdefault(r.role, []).append(r)
        #: (role, callback) - the calibrator taps raw reports for one stick
        self.tap = None
        #: called with a role when its stick is plugged in again
        self.on_return = None
        self._finder: Optional[threading.Thread] = None

    # Back-compat for single-device callers/tests.
    @property
    def vjoy(self):
        return self.vjoys[min(self.vjoys)] if self.vjoys else None

    @property
    def vjoy_out(self) -> dict:
        return self.vjoy_outs[min(self.vjoy_outs)] if self.vjoy_outs else {"axes": {}, "buttons": {}, "povs": {}}

    def layout_for(self, role: str) -> ReportLayout:
        return self.layouts.get(role, self.layout)

    def set_layout(self, role: str, layout: ReportLayout) -> None:
        self.layouts[role] = layout
        if not self.layouts or self.layout is None:
            self.layout = layout

    def _device_for(self, route: "Route"):
        """The VJoy for a route, or None (and an error) if it is not set up."""
        dev = self.vjoys.get(route.vdevice)
        if dev is None:
            self.error = (f"route {route.role} {route.kind} {route.number} targets vJoy device "
                          f"{route.vdevice}, which is not configured")
        return dev

    def set_routes(self, routes: List[Route]) -> None:
        with self._lock:
            self.routes = routes
            self._by_role = {}
            for r in routes:
                self._by_role.setdefault(r.role, []).append(r)

    # ------------------------------------------------------------ control

    def toggle(self, on: bool) -> None:
        """On: acquire vJoy and start writing. Off: release so Gremlin can run."""
        with self._lock:
            if on and not self.enabled:
                # Only the devices the routes actually use; all or nothing.
                needed = sorted({r.vdevice for r in self.routes} & set(self.vjoys)) or sorted(self.vjoys)
                missing = sorted({r.vdevice for r in self.routes} - set(self.vjoys))
                if missing:
                    self.error = (f"routes use vJoy device(s) {missing} that are not configured - "
                                  f"run the vJoy setup, or split/merge the profile")
                    self.enabled = False
                    return
                got = []
                try:
                    for d in needed:
                        self.vjoys[d].acquire()
                        got.append(d)
                    self.error = None
                    self.enabled = True
                except Exception as exc:  # VJoyError or a fake raising
                    self.error = str(exc)
                    self.enabled = False
                    for d in got:
                        try:
                            self.vjoys[d].release()
                        except Exception:
                            pass
            elif not on and self.enabled:
                self.enabled = False
                for d, v in self.vjoys.items():
                    try:
                        v.release()
                    except Exception as exc:
                        self.error = str(exc)

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="bindstudio-router", daemon=True)
        self._thread.start()
        if self._finder is None or not self._finder.is_alive():
            self._finder = threading.Thread(target=self._find, name="bindstudio-finder", daemon=True)
            self._finder.start()

    def _find(self) -> None:
        """Pick up a stick again when it is plugged back in. On a thread of its
        own: looking takes tens of milliseconds, too long between two frames."""
        while not self._stop.wait(2.0):
            for role, stick in list(self.sticks.items()):
                if getattr(stick, "connected", True) or self._stop.is_set():
                    continue
                try:
                    stick.open()
                    if self._stop.is_set() or self.sticks.get(role) is not stick:
                        stick.close()
                    elif self.on_return:
                        self.on_return(role)
                except Exception:                 # still gone; Stick.problem says why
                    pass

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=1.0)
        self.toggle(False)

    def _run(self) -> None:
        period = 1.0 / self.hz
        window_start, window_frames = time.time(), 0
        while not self._stop.is_set():
            t0 = time.time()
            try:
                self.step()
            except Exception as exc:              # one bad frame must not end the engine
                self.error = f"{type(exc).__name__}: {exc}"
                self._stop.wait(0.05)
            window_frames += 1
            if t0 - window_start >= 1.0:
                self.fps = window_frames / (t0 - window_start)
                window_start, window_frames = t0, 0
            dt = time.time() - t0
            if dt < period:
                time.sleep(period - dt)

    # ------------------------------------------------------------ one frame

    def step(self) -> None:
        """Read every stick once and, if enabled, write vJoy. Safe to call
        from tests without the thread."""
        self.frames += 1
        for role, stick in list(self.sticks.items()):
            st = self.state.setdefault(role, StickState())
            report = stick.latest()
            was, st.connected = st.connected, bool(getattr(stick, "connected", True))
            if not st.connected:
                if was:
                    self._let_go(role)
                continue
            if not report:
                continue
            tap = self.tap
            if tap and tap[0] == role:
                tap[1](report)
            layout = self.layout_for(role)
            decoded = layout.decode(report)
            st.axes, st.buttons, st.hats = decoded.axes, decoded.buttons, decoded.hats
            st.raw = report
            # movement since the previous report, wrap-aware, for endless wheels
            st.deltas = {}
            for k, raw_now in decoded.raws.items():
                spec = layout.axes.get(k)
                before = st.raws.get(k)
                if spec is not None and before is not None:
                    st.deltas[k] = spec.delta(raw_now, before)
            st.raws = dict(decoded.raws)
            st.reports = getattr(stick, "reports", st.reports)
            if not self.enabled:
                continue
            for route in self._by_role.get(role, []):
                self._write(route, decoded)

    def _let_go(self, role: str) -> None:
        """The stick is gone: whatever it held down must not stay down. Axes go
        to the middle, except the ones a wheel moves step by step."""
        st = self.state[role]
        st.axes, st.raws, st.deltas = {k: 0.0 for k in st.axes}, {}, {}
        st.buttons, st.hats = {k: False for k in st.buttons}, {k: None for k in st.hats}
        if self.enabled:
            for route in self._by_role.get(role, []):
                spec = self.layout_for(role).axes.get(route.number)
                if route.kind == "axis" and (route.axis_mode == "relative" or (spec is not None and spec.endless)):
                    continue
                self._write(route, st)

    def _write(self, route: Route, decoded) -> None:
        vjoy = self._device_for(route)
        if vjoy is None:
            return
        out = self.vjoy_outs[route.vdevice]
        if route.kind == "axis":
            spec = self.layout_for(route.role).axes.get(route.number)
            relative = route.axis_mode == "relative" or (spec is not None and spec.endless)
            if relative:
                # Movement drives the axis: one full turn of the wheel = the whole
                # travel at scaling 1.0. Clamped, so it behaves like a throttle you
                # scroll, never wrapping the game's axis around.
                delta = self.state[route.role].deltas.get(route.number)
                if delta is None:
                    return
                key = (route.vdevice, route.vnumber)
                v = self.integrated.get(key, 0.0) + delta * 2.0 * route.axis_scaling
                v = max(-1.0, min(1.0, v))
                self.integrated[key] = v
                vjoy.set_axis(route.vnumber, v)
                out["axes"][route.vnumber] = v
                return
            v = decoded.axes.get(route.number)
            if v is not None:
                vjoy.set_axis(route.vnumber, v)
                out["axes"][route.vnumber] = v
        elif route.kind == "button":
            v = decoded.buttons.get(route.number)
            if v is not None:
                vjoy.set_button(route.vnumber, v)
                out["buttons"][route.vnumber] = v
        elif route.kind == "hat":
            if route.number in decoded.hats:
                d = decoded.hats[route.number]
                vjoy.set_pov(route.vnumber, d)
                out["povs"][route.vnumber] = d

    # ------------------------------------------------------------ for the UI

    def snapshot(self) -> dict:
        return {
            "enabled": self.enabled,
            "error": self.error,
            "fps": round(self.fps, 1),
            "frames": self.frames,
            "routes": len(self.routes),
            "layout_complete": bool(self.layout.axes or self.layout.buttons),
            "endless": [k for k, a in self.layout.axes.items() if a.endless],
            "sticks": {
                role: {
                    "connected": st.connected,
                    "endless": [k for k, a in self.layout_for(role).axes.items() if a.endless],
                    "inverted": [k for k, a in self.layout_for(role).axes.items() if a.invert],
                    "layout": {"axes": len(self.layout_for(role).axes),
                               "buttons": len(self.layout_for(role).buttons),
                               "hats": len(self.layout_for(role).hats)},
                    "reports": st.reports,
                    "axes": {str(k): round(v, 4) for k, v in st.axes.items()},
                    "buttons": {str(k): v for k, v in st.buttons.items()},
                    "hats": {str(k): v for k, v in st.hats.items()},
                    "deltas": {str(k): round(v, 5) for k, v in st.deltas.items()},
                    "raw": st.raw.hex(),
                }
                for role, st in self.state.items()
            },
            "vjoy": self._out_snapshot(self.vjoy_out),
            "vjoys": {str(d): self._out_snapshot(o) for d, o in self.vjoy_outs.items()},
        }

    @staticmethod
    def _out_snapshot(out: dict) -> dict:
        return {
            "axes": {str(k): round(v, 4) for k, v in out["axes"].items()},
            "buttons": {str(k): v for k, v in out["buttons"].items()},
            "povs": {str(k): v for k, v in out["povs"].items()},
        }


def load_config(explicit: Optional[str] = None):
    """hosas.toml in the workspace root, unless told otherwise."""
    if explicit:
        return hosas_config.load(explicit)
    try:
        from bindstudio.app import ROOT as root      # frozen-aware
    except Exception:
        root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    return hosas_config.load(os.path.join(root, "hosas.toml"))
