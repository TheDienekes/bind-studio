"""Engine tests with fake hardware.

A synthetic VelocityOne-shaped report (51 bytes, report ID 0x01, 16-bit LE
axes, a 24-bit button field, a hat nibble) exercises the layout learner,
decoder and router without a stick or vJoy in the room.
"""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from bindstudio.engine import layout as L  # noqa: E402
from bindstudio.engine.hid_reader import FakeStick  # noqa: E402
from bindstudio.engine.router import Route, Router, load_config, routes_from_profile  # noqa: E402
from bindstudio.engine.vjoy_out import FakeVJoy  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
PROFILE = os.path.join(ROOT, "examples", "archive", "HOSAS-EliteDangerous.v1.xml")  # frozen fixture
CONFIG = os.path.join(ROOT, "examples", "archive", "hosas.v1.toml")  # frozen fixture: single vJoy device, 2 POVs

# Synthetic report: [id][8 axes x 2 bytes][3 button bytes][hat nibble byte][pad]
AXIS_OFF = {i: 1 + (i - 1) * 2 for i in range(1, 9)}   # 1,3,5,...,15
BTN_OFF = 17                                            # bytes 17,18,19
HAT_OFF = 20
LEN = 51


def make_report(axes=None, buttons=(), hat=None):
    axes = axes or {}
    r = bytearray(LEN)
    r[0] = 0x01
    for i in range(1, 9):
        v = axes.get(i, 0x7FFF)
        r[AXIS_OFF[i]:AXIS_OFF[i] + 2] = int(v).to_bytes(2, "little")
    for b in buttons:
        byte, bit = BTN_OFF + (b - 1) // 8, (b - 1) % 8
        r[byte] |= 1 << bit
    r[HAT_OFF] = 0x0F if hat is None else hat   # 0..7 = direction, 0xF = centre
    return bytes(r)


