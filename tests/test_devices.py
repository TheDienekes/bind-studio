"""Device registry: remember every controller by vid:pid:serial; add one as a
role -> a [[devices]] block in hosas.toml the engine can open."""
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from bindstudio.devices import Registry, add_role_to_config, device_key, role_name, synthetic_guid  # noqa: E402
from hosas import config  # noqa: E402

SEEN = [
    {"vid": 0x10F5, "pid": 0x7055, "product": "VelocityOne Flightstick", "manufacturer": "Turtle Beach",
     "serial": "LEFTSTICK00001", "usage": 4},
    {"vid": 0x044F, "pid": 0xB687, "product": "TWCS Throttle", "manufacturer": "Thrustmaster", "serial": "", "usage": 4},
]


class TestRegistry(unittest.TestCase):
    def test_merge_remembers_and_flags_present(self):
        with tempfile.TemporaryDirectory() as tmp:
            reg = Registry(os.path.join(tmp, "registry.json"))
            rows = reg.merge(SEEN)
            self.assertEqual(len(rows), 2)
            self.assertTrue(all(r["present"] for r in rows))
            self.assertEqual({r["vidpid"] for r in rows}, {"10F5:7055", "044F:B687"})
            # a later scan without the throttle: still remembered, not present
            reg2 = Registry(os.path.join(tmp, "registry.json"))
            rows = reg2.merge(SEEN[:1])
            throttle = [r for r in rows if r["product"] == "TWCS Throttle"][0]
            self.assertFalse(throttle["present"])
            self.assertTrue(throttle["first_seen"] <= throttle["last_seen"])
            reg2.set_nickname(throttle["key"], "Left throttle")
            self.assertEqual(Registry(os.path.join(tmp, "registry.json")).get(throttle["key"])["nickname"], "Left throttle")

    def test_keys_and_guids_are_stable(self):
        self.assertEqual(device_key(0x10F5, 0x7055, "abc"), "10f5:7055:abc")
        self.assertEqual(device_key(1, 2, ""), "0001:0002:-")
        self.assertEqual(synthetic_guid(1, 2, "x"), synthetic_guid(1, 2, "x"))
        self.assertNotEqual(synthetic_guid(1, 2, "x"), synthetic_guid(1, 2, "y"))
        self.assertEqual(role_name("Left throttle"), "LEFT_THROTTLE")
        self.assertEqual(role_name("  wheel! "), "WHEEL")


class TestAddRole(unittest.TestCase):
    def test_block_lands_in_hosas_toml_and_loads(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = os.path.join(tmp, "hosas.toml")
            shutil.copy(os.path.join(ROOT, "hosas.toml"), p)
            dev = {**SEEN[1], "nickname": "Throttle"}
            add_role_to_config(p, "throttle", dev, vjoy=3)
            cfg = config.load(p)
            t = [d for d in cfg.devices if d.role == "THROTTLE"][0]
            self.assertEqual((t.vid, t.pid), (0x044F, 0xB687))
            self.assertEqual(t.vjoy, 3)
            self.assertEqual(t.name, "Throttle")
            self.assertEqual(cfg.vjoy_for_role("THROTTLE"), 3)
            self.assertIn(3, cfg.vjoy_ids())
            self.assertEqual(cfg.guid_for_role("THROTTLE"), synthetic_guid(0x044F, 0xB687, ""))
            # the existing sticks are untouched and comments survive
            self.assertEqual({d.role for d in cfg.devices}, {"LEFT", "RIGHT", "THROTTLE"})
            self.assertIn("# HOSAS tool metadata.", open(p, encoding="utf-8").read())
            with self.assertRaises(ValueError):
                add_role_to_config(p, "throttle", dev, vjoy=4)     # duplicate role
            with self.assertRaises(ValueError):
                add_role_to_config(p, "left2", {**SEEN[0]}, vjoy=4)  # serial already configured

    def test_api_device_add_keeps_vjoy_capabilities_distinct(self):
        """Fresh PC: two sticks added one after the other must not become vJoy twins."""
        from bindstudio import app
        from bindstudio.devices import Registry, device_key
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = os.path.join(tmp, "hosas.toml")
            open(cfg_path, "w", encoding="utf-8").write("# fresh\n[vjoy]\nbuttons = 32\npovs = 1\n")
            with mock.patch.object(app, "PROFILES_DIR", os.path.join(tmp, "profiles")):    # never the real layouts
                api = app.Api(cfg_path)
            api._registry = Registry(os.path.join(tmp, "registry.json"))
            api._registry.merge([{**SEEN[0], "serial": "S1"}, {**SEEN[0], "serial": "S2"}])
            api._open_sticks = lambda: None          # no hardware here
            k1, k2 = device_key(SEEN[0]["vid"], SEEN[0]["pid"], "S1"), device_key(SEEN[0]["vid"], SEEN[0]["pid"], "S2")
            r = api.device_add(k1, "LEFT"); self.assertNotIn("error", r, r.get("error"))
            r = api.device_add(k2, "RIGHT"); self.assertNotIn("error", r, r.get("error"))
            cfg = config.load(cfg_path)
            self.assertEqual(cfg.vjoy_ids(), [1, 2])
            self.assertEqual(cfg.buttons_for(2), 31)
            self.assertEqual(cfg.twins(), [])
            st = api.state()
            self.assertEqual(st["caps"]["LEFT"]["word"], "left hand")
            self.assertEqual(st["caps"]["LEFT"]["klass"], "stick")


if __name__ == "__main__":
    unittest.main()


class TestClassesAndWatcher(unittest.TestCase):
    def test_guess_class(self):
        from bindstudio.devices import guess_class, role_word
        self.assertEqual(guess_class("VelocityOne Flightstick", "Turtle Beach"), "stick")
        self.assertEqual(guess_class("T.16000M", "Thrustmaster"), "stick")
        self.assertEqual(guess_class("TWCS Throttle"), "throttle")
        self.assertEqual(guess_class("G29 Driving Force Racing Wheel"), "wheel")
        self.assertEqual(guess_class("MFG Crosswind V3"), "pedals")
        self.assertEqual(guess_class("Xbox Wireless Controller"), "pad")
        self.assertEqual(guess_class("BBI-32 Button Box"), "panel")
        self.assertEqual(guess_class("", "", usage=5), "pad")
        self.assertEqual(guess_class("Mystery", usage=8), "other")
        self.assertEqual(role_word("LEFT"), "left hand")
        self.assertEqual(role_word("THROTTLE2"), "second throttle")
        self.assertEqual(role_word("MY_BOX"), "my box")

    def test_watcher_reports_the_device_that_changed(self):
        from bindstudio.engine.hid_reader import FakeWatcher
        w = FakeWatcher().open([{"key": "a"}, {"key": "b"}])
        w.feed("a", b"\x00\x00"); w.feed("b", b"\x00\x00")
        self.assertEqual(w.poll(), [])                      # first report is the baseline
        w.feed("a", b"\x00\x00"); w.feed("b", b"\x01\x00")
        self.assertEqual(w.poll(), ["b"])
        self.assertEqual(w.poll(), [])                      # nothing new
        w.feed("a", b"\x7f\x00")
        self.assertEqual(w.poll(), ["a"])
