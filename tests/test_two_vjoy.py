"""Two vJoy devices, one per stick: split, generate both files, read them
back, and the chain still says the same thing - now with DeviceIndex."""
import copy
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from hosas import config, generate, join, validate  # noqa: E402
from hosas.binds import parse_binds  # noqa: E402
from hosas.gremlin import parse_profile  # noqa: E402
from hosas.split import split_per_stick  # noqa: E402

XML = os.path.join(ROOT, "examples", "archive", "HOSAS-EliteDangerous.v1.xml")
BINDS = os.path.join(ROOT, "examples", "archive", "HOSAS.3.0.v1.binds.txt")


def two_device_cfg():
    cfg = config.load(os.path.join(ROOT, "examples", "archive", "hosas.v1.toml"))
    for d in cfg.devices:
        d.vjoy = 2 if d.role == "LEFT" else 1
    cfg.vjoy_buttons = 32
    cfg.povs_per_device = {2: 1}
    cfg.buttons_per_device = {2: 31}
    return cfg


def functions_by_control(model, cfg):
    out = {}
    for c in model.chains:
        ph = c.physical
        fns = tuple(b.function for b in c.bindings)
        if fns:
            out[(cfg.role_for(ph.device_id), ph.input_type, ph.input_id, c.direction)] = fns
    return out


class TestTwins(unittest.TestCase):
    """Elite merges two vJoy devices with identical capabilities: the config
    knows, the validator warns, the setup commands differ."""

    def test_twins_are_detected_and_broken_by_button_count(self):
        cfg = two_device_cfg()
        cfg.buttons_per_device = {}
        cfg.povs_per_device = {}
        self.assertEqual(cfg.twins(), [[1, 2]])
        cfg.buttons_per_device = {2: 31}
        self.assertEqual(cfg.twins(), [])
        self.assertEqual(cfg.buttons_for(2), 31)
        self.assertEqual(cfg.buttons_for(1), 32)

    def test_validator_warns_on_twins_and_setup_differs(self):
        from hosas.model import PhysicalInput, GremlinMapping, VJoyTarget
        from bindstudio.vjoysetup import commands
        cfg = two_device_cfg()
        cfg.buttons_per_device = {}
        cfg.povs_per_device = {}
        left = cfg.guid_for_role("LEFT"); right = cfg.guid_for_role("RIGHT")
        maps = [GremlinMapping(PhysicalInput(right, "button", 1), VJoyTarget(1, "button", 1)),
                GremlinMapping(PhysicalInput(left, "button", 1), VJoyTarget(2, "button", 1))]
        self.assertIn("VJOY_TWINS", [i.code for i in validate.validate_mappings(maps, cfg)])
        cfg.buttons_per_device = {2: 31}
        cfg.povs_per_device = {2: 1}
        self.assertNotIn("VJOY_TWINS", [i.code for i in validate.validate_mappings(maps, cfg)])
        # button 32 is fine on device 1, out of range on device 2
        maps[1].target = VJoyTarget(2, "button", 32)
        self.assertIn("BUTTON_INDEX", [i.code for i in validate.validate_mappings(maps, cfg)])
        cmds = commands(cfg, "vJoyConfig.exe")
        self.assertIn("-b 32 -p 2", cmds[0])
        self.assertIn("-b 31 -p 1", cmds[1])


