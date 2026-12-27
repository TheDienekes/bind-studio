"""The rebind operations, on the real (frozen) files, end to end through
generate: edit the spec, write both files to a temp dir, parse them back."""

import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from bindstudio.engine import editor  # noqa: E402
from hosas import config, generate, join  # noqa: E402
from hosas.binds import function_kinds, parse_binds  # noqa: E402
from hosas.gremlin import parse_profile  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROFILE = os.path.join(ROOT, "examples", "archive", "HOSAS-EliteDangerous.v1.xml")
BINDS = os.path.join(ROOT, "examples", "FlightStick-Dual.binds")
CONFIG = os.path.join(ROOT, "examples", "archive", "hosas.v1.toml")  # frozen fixture: single vJoy device, 2 POVs


def spec_and_template():
    cfg = config.load(CONFIG)
    profile = parse_profile(PROFILE)
    binds = parse_binds(BINDS)
    return generate.spec_from_model(join.build(profile, binds, cfg)), binds, cfg


def chains_after(spec, cfg, template):
    """Write both files, reparse, return {(role,kind,num,dir): [functions]}."""
    with tempfile.TemporaryDirectory() as tmp:
        g = os.path.join(tmp, "p.xml"); b = os.path.join(tmp, "T.3.0.binds")
        generate.generate(spec, cfg, gremlin_out=g, binds_out=b, binds_template=template)
        model = join.build(parse_profile(g), parse_binds(b), cfg)
    out = {}
    for c in model.chains:
        ph = c.physical
        out[(cfg.role_for(ph.device_id), ph.input_type, ph.input_id, c.direction)] = \
            ([x.function for x in c.bindings], c.target.input_id)
    return out


class TestSetFunction(unittest.TestCase):
    def test_change_a_button_function(self):
        spec, tpl, cfg = spec_and_template()
        editor.set_function(spec, "RIGHT", "button", 18, "DeployHeatSink")   # was PrimaryFire
        after = chains_after(spec, cfg, tpl)
        self.assertEqual(after[("RIGHT", "button", 18, None)][0], ["DeployHeatSink"])

    def test_function_moves_not_duplicates(self):
        spec, tpl, cfg = spec_and_template()
        editor.set_function(spec, "RIGHT", "button", 2, "PrimaryFire")   # steal it from 18
        after = chains_after(spec, cfg, tpl)
        self.assertEqual(after[("RIGHT", "button", 2, None)][0], ["PrimaryFire"])
        self.assertEqual(after[("RIGHT", "button", 18, None)][0], [])

    def test_axis_end_as_a_button_keeps_the_analogue_binding(self):
        """A thumbstick push (one end of an axis) carries a button-type
        function next to the axis's own analogue function."""
        spec, tpl, cfg = spec_and_template()
        editor.set_function(spec, "RIGHT", "axis", 1, "CycleNextTarget", half="Pos")
        editor.set_function(spec, "RIGHT", "axis", 1, "CyclePreviousTarget", direction="Neg")  # direction also accepted
        with tempfile.TemporaryDirectory() as tmp:
            g = os.path.join(tmp, "p.xml"); b = os.path.join(tmp, "T.3.0.binds")
            generate.generate(spec, cfg, gremlin_out=g, binds_out=b, binds_template=tpl)
            out = parse_binds(b)
            model = join.build(parse_profile(g), out, cfg)
        keys = {x.function: (x.slot, x.key) for x in out.vjoy_bindings()}
        axis = keys["RollAxis"][1]                                            # whichever vJoy axis the fixture routes it to
        self.assertEqual(keys["RollAxis"][0], "Binding")                      # analogue binding untouched
        self.assertEqual(keys["CycleNextTarget"], ("Primary", f"Pos_{axis}"))
        self.assertEqual(keys["CyclePreviousTarget"], ("Primary", f"Neg_{axis}"))
        rows = {(c.half, tuple(x.function for x in c.bindings)) for c in model.chains
                if cfg.role_for(c.physical.device_id) == "RIGHT" and c.physical.input_type == "axis" and c.physical.input_id == 1}
        self.assertEqual(rows, {(None, ("RollAxis",)), ("Pos", ("CycleNextTarget",)), ("Neg", ("CyclePreviousTarget",))})
        # clearing one end leaves the other and the axis alone
        editor.set_function(spec, "RIGHT", "axis", 1, None, half="Pos")
        e = [x for x in spec.entries if x.device == "RIGHT" and x.input_type == "axis" and x.input_id == 1][0]
        self.assertEqual({(x.half, x.function) for x in e.binds}, {(None, "RollAxis"), ("Neg", "CyclePreviousTarget")})
        with self.assertRaises(editor.EditError):
            editor.set_function(spec, "RIGHT", "button", 2, "PrimaryFire", half="Pos")

    def test_clear_a_function(self):
        spec, tpl, cfg = spec_and_template()
        editor.set_function(spec, "LEFT", "button", 4, None)   # ToggleFlightAssist gone
        after = chains_after(spec, cfg, tpl)
        self.assertEqual(after[("LEFT", "button", 4, None)][0], [])

    def test_hat_direction_only_touches_that_direction(self):
        spec, tpl, cfg = spec_and_template()
        editor.set_function(spec, "RIGHT", "hat", 1, "DeployHeatSink", direction="Up")
        after = chains_after(spec, cfg, tpl)
        self.assertEqual(after[("RIGHT", "hat", 1, "Up")][0], ["DeployHeatSink"])
        self.assertEqual(after[("RIGHT", "hat", 1, "Right")][0], ["IncreaseWeaponsPower"])

    def test_axis_keeps_inversion(self):
        spec, tpl, cfg = spec_and_template()
        editor.set_function(spec, "RIGHT", "axis", 2, "YawAxis")   # PitchAxis was inverted
        e = [x for x in spec.entries if (x.device, x.input_type, x.input_id) == ("RIGHT", "axis", 2)][0]
        self.assertTrue(e.binds[0].inverted)
        self.assertEqual(e.binds[0].slot, "Binding")

    def test_unrouted_control_refused(self):
        spec, _, _ = spec_and_template()
        with self.assertRaises(editor.EditError):
            editor.set_function(spec, "LEFT", "button", 9, "PrimaryFire")