def make_layout():
    lay = L.ReportLayout("synthetic", LEN)
    for i in range(1, 9):
        lay.axes[i] = L.AxisSpec(offset=AXIS_OFF[i], size=2, lo=0, hi=0xFFFF)
    for b in range(1, 25):
        lay.buttons[b] = L.ButtonSpec(byte=BTN_OFF + (b - 1) // 8, bit=(b - 1) % 8)
    lay.hats[1] = L.HatSpec(byte=HAT_OFF, shift=0, mask=0x0F, neutral=0x0F,
                            values={d: d for d in range(8)})
    return lay


class TestDecode(unittest.TestCase):
    def test_axes_buttons_hat(self):
        lay = make_layout()
        d = lay.decode(make_report({1: 0, 2: 0xFFFF, 3: 0x7FFF}, buttons=(1, 18), hat=2))
        self.assertAlmostEqual(d.axes[1], -1.0)
        self.assertAlmostEqual(d.axes[2], 1.0)
        self.assertAlmostEqual(d.axes[3], 0.0, places=3)
        self.assertTrue(d.buttons[1]); self.assertTrue(d.buttons[18]); self.assertFalse(d.buttons[2])
        self.assertEqual(d.hats[1], 2)
        self.assertIsNone(lay.decode(make_report()).hats[1])

    def test_round_trips_through_json(self):
        lay = make_layout()
        with tempfile.TemporaryDirectory() as tmp:
            path = lay.save(os.path.join(tmp, "l.json"))
            again = L.ReportLayout.load(path)
        self.assertEqual(again.to_dict(), lay.to_dict())
        self.assertEqual(again.decode(make_report(hat=6)).hats[1], 6)

    def test_short_report_does_not_crash(self):
        lay = make_layout()
        d = lay.decode(b"\x01\x00\x00")
        self.assertIn(1, d.axes)
        self.assertNotIn(8, d.axes)


class TestLearnAxis(unittest.TestCase):
    def sweep(self, axis, steps=61):   # odd, so the triangle peaks exactly on 0xFFFF
        out = []
        for k in range(steps):            # 0 -> max -> 0
            t = k / (steps - 1)
            v = int((1 - abs(2 * t - 1)) * 0xFFFF)
            out.append(make_report({axis: v}))
        return out

    def test_finds_the_right_word_not_a_straddling_one(self):
        for axis in (1, 4, 8):
            spec = L.learn_axis(self.sweep(axis))
            self.assertIsNotNone(spec, axis)
            self.assertEqual(spec.offset, AXIS_OFF[axis], axis)
            self.assertEqual(spec.size, 2)
            self.assertEqual((spec.lo, spec.hi), (0, 0xFFFF))

    def test_endless_wheel_is_detected_and_normal_axes_are_not(self):
        # A wheel scrolled steadily: +900 counts per report, wrapping twice.
        reps = [make_report({7: (k * 900) % 0x10000}) for k in range(150)]
        spec = L.learn_axis(reps)
        self.assertEqual(spec.offset, AXIS_OFF[7])
        self.assertTrue(spec.endless)
        # Its straddling neighbour word must not have won instead.
        self.assertNotEqual(spec.offset, AXIS_OFF[7] - 1)
        # And an ordinary sweep still learns an ordinary axis.
        self.assertFalse(L.learn_axis(self.sweep(3)).endless)

    def test_endless_delta_takes_the_short_way_round(self):
        spec = L.AxisSpec(offset=1, endless=True)
        self.assertAlmostEqual(spec.delta(100, 65500), 136 / 65536)      # wrapped forward
        self.assertAlmostEqual(spec.delta(65500, 100), -136 / 65536)     # wrapped back
        self.assertAlmostEqual(spec.delta(5000, 4000), 1000 / 65536)

    def test_ignores_claimed_bytes(self):
        spec = L.learn_axis(self.sweep(2), exclude_bytes=frozenset({AXIS_OFF[2], AXIS_OFF[2] + 1}))
        self.assertIsNone(spec)

    # ---- polarity: the direction pushed FIRST becomes + ----

    def sweep_from_centre(self, axis, first_up, steps=80):
        """centre -> one end -> other end -> centre. first_up: raw rises first."""
        c, top = 0x7FFF, 0xFFFF
        path = ([c + int((top - c) * k / 20) for k in range(21)]         # centre -> hi
                + [top - int(top * k / 40) for k in range(41)]            # hi -> lo
                + [int(c * k / 20) for k in range(21)])                   # lo -> centre
        if not first_up:
            path = [top - v for v in path]
        return [make_report({axis: v}) for v in path]

    def test_raw_rising_first_is_not_inverted(self):
        spec = L.learn_axis(self.sweep_from_centre(2, first_up=True))
        self.assertEqual(spec.offset, AXIS_OFF[2])
        self.assertFalse(spec.invert)
        self.assertGreater(spec.value(make_report({2: 0xFFFF})), 0.99)

    def test_raw_falling_first_is_inverted_so_first_direction_reads_plus(self):
        # HID Y: pushing FORWARD makes the raw value fall. The wizard asked for
        # forward first, so the low end must read +1.
        spec = L.learn_axis(self.sweep_from_centre(2, first_up=False))
        self.assertEqual(spec.offset, AXIS_OFF[2])
        self.assertTrue(spec.invert)
        self.assertGreater(spec.value(make_report({2: 0})), 0.99)
        self.assertLess(spec.value(make_report({2: 0xFFFF})), -0.99)
        self.assertAlmostEqual(spec.value(make_report({2: 0x7FFF})), 0.0, places=3)

    def test_endless_scrolled_backwards_first_is_inverted(self):
        reps = [make_report({7: (-k * 900) % 0x10000}) for k in range(150)]
        spec = L.learn_axis(reps)
        self.assertTrue(spec.endless)
        self.assertTrue(spec.invert)
        self.assertGreater(spec.delta(100, 1000), 0)     # raw fell -> reads as forward
        fwd = L.learn_axis([make_report({7: (k * 900) % 0x10000}) for k in range(150)])
        self.assertFalse(fwd.invert)

    def test_invert_survives_save_and_load(self):
        lay = make_layout()
        lay.axes[2].invert = True
        lay2 = L.ReportLayout.from_dict(lay.to_dict())
        self.assertTrue(lay2.axes[2].invert)
        self.assertFalse(lay2.axes[1].invert)

    def test_no_movement_means_none(self):
        self.assertIsNone(L.learn_axis([make_report()] * 30))


class TestLearnButtonAndHat(unittest.TestCase):
    def test_button(self):
        rest = [make_report()] * 10
        for b in (1, 8, 9, 18, 24):
            spec = L.learn_button(rest, [make_report(buttons=(b,))] * 10)
            self.assertEqual((spec.byte, spec.bit), (BTN_OFF + (b - 1) // 8, (b - 1) % 8), b)

    def test_button_ignores_axis_jitter(self):
        rest = [make_report({1: 0x7FFF + i}) for i in range(10)]     # low bits jitter
        pressed = [make_report({1: 0x7FFF + i}, buttons=(3,)) for i in range(10)]
        claimed = frozenset(range(AXIS_OFF[1], AXIS_OFF[1] + 2))
        spec = L.learn_button(rest, pressed, exclude_bytes=claimed)
        self.assertEqual((spec.byte, spec.bit), (BTN_OFF, 2))

    def test_hat_tolerates_a_brushed_diagonal(self):
        rest = [make_report()] * 10
        per = {"Up":    [make_report(hat=1)] + [make_report(hat=0)] * 8,   # brushed UpRight first
               "Right": [make_report(hat=2)] * 9,
               "Down":  [make_report(hat=4)] * 7 + [make_report(hat=3)] * 2,
               "Left":  [make_report(hat=6)] * 9}
        spec = L.learn_hat(rest, per)
        self.assertIsNotNone(spec)
        self.assertEqual(spec.byte, HAT_OFF)
        self.assertEqual(spec.direction(make_report(hat=0)), 0)
        self.assertEqual(spec.direction(make_report(hat=5)), 5)

    def test_hat_as_one_bit_per_direction(self):
        def rep(bits):
            r = bytearray(make_report()); r[HAT_OFF] = bits; return bytes(r)
        rest = [rep(0)] * 10
        per = {"Up": [rep(0x01)] * 5, "Right": [rep(0x02)] * 5, "Down": [rep(0x04)] * 5, "Left": [rep(0x08)] * 5}
        spec = L.learn_hat(rest, per)
        self.assertIsNotNone(spec)
        self.assertEqual(spec.direction(rep(0x01)), 0)
        self.assertEqual(spec.direction(rep(0x03)), 1)   # Up+Right = UpRight
        self.assertEqual(spec.direction(rep(0x08)), 6)
        self.assertIsNone(spec.direction(rep(0)))

    def test_hat_failure_reports_which_bytes_moved(self):
        rest = [make_report()] * 5
        per = {"Up": [make_report(hat=0)] * 5, "Right": [make_report(hat=0)] * 5,   # user held Up twice
               "Down": [make_report(hat=4)] * 5, "Left": [make_report(hat=6)] * 5}
        diag = []
        self.assertIsNone(L.learn_hat(rest, per, diagnostics=diag))
        self.assertTrue(any(f"byte {HAT_OFF}" in d for d in diag))

    def test_hat_eight_way(self):
        rest = [make_report()] * 10
        per = {"Up": [make_report(hat=0)] * 5, "Right": [make_report(hat=2)] * 5,
               "Down": [make_report(hat=4)] * 5, "Left": [make_report(hat=6)] * 5}
        spec = L.learn_hat(rest, per)
        self.assertEqual(spec.byte, HAT_OFF)
        self.assertEqual(spec.neutral, 0x0F)
        self.assertEqual(spec.values[0], 0)
        self.assertEqual(spec.values[3], 3)   # diagonal inferred
        self.assertEqual(spec.direction(make_report(hat=7)), 7)
        self.assertIsNone(spec.direction(make_report()))


class TestButtonField(unittest.TestCase):
    def test_two_presses_place_all(self):
        rest = [make_report()] * 5
        field = L.learn_button_field(rest, [make_report(buttons=(1,))] * 5,
                                     [make_report(buttons=(8,))] * 5, 1, 8, 24)
        self.assertEqual(len(field), 24)
        for b in (1, 8, 9, 17, 24):
            self.assertEqual((field[b].byte, field[b].bit), (BTN_OFF + (b - 1) // 8, (b - 1) % 8), b)

    def test_non_contiguous_returns_none(self):
        rest = [make_report()] * 5
        self.assertIsNone(L.learn_button_field(rest, [make_report(buttons=(1,))] * 5,
                                               [make_report(buttons=(9,))] * 5, 1, 8, 24))

    def test_other_known_pair_works(self):
        rest = [make_report()] * 5
        field = L.learn_button_field(rest, [make_report(buttons=(5,))] * 5,
                                     [make_report(buttons=(18,))] * 5, 5, 18, 24)
        self.assertEqual((field[1].byte, field[1].bit), (BTN_OFF, 0))


class TestTapOrder(unittest.TestCase):
    def test_tap_order_defines_numbering(self):
        rest = [make_report()] * 5
        taps = []
        for b in (5, 6, 7, 8, 1, 2, 3, 4):           # left cluster first, as the legend says
            taps += [make_report(buttons=(b,))] * 3 + [make_report()] * 3
        field = L.learn_buttons_by_tap_order(rest, taps, 24)
        self.assertEqual((field[1].byte, field[1].bit), (BTN_OFF, 4))   # report bit 5 -> button 1
        self.assertEqual((field[5].byte, field[5].bit), (BTN_OFF, 0))   # report bit 1 -> button 5
        # untapped bits take the leftover numbers in report order
        self.assertEqual((field[9].byte, field[9].bit), (BTN_OFF + 1, 0))
        self.assertEqual(len(field), 24)
        self.assertEqual(len({(b.byte, b.bit) for b in field.values()}), 24)

    def test_repeat_taps_and_chords_do_not_break_the_order(self):
        rest = [make_report()] * 5
        taps = [make_report(buttons=(3,))] * 3 + [make_report(buttons=(3,))] * 3   # repeat
        taps += [make_report(buttons=(1, 2))] * 3                                   # chord: bit order
        field = L.learn_buttons_by_tap_order(rest, taps, 24)
        self.assertEqual((field[1].byte, field[1].bit), (BTN_OFF, 2))
        self.assertEqual((field[2].byte, field[2].bit), (BTN_OFF, 0))
        self.assertEqual((field[3].byte, field[3].bit), (BTN_OFF, 1))

    def test_noise_outside_one_field_refuses(self):
        rest = [make_report()] * 5
        taps = [make_report(buttons=(1,))] * 3 + [make_report({2: 0})] * 3        # an axis moved
        self.assertIsNone(L.learn_buttons_by_tap_order(rest, taps, 24))


class TestCalibratorFlow(unittest.TestCase):
    def test_full_wizard_learns_everything(self):
        lay = L.ReportLayout("synthetic")
        cal = L.Calibrator(lay, L.calibration_steps(axes=8, buttons=24, hats=1))

        # rest
        for _ in range(20): cal.feed(make_report())
        self.assertIn("rest captured", cal.advance())
        # axes
        for axis in range(1, 9):
            for k in range(61):
                t = k / 60; v = int((1 - abs(2 * t - 1)) * 0xFFFF)
                cal.feed(make_report({axis: v}))
            self.assertIn(f"axis {axis} at byte {AXIS_OFF[axis]}", cal.advance())
        # hat
        for d, v in (("Up", 0), ("Right", 2), ("Down", 4), ("Left", 6)):
            for _ in range(5): cal.feed(make_report(hat=v))
            cal.advance()
        self.assertIn(1, lay.hats)
        # buttons: the order tapped IS the numbering; it finishes by itself
        order = (5, 17, 1, 24, 9, 2, 3, 4, 6, 7, 8, 10, 11, 12, 13, 14, 15, 16, 18, 19, 20, 21, 22, 23)
        for b in order:
            for _ in range(15): cal.feed(make_report(buttons=(b,)))
            for _ in range(15): cal.feed(make_report())
        self.assertTrue(cal.done, cal.log[-1:])
        self.assertTrue(any("24 buttons numbered from 24 taps" in line for line in cal.log))
        self.assertTrue(lay.complete(8, 24, 1))
        self.assertEqual(lay.report_len, LEN)
        # report bit 5 was tapped first -> it is button 1 now; bit 17 -> button 2
        self.assertEqual((lay.buttons[1].byte, lay.buttons[1].bit), (BTN_OFF + 4 // 8, 4 % 8))
        self.assertEqual((lay.buttons[2].byte, lay.buttons[2].bit), (BTN_OFF + 16 // 8, 16 % 8))
        self.assertEqual((lay.buttons[3].byte, lay.buttons[3].bit), (BTN_OFF, 0))

    def test_taps_spanning_more_than_one_field_fall_back(self):
        lay = L.ReportLayout("synthetic")
        cal = L.Calibrator(lay, L.calibration_steps(axes=0, buttons=24, hats=0))
        for _ in range(5): cal.feed(make_report())
        cal.advance()
        for b in (1, 24):
            for _ in range(10): cal.feed(make_report(buttons=(b,)))
        # a stray bit far away (byte 40) - not a button
        r = bytearray(make_report()); r[40] = 0x01
        for _ in range(10): cal.feed(bytes(r))
        msg = cal.advance()
        self.assertIn("one by one", msg)
        self.assertEqual(cal.current["kind"], "button")

    def test_no_change_stays_on_step(self):
        lay = L.ReportLayout("synthetic")
        cal = L.Calibrator(lay, L.calibration_steps(axes=1, buttons=0, hats=0))
        for _ in range(5): cal.feed(make_report())
        cal.advance()
        for _ in range(5): cal.feed(make_report())      # user did not move the axis
        self.assertIn("no change", cal.advance())
        self.assertEqual(cal.index, 1)                  # still on the axis step
        cal.advance(skip=True)
        self.assertTrue(cal.done)


class TestRelearn(unittest.TestCase):
    def test_relearn_one_axis_keeps_everything_else(self):
        lay = make_layout()
        del lay.axes[5]                                   # the one that went missing
        cal = L.Calibrator(lay, L.relearn_steps("axis", 5))
        self.assertEqual([st["kind"] for st in cal.steps], ["rest", "axis"])
        for _ in range(10): cal.feed(make_report())
        cal.advance()
        for k in range(61):
            t = k / 60; cal.feed(make_report({5: int((1 - abs(2 * t - 1)) * 0xFFFF)}))
        self.assertIn(f"axis 5 at byte {AXIS_OFF[5]}", cal.advance())
        self.assertTrue(cal.done)
        self.assertEqual(len(lay.axes), 8)
        self.assertEqual(len(lay.buttons), 24)            # untouched

    def test_relearn_hat_steps(self):
        steps = L.relearn_steps("hat", 1)
        self.assertEqual([st.get("direction") for st in steps][1:], ["Up", "Right", "Down", "Left"])


class TestRouter(unittest.TestCase):
    def setUp(self):
        self.left, self.right = FakeStick("L"), FakeStick("R")
        self.vjoy = FakeVJoy()
        self.routes = [
            Route("LEFT", "axis", 1, "axis", 1),
            Route("RIGHT", "axis", 1, "axis", 4),
            Route("RIGHT", "button", 18, "button", 12),
            Route("LEFT", "button", 1, "button", 13),
            Route("RIGHT", "hat", 1, "hat", 1),
            Route("LEFT", "hat", 1, "hat", 2),
        ]
        self.router = Router({"LEFT": self.left, "RIGHT": self.right}, make_layout(),
                             self.vjoy, self.routes)

    def test_disabled_reads_but_does_not_write(self):
        self.left.feed(make_report({1: 0}))
        self.router.step()
        self.assertAlmostEqual(self.router.state["LEFT"].axes[1], -1.0)
        self.assertEqual(self.vjoy.axes, {})

    def test_enabled_routes_every_kind(self):
        self.router.toggle(True)
        self.assertTrue(self.vjoy.owned)
        self.left.feed(make_report({1: 0xFFFF}, buttons=(1,), hat=6))
        self.right.feed(make_report({1: 0}, buttons=(18,), hat=0))
        self.router.step()
        self.assertAlmostEqual(self.vjoy.axes[1], 1.0)     # LEFT axis 1 -> X
        self.assertAlmostEqual(self.vjoy.axes[4], -1.0)    # RIGHT axis 1 -> Rx
        self.assertTrue(self.vjoy.buttons[12])             # RIGHT 18 -> 12
        self.assertTrue(self.vjoy.buttons[13])             # LEFT 1 -> 13
        self.assertEqual(self.vjoy.povs[1], 0)             # RIGHT hat -> POV1 up
        self.assertEqual(self.vjoy.povs[2], 6)             # LEFT hat -> POV2 left

    def test_endless_axis_drives_vjoy_by_movement(self):
        lay = make_layout()
        lay.axes[7] = L.AxisSpec(offset=AXIS_OFF[7], endless=True)
        router = Router({"LEFT": self.left}, lay, self.vjoy,
                        [Route("LEFT", "axis", 7, "axis", 7)])
        router.toggle(True)
        self.left.feed(make_report({7: 1000})); router.step()          # first report: no delta yet
        self.assertNotIn(7, self.vjoy.axes)
        self.left.feed(make_report({7: 1000 + 16384})); router.step()  # a quarter turn forward
        self.assertAlmostEqual(self.vjoy.axes[7], 0.5, places=3)
        self.left.feed(make_report({7: 1000 + 16384 + 16384})); router.step()
        self.assertAlmostEqual(self.vjoy.axes[7], 1.0, places=3)
        self.left.feed(make_report({7: 1000 + 16384 * 3})); router.step()   # keeps scrolling: clamped
        self.assertAlmostEqual(self.vjoy.axes[7], 1.0, places=3)
        self.left.feed(make_report({7: 1000 + 16384 * 2})); router.step()   # back a quarter turn
        self.assertAlmostEqual(self.vjoy.axes[7], 0.5, places=3)

    def test_relative_mode_from_profile_integrates_too(self):
        router = Router({"LEFT": self.left}, make_layout(), self.vjoy,
                        [Route("LEFT", "axis", 2, "axis", 2, axis_mode="relative", axis_scaling=0.5)])
        router.toggle(True)
        self.left.feed(make_report({2: 0})); router.step()
        self.left.feed(make_report({2: 32768})); router.step()   # half the range at scaling 0.5
        self.assertAlmostEqual(self.vjoy.axes[2], 0.5, places=3)

    def test_toggle_off_releases_vjoy_for_gremlin(self):
        self.router.toggle(True); self.router.toggle(False)
        self.assertFalse(self.vjoy.owned)
        self.right.feed(make_report(buttons=(18,)))
        self.router.step()
        self.assertEqual(self.vjoy.buttons, {})

    def test_toggle_on_when_vjoy_busy_reports_error(self):
        class Busy(FakeVJoy):
            def acquire(self): raise RuntimeError("vJoy device 1 is busy — close Joystick Gremlin")
        router = Router({"LEFT": self.left}, make_layout(), Busy(), self.routes)
        router.toggle(True)
        self.assertFalse(router.enabled)
        self.assertIn("busy", router.error)

    def test_snapshot_shape(self):
        self.left.feed(make_report({2: 0}))
        self.router.step()
        snap = self.router.snapshot()
        self.assertEqual(snap["routes"], 6)
        self.assertEqual(snap["sticks"]["LEFT"]["axes"]["2"], -1.0)
        self.assertEqual(snap["sticks"]["LEFT"]["inverted"], [])      # the 3D model asks which way round an axis counts
        self.router.layout_for("LEFT").axes[2].invert = True
        self.assertEqual(self.router.snapshot()["sticks"]["LEFT"]["inverted"], [2])
        self.assertIn("vjoy", snap)

    def test_thread_runs_and_stops(self):
        self.router.hz = 500
        self.router.start()
        import time; time.sleep(0.15)
        self.router.stop()
        self.assertGreater(self.router.frames, 20)


class TestRouterTwoDevices(unittest.TestCase):
    """One vJoy device per stick: writes land on the right device, both are
    acquired together, a missing device stops the engine with a clear error."""

    def setUp(self):
        self.left, self.right = FakeStick("L"), FakeStick("R")
        self.v1, self.v2 = FakeVJoy(1), FakeVJoy(2)
        self.routes = [
            Route("RIGHT", "axis", 1, "axis", 1, vdevice=1),
            Route("LEFT", "axis", 1, "axis", 1, vdevice=2),
            Route("RIGHT", "button", 5, "button", 5, vdevice=1),
            Route("LEFT", "button", 5, "button", 5, vdevice=2),
            Route("LEFT", "axis", 7, "axis", 7, axis_mode="relative", vdevice=2),
        ]
        self.router = Router({"LEFT": self.left, "RIGHT": self.right}, make_layout(),
                             {1: self.v1, 2: self.v2}, self.routes)

    def test_each_stick_writes_its_own_device(self):
        self.router.toggle(True)
        self.assertTrue(self.router.enabled)
        self.assertTrue(self.v1.owned and self.v2.owned)
        self.right.feed(make_report({1: 0xFFFF}, buttons=(5,)))
        self.left.feed(make_report({1: 0}, buttons=()))
        self.router.step()
        self.assertAlmostEqual(self.v1.axes[1], 1.0, places=2)
        self.assertAlmostEqual(self.v2.axes[1], -1.0, places=2)
        self.assertTrue(self.v1.buttons[5]); self.assertFalse(self.v2.buttons.get(5, False))
        snap = self.router.snapshot()
        self.assertIn("1", snap["vjoys"]); self.assertIn("2", snap["vjoys"])
        self.assertEqual(snap["vjoys"]["1"]["buttons"]["5"], True)
        self.assertEqual(snap["vjoys"]["2"]["buttons"]["5"], False)
        # relative axes integrate per (device, axis), not per axis number
        self.left.feed(make_report({1: 0, 7: 0x8FFF})); self.router.step()   # up from the 0x7FFF rest
        self.left.feed(make_report({1: 0, 7: 0x9FFF})); self.router.step()
        self.assertGreater(self.v2.axes[7], 0.0)
        self.assertNotIn(7, self.v1.axes)

    def test_missing_device_refuses_to_start(self):
        router = Router({"LEFT": self.left, "RIGHT": self.right}, make_layout(), {1: self.v1}, self.routes)
        router.toggle(True)
        self.assertFalse(router.enabled)
        self.assertIn("vJoy device(s) [2]", router.error)
        self.assertFalse(self.v1.owned)                 # nothing left half-acquired

    def test_second_device_busy_releases_the_first(self):
        class Busy(FakeVJoy):
            def acquire(self): raise RuntimeError("vJoy device 2 is busy")
        router = Router({"LEFT": self.left, "RIGHT": self.right}, make_layout(),
                        {1: self.v1, 2: Busy(2)}, self.routes)
        router.toggle(True)
        self.assertFalse(router.enabled)
        self.assertFalse(self.v1.owned)
        self.assertIn("busy", router.error)

    def test_single_device_callers_still_work(self):
        router = Router({"LEFT": self.left}, make_layout(), FakeVJoy(), [Route("LEFT", "axis", 1, "axis", 1)])
        router.toggle(True)
        self.left.feed(make_report({1: 0xFFFF})); router.step()
        self.assertAlmostEqual(router.vjoy.axes[1], 1.0, places=2)
        self.assertEqual(router.snapshot()["vjoy"]["axes"]["1"], 1.0)


class TestLayoutPerStick(unittest.TestCase):
    """Same model, different button numbering per stick (orientation setting):
    each stick decodes through its own layout."""

    def test_each_stick_decodes_with_its_own_layout(self):
        left, right = FakeStick("L"), FakeStick("R")
        right_lay = make_layout()
        left_lay = make_layout()
        # LEFT: legend button 1 is report bit 5 (left cluster renumbered by the firmware)
        swap = {1: 5, 2: 6, 3: 7, 4: 8, 5: 1, 6: 2, 7: 3, 8: 4}
        left_lay.buttons = {n: L.ButtonSpec(byte=BTN_OFF + (swap.get(n, n) - 1) // 8, bit=(swap.get(n, n) - 1) % 8)
                            for n in range(1, 25)}
        router = Router({"LEFT": left, "RIGHT": right}, {"LEFT": left_lay, "RIGHT": right_lay}, FakeVJoy(),
                        [Route("LEFT", "button", 1, "button", 1), Route("RIGHT", "button", 1, "button", 2)])
        router.toggle(True)
        left.feed(make_report(buttons=(5,)))      # physical bit 5 on LEFT ...
        right.feed(make_report(buttons=(1,)))     # ... and bit 1 on RIGHT are both "button 1"
        router.step()
        self.assertTrue(router.state["LEFT"].buttons[1]); self.assertFalse(router.state["LEFT"].buttons[5])
        self.assertTrue(router.state["RIGHT"].buttons[1])
        self.assertTrue(router.vjoy.buttons[1] and router.vjoy.buttons[2])
        snap = router.snapshot()
        self.assertEqual(snap["sticks"]["LEFT"]["layout"]["buttons"], 24)
        # a stick without its own layout borrows the shared one
        router2 = Router({"LEFT": left, "RIGHT": right}, right_lay, FakeVJoy(), [])
        self.assertIs(router2.layout_for("LEFT"), right_lay)
        router2.set_layout("LEFT", left_lay)
        self.assertIs(router2.layout_for("LEFT"), left_lay)
        self.assertIs(router2.layout_for("RIGHT"), right_lay)


class TestRoutesFromProfile(unittest.TestCase):
    def test_gremlin_profile_becomes_routing_table(self):
        cfg = load_config(CONFIG)
        routes = routes_from_profile(PROFILE, cfg)
        self.assertEqual(len(routes), 34)
        by = {(r.role, r.kind, r.number): (r.vkind, r.vnumber) for r in routes}
        self.assertEqual(by[("RIGHT", "button", 18)], ("button", 12))
        self.assertEqual(by[("LEFT", "axis", 1)], ("axis", 1))
        self.assertEqual(by[("LEFT", "hat", 1)], ("hat", 2))
        self.assertEqual({r.role for r in routes}, {"LEFT", "RIGHT"})

    def test_serials_come_from_config(self):
        cfg = load_config(CONFIG)
        self.assertEqual(cfg.device_for_serial("LEFTSTICK00001").role, "LEFT")


if __name__ == "__main__":
    unittest.main(verbosity=2)