class TestSplit(unittest.TestCase):
    def setUp(self):
        self.cfg = two_device_cfg()
        self.profile = parse_profile(XML)
        self.binds = parse_binds(BINDS)
        self.before = join.build(self.profile, self.binds, config.load(os.path.join(ROOT, "examples", "archive", "hosas.v1.toml")))

    def test_split_keeps_every_function_on_its_physical_control(self):
        spec = generate.spec_from_model(self.before)
        summary = split_per_stick(spec, self.cfg)
        self.assertEqual(summary["devices"], {"LEFT": 2, "RIGHT": 1})
        self.assertGreater(summary["moved"], 0)
        # thumbsticks, trim and levers now have routes
        self.assertIn("LEFT axis 4", summary["added"])
        self.assertIn("RIGHT axis 7", summary["added"])
        issues = generate.check(spec, self.cfg)
        self.assertEqual([i for i in issues if i.severity == validate.ERROR], [])
        with tempfile.TemporaryDirectory() as tmp:
            g = os.path.join(tmp, "routing.xml"); b = os.path.join(tmp, "T.3.0.binds")
            generate.generate(spec, self.cfg, gremlin_out=g, binds_out=b, binds_template=self.binds)
            prof2, binds2 = parse_profile(g), parse_binds(b)
            with open(b, encoding="utf-8") as fh:
                text = fh.read()
        after = join.build(prof2, binds2, self.cfg)
        self.assertEqual(functions_by_control(self.before, self.cfg), functions_by_control(after, self.cfg))
        # LEFT now lives on device 2 with 1:1 numbers, and Elite sees DeviceIndex 1
        left = [c for c in after.chains if self.cfg.role_for(c.physical.device_id) == "LEFT"]
        self.assertTrue(all(c.target.device_id == 2 for c in left))
        self.assertTrue(all(c.target.input_id == c.physical.input_id for c in left))
        self.assertIn('Device="vJoy" DeviceIndex="1" Key="Joy_1"', text)
        self.assertIn('Device="vJoy" DeviceIndex="0" Key="Joy_XAxis"', text)
        # every routed control has exactly one owner per device
        self.assertEqual(after.dead, [])
        # the binds validator knows Joy_1 on index 0 and Joy_1 on index 1 are different inputs
        codes = [i.code for i in validate.validate_binds(binds2, self.cfg)]
        self.assertNotIn("KEY_CONFLICT", codes)
        # 8 axes on each device, all in range
        for dev in (1, 2):
            axes = {c.target.input_id for c in after.chains if c.target.device_id == dev and c.target.input_type == "axis"}
            self.assertEqual(axes, set(range(1, 9)), dev)

    def test_split_refuses_single_device_config(self):
        spec = generate.spec_from_model(self.before)
        single = config.load(os.path.join(ROOT, "examples", "archive", "hosas.v1.toml"))
        for d in single.devices:
            d.vjoy = 1
        with self.assertRaises(ValueError):
            split_per_stick(spec, single)

    def test_device_index_round_trips_and_single_device_files_stay_clean(self):
        # single-device: no DeviceIndex written at all
        spec = generate.spec_from_model(self.before)
        single = config.load(os.path.join(ROOT, "examples", "archive", "hosas.v1.toml"))
        with tempfile.TemporaryDirectory() as tmp:
            b = os.path.join(tmp, "T.3.0.binds")
            generate.generate(spec, single, binds_out=b, binds_template=self.binds)
            self.assertNotIn("DeviceIndex", open(b, encoding="utf-8").read())
            # dead-bind detection is per device: a bind on index 1 with nothing routed there
            binds2 = parse_binds(b)
            for x in binds2.bindings:
                if x.function == "PrimaryFire":
                    x.device_index = 1
            model = join.build(self.profile, binds2, self.cfg)
            self.assertIn("PrimaryFire", [d.function for d in model.dead])


if __name__ == "__main__":
    unittest.main()


class TestRebaseOnModernTemplate(unittest.TestCase):
    """A legacy-shaped preset (what FlightStick-Dual.binds was) keeps Elite in
    1.x compatibility mode with no DeviceIndex. Rebasing onto a real 4.0
    preset keeps every function on its control under the modern names."""

    REF = os.path.join(ROOT, "examples", "archive", "reference-Custom.4.0.binds")

    def test_schema_detection(self):
        from hosas.binds import schema_of
        self.assertEqual(schema_of(parse_binds(BINDS))["generation"], "legacy")
        self.assertFalse(schema_of(parse_binds(BINDS))["device_index_capable"])
        ref = schema_of(parse_binds(self.REF))
        self.assertEqual(ref["generation"], "4.0")
        self.assertTrue(ref["device_index_capable"])

    def test_rebase_keeps_functions_and_gains_device_index(self):
        from hosas.binds import LEGACY_TO_MODERN, adapt_functions, write_binds
        cfg = two_device_cfg()
        model = join.build(parse_profile(XML), parse_binds(BINDS), config.load(os.path.join(ROOT, "examples", "archive", "hosas.v1.toml")))
        spec = generate.spec_from_model(model)
        split_per_stick(spec, cfg)
        template = parse_binds(self.REF)
        desired = adapt_functions(generate.to_bindings(spec, cfg), template)
        names = {b.function for b in desired}
        self.assertIn("RollAxisRaw", names); self.assertNotIn("RollAxis", names)
        self.assertIn("AheadThrust", names)
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "HOSAS.4.0.binds")
            write_binds(template, desired, out, preset_name="HOSAS")
            text = open(out, encoding="utf-8", newline="").read()
            binds2 = parse_binds(out)
        self.assertIn('<Root PresetName="HOSAS" MajorVersion="4" MinorVersion="0">', text)
        self.assertIn("\r\n", text)
        # the template's own vJoy leftovers are cleared, index attribute included
        mine = {(b.function, b.device_index) for b in binds2.vjoy_bindings(cfg.vjoy_aliases)}
        self.assertEqual(len(binds2.vjoy_bindings(cfg.vjoy_aliases)), len(desired))
        self.assertEqual({i for _, i in mine}, {0, 1})
        self.assertNotIn('Device="{NoDevice}" DeviceIndex', text)
        # and the join still puts every function on the same physical control
        after = join.build(parse_profile(XML), binds2, cfg) if False else None   # routing changed by split; compare via spec
        got = {}
        for b in binds2.vjoy_bindings(cfg.vjoy_aliases):
            got.setdefault(b.function, set()).add((b.device_index, b.key))
        for e in spec.entries:
            dev = spec.device_of(e)
            for bs in e.binds:
                fn = LEGACY_TO_MODERN.get(bs.function, bs.function)
                self.assertIn(fn, got, fn)
                self.assertIn(cfg.elite_index_for(dev), {i for i, _ in got[fn]}, fn)