class TestInverted(unittest.TestCase):
    def _axis_with_function(self, spec):
        for e in spec.entries:
            if e.input_type == "axis" and e.binds:
                return e
        self.fail("fixture has no bound axis")

    def test_set_and_flip_round_trip_through_the_binds_file(self):
        spec, template, cfg = spec_and_template()
        e = self._axis_with_function(spec)
        before = e.binds[0].inverted
        editor.set_inverted(spec, e.device, "axis", e.input_id, not before)
        self.assertEqual(e.binds[0].inverted, (not before))
        flipped = editor.flip_inverted(spec, e.device, "axis", e.input_id)
        self.assertEqual(flipped, [b.function for b in e.binds])
        self.assertEqual(e.binds[0].inverted, before)
        # and it lands in the written file
        editor.set_inverted(spec, e.device, "axis", e.input_id, True)
        with tempfile.TemporaryDirectory() as tmp:
            g = os.path.join(tmp, "p.xml"); b = os.path.join(tmp, "T.3.0.binds")
            generate.generate(spec, cfg, gremlin_out=g, binds_out=b, binds_template=template)
            again = parse_binds(b)
        fn = e.binds[0].function
        self.assertTrue(any(x.inverted for x in again.bindings if x.function == fn))

    def test_unrouted_or_non_axis_is_a_no_op(self):
        spec, _, _ = spec_and_template()
        self.assertEqual(editor.set_inverted(spec, "RIGHT", "button", 1, True), 0)
        self.assertEqual(editor.flip_inverted(spec, "RIGHT", "axis", 99), [])


class TestRenumber(unittest.TestCase):
    def test_routes_follow_their_physical_button(self):
        spec, template, cfg = spec_and_template()
        before = {(e.device, e.input_type, e.input_id): (e.vjoy, [b.function for b in e.binds])
                  for e in spec.entries if e.device == "LEFT" and e.input_type == "button"}
        self.assertTrue(any(k[2] in (1, 5) for k in before))
        swap = {1: 5, 2: 6, 3: 7, 4: 8, 5: 1, 6: 2, 7: 3, 8: 4}
        moved = editor.renumber(spec, "LEFT", "button", swap)
        self.assertGreater(moved, 0)
        after = {(e.device, e.input_type, e.input_id): (e.vjoy, [b.function for b in e.binds])
                 for e in spec.entries if e.device == "LEFT" and e.input_type == "button"}
        for (role, kind, n), v in before.items():
            self.assertEqual(after[(role, kind, swap.get(n, n))], v)
        # nothing on the other stick moved
        self.assertEqual(editor.renumber(spec, "RIGHT", "button", {}), 0)
        # and it survives a write/reparse
        out = chains_after(spec, cfg, template)
        for (role, kind, n), (vj, fns) in before.items():
            if fns:
                self.assertEqual(out[(role, kind, swap.get(n, n), None)][0], fns)


class TestRenumberLabels(unittest.TestCase):
    def test_labels_follow_and_comments_survive(self):
        text = """# top comment
[labels.LEFT]
"axis.6" = "lever left"
"button.1" = "A - right-hand cluster"   # keep me
"button.5" = "A - left-hand cluster"

[labels.RIGHT]
"button.1" = "A - left-hand cluster"
"""
        with tempfile.TemporaryDirectory() as tmp:
            p = os.path.join(tmp, "hosas.toml")
            open(p, "w", encoding="utf-8").write(text)
            n = config.renumber_labels(p, "LEFT", "button", {1: 5, 5: 1})
            got = open(p, encoding="utf-8").read()
        self.assertEqual(n, 2)
        self.assertIn('"button.5" = "A - right-hand cluster"   # keep me', got)
        self.assertIn('"button.1" = "A - left-hand cluster"\n\n[labels.RIGHT]', got)
        self.assertIn('# top comment', got)
        self.assertIn('[labels.RIGHT]\n"button.1" = "A - left-hand cluster"', got)   # untouched


class TestTargets(unittest.TestCase):
    def test_align_one_to_one_and_manual_target_swap(self):
        spec, tpl, cfg = spec_and_template()
        # a device per stick (LEFT -> vJoy 2), as the split leaves it
        for e in spec.entries:
            if e.device == "LEFT":
                e.device_id = 2
        # scramble LEFT buttons, then align: physical N == Joy_N again, functions untouched
        before = {(e.input_type, e.input_id): [b.function for b in e.binds] for e in spec.entries if e.device == "LEFT"}
        for e in spec.entries:
            if e.device == "LEFT" and e.input_type == "button":
                e.vjoy = 100 + e.input_id
        n = editor.align_one_to_one(spec, "LEFT", {"button": 32, "axis": 8, "hat": 4})
        self.assertGreater(n, 0)
        for e in spec.entries:
            if e.device == "LEFT":
                self.assertEqual(e.vjoy, e.input_id)
                self.assertEqual([b.function for b in e.binds], before[(e.input_type, e.input_id)])
        # past the device's capacity a control keeps its target
        big = [e for e in spec.entries if e.device == "LEFT" and e.input_type == "button"][0]
        big.input_id, big.vjoy = 40, 7
        self.assertEqual(editor.align_one_to_one(spec, "LEFT", {"button": 32}), 0)
        self.assertEqual(big.vjoy, 7)
        big.input_id = 1
        # manual target: free slot moves, taken slot swaps
        a = [e for e in spec.entries if (e.device, e.input_type, e.input_id) == ("LEFT", "button", 2)][0]
        b = [e for e in spec.entries if (e.device, e.input_type, e.input_id) == ("LEFT", "button", 3)][0]
        self.assertIsNone(editor.set_target(spec, "LEFT", "button", 2, 30))
        self.assertEqual(a.vjoy, 30)
        self.assertEqual(editor.set_target(spec, "LEFT", "button", 2, b.vjoy), ("LEFT", "button", 3))
        self.assertEqual((a.vjoy, b.vjoy), (3, 30))
        with self.assertRaises(editor.EditError):
            editor.set_target(spec, "LEFT", "button", 99, 1)
        with self.assertRaises(editor.EditError):
            editor.set_target(spec, "LEFT", "button", 2, 0)

    def test_align_refuses_to_collide_on_a_shared_device(self):
        spec, tpl, cfg = spec_and_template()          # v1: both sticks on vJoy 1
        for e in spec.entries:
            if e.device == "LEFT" and e.input_type == "button":
                e.vjoy = 100 + e.input_id
        editor.align_one_to_one(spec, "LEFT", {"button": 128})
        seen = {}
        for e in spec.entries:
            if e.input_type == "button":
                self.assertNotIn(e.vjoy, seen, f"Joy_{e.vjoy} driven twice")
                seen[e.vjoy] = e


class TestMoveRoute(unittest.TestCase):
    def test_move_onto_an_unrouted_control(self):
        spec, tpl, cfg = spec_and_template()
        editor.move_route(spec, ("RIGHT", "button", 18), ("LEFT", "button", 9))
        after = chains_after(spec, cfg, tpl)
        self.assertEqual(after[("LEFT", "button", 9, None)], (["PrimaryFire"], 12))   # same vJoy 12
        self.assertNotIn(("RIGHT", "button", 18, None), after)

    def test_move_onto_a_routed_control_swaps(self):
        spec, tpl, cfg = spec_and_template()
        editor.move_route(spec, ("RIGHT", "button", 18), ("LEFT", "button", 4))
        after = chains_after(spec, cfg, tpl)
        # functions swap; each control keeps its own vJoy number
        self.assertEqual(after[("LEFT", "button", 4, None)], (["PrimaryFire"], 16))
        self.assertEqual(after[("RIGHT", "button", 18, None)], (["ToggleFlightAssist"], 12))

    def test_kind_mismatch_refused(self):
        spec, _, _ = spec_and_template()
        with self.assertRaises(editor.EditError):
            editor.move_route(spec, ("RIGHT", "button", 18), ("LEFT", "axis", 1))

    def test_move_axis_swaps_functions_targets_stay(self):
        spec, tpl, cfg = spec_and_template()
        editor.move_route(spec, ("LEFT", "axis", 1), ("RIGHT", "axis", 1))
        after = chains_after(spec, cfg, tpl)
        # v1 fixture: LEFT axis 1 -> vJoy X (1), RIGHT axis 1 -> vJoy Rx (4); numbers stay put
        self.assertEqual(after[("RIGHT", "axis", 1, None)], (["LateralThrust"], 4))
        self.assertEqual(after[("LEFT", "axis", 1, None)], (["RollAxis"], 1))

    def test_move_onto_unrouted_control_with_per_stick_devices(self):
        spec, tpl, cfg = spec_and_template()
        # per-stick devices: LEFT -> 2, RIGHT -> 1; free the LEFT thumb X (axis 4) target
        dev = {"LEFT": 2, "RIGHT": 1}
        for e in spec.entries:
            e.device_id = dev[e.device]
        spec.vjoy_device_id = 1
        for e in spec.entries:
            if e.device_id == 1:
                e.device_id = 0
        editor.move_route(spec, ("RIGHT", "button", 18), ("LEFT", "button", 9), device_for_role=dev.get)
        new = [e for e in spec.entries if (e.device, e.input_type, e.input_id) == ("LEFT", "button", 9)][0]
        self.assertEqual(spec.device_of(new), 2)
        self.assertEqual(new.vjoy, 9)                       # 1:1 with the physical number
        self.assertEqual([b.function for b in new.binds], ["PrimaryFire"])
        old = [e for e in spec.entries if (e.device, e.input_type, e.input_id) == ("RIGHT", "button", 18)][0]
        self.assertEqual(old.binds, [])                     # still routed, now unbound


class TestAxisModeRoundTrip(unittest.TestCase):
    def test_relative_mode_survives_generate(self):
        spec, tpl, cfg = spec_and_template()
        e = [x for x in spec.entries if (x.device, x.input_type, x.input_id) == ("RIGHT", "axis", 4)][0]
        e.axis_mode, e.axis_scaling = "relative", "0.25"
        with tempfile.TemporaryDirectory() as tmp:
            g = os.path.join(tmp, "p.xml"); b = os.path.join(tmp, "T.3.0.binds"); t = os.path.join(tmp, "m.toml")
            generate.save(spec, t)
            again = generate.load(t)
            e2 = [x for x in again.entries if (x.device, x.input_type, x.input_id) == ("RIGHT", "axis", 4)][0]
            self.assertEqual((e2.axis_mode, e2.axis_scaling), ("relative", "0.25"))
            generate.generate(again, cfg, gremlin_out=g, binds_out=b, binds_template=tpl)
            m = [x for x in parse_profile(g).mappings
                 if x.physical.input_type == "axis" and x.physical.input_id == 4
                 and cfg.role_for(x.physical.device_id) == "RIGHT"][0]
        self.assertEqual((m.axis_mode, m.axis_scaling), ("relative", "0.25"))


class TestFillOneToOne(unittest.TestCase):
    def _split(self):
        """Two vJoy devices (RIGHT=1, LEFT=2), routes already 1:1 per stick."""
        from hosas.split import split_per_stick
        with tempfile.TemporaryDirectory() as tmp:
            p = os.path.join(tmp, "hosas.toml"); shutil.copy(CONFIG, p)
            config.set_vjoy_per_stick(p, {"RIGHT": 1, "LEFT": 2}, povs_per_device={2: 1}, buttons_per_device={2: 31})
            cfg = config.load(p)
        spec = generate.spec_from_model(join.build(parse_profile(PROFILE), parse_binds(BINDS), cfg))
        split_per_stick(spec, cfg, fill=False)
        return spec, cfg

    def test_every_physical_control_reaches_vjoy_once(self):
        spec, cfg = self._split()
        caps = {"axes": 8, "buttons": 24, "hats": 1}
        before = len(spec.entries)
        added = editor.fill_one_to_one(spec, "RIGHT", caps, device=1, limits={"axis": 8, "button": 32, "hat": 4}, povs=2)
        self.assertTrue(added)
        self.assertEqual(len(spec.entries), before + len(added))
        # every RIGHT button 1..24 now has a route, nothing twice, 1:1 numbering for the new ones
        routed = {(e.input_type, e.input_id) for e in spec.entries if e.device == "RIGHT"}
        for n in range(1, 25):
            self.assertIn(("button", n), routed)
        for lab in added:
            _, kind, n = lab.split()
            e = [x for x in spec.entries if x.device == "RIGHT" and x.input_type == kind and x.input_id == int(n)][0]
            self.assertEqual(e.vjoy, int(n))
        self.assertEqual(editor.fill_one_to_one(spec, "RIGHT", caps, device=1), [])   # idempotent
        # a vJoy number someone else already drives is skipped, not stolen
        spec2, _ = self._split()
        spec2.entries.append(editor.MappingEntry(device="LEFT", input_type="button", input_id=9, vjoy=9, mode="Default", device_id=1))
        added2 = editor.fill_one_to_one(spec2, "RIGHT", caps, device=1)
        self.assertNotIn("RIGHT button 9", added2)
        self.assertIn("RIGHT button 10", added2)


class TestCalibrationIsSafe(unittest.TestCase):
    """Relearn works on a copy; cancel or failure never degrades the layout."""

    def _api(self, tmp):
        from bindstudio import app
        from bindstudio.engine import layout as L
        from bindstudio.engine.hid_reader import FakeStick
        from bindstudio.engine.router import Router
        from bindstudio.engine.vjoy_out import FakeVJoy
        sys.path.insert(0, os.path.join(ROOT, "tests"))
        from test_engine import make_layout
        with mock.patch.object(app, "PROFILES_DIR", os.path.join(tmp, "profiles")):    # never the real layouts
            api = app.Api()
        api._layouts = {"LEFT": make_layout(), "RIGHT": make_layout()}
        api._sticks = {"LEFT": FakeStick("L"), "RIGHT": FakeStick("R")}
        api._router = Router(api._sticks, dict(api._layouts), FakeVJoy(), [])
        app.LAYOUT_DIR = tmp
        app.LAYOUT_PATH = os.path.join(tmp, "l.json")
        app.layout_path_for = lambda role: os.path.join(tmp, f"l-{role}.json")
        return api

    def test_cancelled_button_relearn_keeps_buttons(self):
        with tempfile.TemporaryDirectory() as tmp:
            api = self._api(tmp)
            api.relearn("LEFT", "button", 1)
            self.assertEqual(len(api._layouts["LEFT"].buttons), 24)   # live layout untouched
            self.assertEqual(len(api._scratch.buttons), 0)            # copy is being relearned
            api.calibrate_cancel()
            self.assertEqual(len(api._layouts["LEFT"].buttons), 24)

    def test_skipped_relearn_keeps_old_spec(self):
        with tempfile.TemporaryDirectory() as tmp:
            api = self._api(tmp)
            old = api._layouts["LEFT"].axes[5]
            api.relearn("LEFT", "axis", 5)
            api.calibrate_next(skip=True)   # rest
            api.calibrate_next(skip=True)   # axis 5 - skipped, nothing learned
            self.assertIsNone(api._calibrator)
            self.assertEqual(api._layouts["LEFT"].axes[5], old)   # merge kept the old one
            self.assertTrue(os.path.isfile(os.path.join(tmp, "l-LEFT.json")))   # this stick's own file
            self.assertFalse(os.path.isfile(os.path.join(tmp, "l-RIGHT.json")))  # the other one untouched


class TestRouteControl(unittest.TestCase):
    def test_route_then_bind(self):
        spec, tpl, cfg = spec_and_template()
        free = editor.free_vjoy(spec, "button", 32)
        self.assertEqual(free[:3], [25, 26, 27])
        editor.route_control(spec, "LEFT", "button", 9, free[0])
        editor.set_function(spec, "LEFT", "button", 9, "DeployHeatSink")
        after = chains_after(spec, cfg, tpl)
        self.assertEqual(after[("LEFT", "button", 9, None)], (["DeployHeatSink"], 25))

    def test_occupied_vjoy_refused(self):
        spec, _, _ = spec_and_template()
        with self.assertRaises(editor.EditError):
            editor.route_control(spec, "LEFT", "button", 9, 12)

    def test_function_kinds(self):
        kinds = function_kinds(parse_binds(BINDS))
        self.assertEqual(kinds["RollAxis"], "axis")
        self.assertEqual(kinds["PrimaryFire"], "digital")
        self.assertEqual(kinds["MouseSensitivity"], "setting")


if __name__ == "__main__":
    unittest.main(verbosity=2)
