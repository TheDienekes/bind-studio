"""Any controller: what it says about itself, the list of known models, and
the photo with its buttons marked - kept, moved to another PC, and refused
when the file is nonsense."""

import base64
import json
import os
import shutil
import sys
import tempfile
import types
import unittest
import zipfile
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from bindstudio import app, devicemap, known  # noqa: E402
from bindstudio.devices import class_of, title_of  # noqa: E402
from bindstudio.engine.descriptor import layout_from, parse  # noqa: E402
from bindstudio.engine.hid_reader import Stick  # noqa: E402
from bindstudio.engine.layout import AxisSpec, ReportLayout  # noqa: E402

with open(os.path.join(HERE, "data", "descriptors.json"), encoding="utf-8") as fh:
    SAID = {k: bytes.fromhex(v) for k, v in json.load(fh).items() if not k.startswith("_")}
JPEG = b"\xff\xd8\xff\xe0" + b"not really a picture" + b"\xff\xd9"
JPEG_URL = "data:image/jpeg;base64," + base64.b64encode(JPEG).decode()


class TestDescriptor(unittest.TestCase):
    def test_velocityone_says_what_teaching_found(self):
        """The layout taught by hand on the real stick, against its own words."""
        taught = ReportLayout.load(os.path.join(ROOT, "bindstudio", "layouts", "velocityone.json"))
        said = layout_from(SAID["velocityone"])
        self.assertEqual({(b.byte, b.bit) for b in said.buttons.values()}, {(b.byte, b.bit) for b in taught.buttons.values()})
        self.assertEqual({a.offset for a in said.axes.values()}, {a.offset for a in taught.axes.values()})
        self.assertEqual(said.hats[1].byte, taught.hats[1].byte)
        self.assertEqual(said.hats[1].values, taught.hats[1].values)

    def test_t16000m_without_report_ids(self):
        said = layout_from(SAID["t16000m"])
        self.assertFalse(parse(SAID["t16000m"])[1])
        self.assertEqual((sorted(said.axes), len(said.buttons), len(said.hats)), ([1, 2, 6, 7], 16, 1))
        # id 0, buttons 1 and 16, hat right, X at its far end, Y in the middle (14 bits each)
        report = bytes([0, 0x01, 0x80, 0x02, 0xFF, 0x3F, 0x00, 0x20, 128, 0])
        got = said.decode(report)
        self.assertEqual([n for n, on in got.buttons.items() if on], [1, 16])
        self.assertEqual(got.hats[1], 2)
        self.assertEqual(got.axes[1], 1.0)
        self.assertAlmostEqual(got.axes[2], 0.0, places=3)
        self.assertEqual(got.axes[7], -1.0)

    def test_others(self):
        twcs, xbox = layout_from(SAID["twcs"]), layout_from(SAID["xbox"])
        self.assertEqual((len(twcs.axes), len(twcs.buttons)), (8, 14))
        self.assertEqual(xbox.axes[1].hi, 65535)             # written as 0..-1
        self.assertEqual(sorted(xbox.axes), [1, 2, 3, 4, 5])
        self.assertIsNone(xbox.hats[1].direction(bytes(14)))  # 0 = nothing pressed

    def test_nonsense_is_no_layout(self):
        for data in (b"", b"\x05", b"\xff" * 40, bytes(range(256)), SAID["twcs"][:31]):
            layout_from(data)                                # must not raise
        self.assertIsNone(layout_from(b""))

    def test_packed_axis(self):
        a = AxisSpec(offset=1, size=2, lo=0, hi=1023, shift=3, bits=10)
        self.assertEqual(a.raw(bytes([0, 0xF8, 0x1F])), 1023)
        b = AxisSpec(offset=1, size=2, lo=-512, hi=511, signed=True, shift=3, bits=10)
        self.assertEqual(b.raw(bytes([0, 0x00, 0x10])), -512)
        lay = ReportLayout()
        lay.axes = {1: a, 2: AxisSpec(offset=4)}
        saved = lay.to_dict()
        self.assertNotIn("bits", saved["axes"]["2"])         # older versions can still read plain ones
        self.assertEqual(ReportLayout.from_dict(saved).axes, lay.axes)


class TestKnown(unittest.TestCase):
    def test_names_and_classes(self):
        self.assertEqual(title_of({"vid": 0x044F, "pid": 0xB10A, "product": "Controller"}), "Thrustmaster T.16000M")
        self.assertEqual(title_of({"vid": 1, "pid": 2, "product": "My box"}), "My box")
        self.assertEqual(class_of(0x044F, 0xB687), "throttle")
        self.assertEqual(class_of(0x046D, 0xC24F), "wheel")
        self.assertEqual(class_of(1, 2, "Some rudder pedals"), "pedals")

    def test_every_entry_is_well_formed(self):
        known.lookup(0, 0)
        self.assertGreater(len(known._list), 900)
        for key, entry in known._list.items():
            self.assertRegex(key, r"^[0-9a-f]{4}:[0-9a-f]{4}$")
            self.assertIn(entry["klass"], ("stick", "throttle", "pedals", "wheel", "panel", "pad"))
            for ident, name in entry.get("controls", {}).items():
                self.assertRegex(ident, r"^(axis|button|hat)\.\d+$")
                self.assertTrue(0 < len(name) <= 48, name)

    def test_names_for_a_layout(self):
        names = known.names_for(0x044F, 0xB10A, "stick", layout_from(SAID["t16000m"]))
        self.assertEqual(names["button.1"], "primary trigger")
        self.assertEqual(names["axis.6"], "stick twist")
        names = known.names_for(1, 2, "stick", layout_from(SAID["twcs"]))      # unknown model: axes only
        self.assertEqual((names["axis.1"], names["axis.4"]), ("stick left/right", "Rx axis"))
        self.assertNotIn("button.1", names)


class FakeHid:
    """Stands in for the hid module: controllers by (vid, pid, serial)."""

    def __init__(self, *found):
        self.found = found                       # (vid, pid, serial, product, descriptor, [reports])

    def enumerate(self, vid=0, pid=0):
        return [{"vendor_id": f[0], "product_id": f[1], "serial_number": f[2], "product_string": f[3], "manufacturer_string": "",
                 "usage_page": 1, "usage": 4, "path": str(i).encode()} for i, f in enumerate(self.found) if vid in (0, f[0]) and pid in (0, f[1])]

    def device(self):
        module = self

        class Device:
            def open_path(self, path):
                self.it = module.found[int(path)]
                self.queue = list(self.it[5])

            def set_nonblocking(self, on): pass
            def close(self): pass
            def get_report_descriptor(self): return list(self.it[4])
            def read(self, n): return list(self.queue.pop(0)) if self.queue else []
        return Device()


class TestStick(unittest.TestCase):
    def test_byte_0_is_always_the_report_id(self):
        fake = FakeHid((0x044F, 0xB10A, "", "T.16000M", SAID["t16000m"], [bytes(9)]),
                       (0x044F, 0xB687, "x", "TWCS", SAID["twcs"], [bytes([1] + [5] * 20), bytes([9, 9, 9])]))
        with mock.patch.dict(sys.modules, {"hid": fake}):
            stick = Stick("", 0x044F, 0xB10A).open()          # no serial number, no report ids
            self.assertEqual(len(stick.latest()), 10)
            throttle = Stick("x", 0x044F, 0xB687).open()
            self.assertEqual(throttle.latest()[0], 1)          # the other kind of report is ignored


class TestMap(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.layout = layout_from(SAID["t16000m"])

    def test_places_survive_teaching_in_another_order(self):
        spots = devicemap.spots_in([{"x": .5, "y": .25, "name": "Trigger", "controls": [{"kind": "button", "number": 1}]}], self.layout)
        self.assertEqual(spots[0]["controls"], ["b1.0"])
        other = ReportLayout()
        other.buttons = {7: self.layout.buttons[1]}
        self.assertEqual(devicemap.spots_out(spots, other)[0]["controls"], [{"kind": "button", "number": 7}])
        # saving from a layout that lacks a control does not lose where it was
        other.buttons = {}
        self.assertEqual(devicemap.spots_in([], other, spots), spots)

    def test_only_sensible_spots(self):
        ok = {"x": 0, "y": 1, "controls": ["b1.0", "b1.0", "nope", "h3.0"], "name": "a\nb" + "c" * 99}
        out = devicemap.clean_spots([ok, {"x": 2, "y": 0, "controls": ["b1.1"]}, {"x": float("nan"), "y": 0, "controls": ["b1.1"]},
                                     {"x": .1, "y": .1, "controls": ["b1.0"]}, "x", None, {"x": 1}])
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["controls"], ["b1.0", "h3.0"])
        self.assertEqual(len(out[0]["name"]), 60)
        self.assertEqual(devicemap.clean_spots("x"), [])

    def test_keep_and_remove(self):
        maps = devicemap.Maps(self.tmp)
        self.assertEqual(maps.get("LEFT"), {"spots": [], "rev": 0})
        maps.save("LEFT", [{"x": .1, "y": .2, "controls": ["b1.0"]}], devicemap.photo_bytes(JPEG_URL))
        self.assertEqual(maps.photo("LEFT"), JPEG)
        self.assertTrue(maps.get("LEFT")["rev"])
        maps.save("LEFT", [])
        self.assertTrue(maps.get("LEFT")["rev"])              # the picture stays
        maps.remove("LEFT")
        self.assertEqual(maps.get("LEFT")["rev"], 0)
        for role in ("../x", "left", "", "A/B"):
            with self.assertRaises(ValueError):
                maps.get(role)
        for url in ("data:image/png;base64,AAAA", "data:image/jpeg;base64,AAAA", "x"):
            with self.assertRaises(ValueError):
                devicemap.photo_bytes(url)

    def write(self, **change):
        args = dict(vid=0x044F, pid=0xB10A, name="T.16000M", klass="stick", spots=[{"x": .5, "y": .5, "name": "Hat", "controls": ["h3.0"]}],
                    photo=JPEG, layout=self.layout, labels={"button.1": "trigger", "bad": "x"})
        return devicemap.write_file(os.path.join(self.tmp, "mine"), **{**args, **change})

    def test_shared_file(self):
        path = self.write()
        self.assertTrue(path.endswith(devicemap.EXT))
        got = devicemap.read_file(path)
        self.assertEqual((got["vid"], got["pid"], got["photo"]), (0x044F, 0xB10A, JPEG))
        self.assertEqual(got["labels"], {"button.1": "trigger"})
        self.assertEqual(got["spots"][0]["name"], "Hat")
        self.assertEqual(got["layout"].buttons, self.layout.buttons)

    def test_bad_files_are_refused(self):
        bad = os.path.join(self.tmp, "bad.bindstudio-device")
        with open(bad, "wb") as fh:
            fh.write(b"hello")
        with self.assertRaises(ValueError):
            devicemap.read_file(bad)
        with zipfile.ZipFile(self.write()) as z:
            about = json.loads(z.read("device.json"))
        far = json.loads(json.dumps(about["layout"]))
        far["axes"]["1"]["offset"] = 99999
        odd = json.loads(json.dumps(about["layout"]))
        odd["axes"]["1"]["surprise"] = 1
        for change in ({"layout": far}, {"layout": odd}, {"layout": None}, {"layout": []}, {"format": 2}, {"vid": "x"}):
            with zipfile.ZipFile(bad, "w") as z:
                z.writestr("device.json", json.dumps({**about, **change}))
            with self.assertRaises(ValueError, msg=str(change)[:40]):
                devicemap.read_file(bad)
        with zipfile.ZipFile(bad, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("device.json", " " * (devicemap.MAX_JSON + 5))
        with self.assertRaises(ValueError):
            devicemap.read_file(bad)


class TestApp(unittest.TestCase):
    """A controller nobody taught anything, from plugging in to sharing its map."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        cfg = os.path.join(self.tmp, "hosas.toml")
        with open(cfg, "w", encoding="utf-8") as fh:
            fh.write("[vjoy]\nbuttons = 32\n")
        hid = FakeHid((0x044F, 0xB10A, "", "T.16000M", SAID["t16000m"], [bytes(9)]), (0x044F, 0xB687, "s1", "TWCS Throttle", SAID["twcs"], []))
        layouts = os.path.join(self.tmp, "layouts")
        for patch in (mock.patch.dict(sys.modules, {"hid": hid}), mock.patch.object(app, "ROOT", self.tmp), mock.patch.object(app, "LAYOUT_DIR", layouts),
                      mock.patch.object(app, "LAYOUT_PATH", os.path.join(layouts, "velocityone.json")),
                      mock.patch.object(app, "PROFILES_DIR", os.path.join(self.tmp, "profiles"))):
            patch.start()
            self.addCleanup(patch.stop)
        self.api = app.Api(cfg)

    def test_plug_in_name_map_share(self):
        api = self.api
        rows = {d["title"]: d for d in api.devices_scan()["devices"]}
        self.assertEqual(rows["Thrustmaster TWCS Throttle"]["klass"], "throttle")
        st = api.device_add(rows["Thrustmaster T.16000M"]["key"], "RIGHT")
        self.assertTrue(st.get("ok"), st)
        self.assertEqual((st["layouts"]["RIGHT"]["auto"], st["layouts"]["RIGHT"]["buttons"], st["layouts"]["RIGHT"]["axis_numbers"]), (True, 16, [1, 2, 6, 7]))
        self.assertEqual(st["labels"]["RIGHT"]["button.1"], "primary trigger")
        self.assertEqual((st["caps"]["RIGHT"]["buttons"], st["caps"]["RIGHT"]["hats"]), (16, 1))
        self.assertEqual({d["role"] for d in api.devices()["devices"]}, {"RIGHT", None})     # found again, without a serial number

        self.assertIn("error", api.device_map_save("RIGHT", []))                             # no photo yet
        spot = {"x": .4, "y": .3, "name": "Trigger", "controls": [{"kind": "button", "number": 1}]}
        saved = api.device_map_save("RIGHT", [spot], JPEG_URL)
        self.assertEqual(saved["spots"], [spot])
        self.assertEqual(api.device_photo("RIGHT")["photo"], JPEG_URL)
        self.assertIn("error", api.device_map("NOPE"))

        out = os.path.join(self.tmp, "shared")
        with mock.patch.object(api, "_pick_save", return_value=out):
            path = api.device_map_export("RIGHT")["path"]
        api.device_map_remove("RIGHT")
        self.assertEqual(api.device_map("RIGHT")["spots"], [])
        with mock.patch.object(api, "_pick", return_value=path):
            self.assertEqual(api.device_map_import("RIGHT")["spots"], [spot])
            api.device_add(rows["Thrustmaster TWCS Throttle"]["key"], "THROTTLE")
            self.assertIn("different controller", api.device_map_import("THROTTLE")["error"])
        # it is all still there after a restart
        again = app.Api(api._config_path)
        self.assertTrue(again.state()["layouts"]["RIGHT"]["auto"])
        self.assertEqual(again.device_map("RIGHT")["spots"], [spot])

class TestNewUser(unittest.TestCase):
    """Setup in a folder that has only what the installer brings."""

    TWO = [(0x10F5, 0x7055, "A", "VelocityOne Flightstick"), (0x10F5, 0x7055, "B", "VelocityOne Flightstick")]

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        shutil.copytree(os.path.join(ROOT, "examples"), os.path.join(self.tmp, "examples"))
        self.at = lambda *p: os.path.join(self.tmp, *p)
        os.makedirs(self.at("layouts"))
        shutil.copy(os.path.join(ROOT, "bindstudio", "layouts", "velocityone.json"), self.at("layouts"))
        for name, value in {"ROOT": self.tmp, "LAYOUT_DIR": self.at("layouts"), "LAYOUT_PATH": self.at("layouts", "velocityone.json"), "PROFILES_DIR": self.at("profiles"),
                            "DEFAULT_PROFILE": self.at("examples", "HOSAS-EliteDangerous.xml"), "DEFAULT_BINDS": self.at("examples", "HOSAS.3.0.binds"),
                            "STARTER_DEVICES": self.at("examples", "devices.json")}.items():
            patch = mock.patch.object(app, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def set_up(self, found, roles, game):
        hid = FakeHid(*[(*f, SAID[{0x7055: "velocityone", 0xB10A: "t16000m", 0xB687: "twcs"}[f[1]]], []) for f in found])
        with mock.patch.dict(sys.modules, {"hid": hid}):
            api = app.Api()
            rows = {(d["pid"], d["serial"]): d["key"] for d in api.devices_scan()["devices"]}
            for f, role in zip(found, roles):
                self.assertTrue(api.device_add(rows[f[1], f[2]], role).get("ok"))
            have = next((p for p in api.state()["profiles"] if p["game"] == game), None)
            self.assertTrue((api.profile_select(have["name"]) if have else api.profile_new("Mine", game, True)).get("ok"))
            self.assertTrue(api.layout_fit().get("ok"))
        self.assertEqual({r.role for r in api._routes}, set(roles))
        self.assertTrue(all(r.number == r.vnumber and r.vdevice == api._cfg.vjoy_for_role(r.role) for r in api._routes))
        return api, sum(bool(r["functions"]) for r in api.bindings()["rows"])

    def test_two_sticks_get_the_starter_layout(self):
        api, bound = self.set_up(self.TWO, ["LEFT", "RIGHT"], "elite-dangerous")
        self.assertGreater(bound, 30)
        self.assertEqual((api._cfg.buttons_for(1), api._cfg.buttons_for(2), api._cfg.povs_for(1)), (32, 31, 1))
        before = open(api._profile_path, encoding="utf-8").read()
        api.layout_fit()                                                     # going through setup again changes nothing
        self.assertEqual(open(api._profile_path, encoding="utf-8").read(), before)
        self.assertTrue(api.profile_new("Empty", "elite-dangerous", False).get("ok"))
        self.assertEqual(sum(bool(r["functions"]) for r in api.bindings()["rows"]), 0)

    def test_one_stick(self):
        self.assertGreater(self.set_up(self.TWO[:1], ["RIGHT"], "elite-dangerous")[1], 10)

    def test_other_controllers_start_empty(self):
        found = [(0x044F, 0xB10A, "s", "T.16000M"), (0x044F, 0xB687, "t", "TWCS Throttle")]
        self.assertEqual(self.set_up(found, ["RIGHT", "THROTTLE"], "elite-dangerous")[1], 0)

    def test_every_virtual_controller_is_different(self):
        found = self.TWO + [(0x044F, 0xB687, "00000001", "TWCS Throttle"), (0x044F, 0xB10A, "00000001", "T.16000M")]
        api, _ = self.set_up(found, ["LEFT", "RIGHT", "THROTTLE", "DEVICE"], "elite-dangerous")
        self.assertEqual([api._cfg.buttons_for(n) for n in (1, 2, 3, 4)], [32, 31, 30, 29])     # Elite merges twins
        self.assertEqual(api._cfg.twins(), [])

    def test_a_game_without_a_file(self):
        self.set_up(self.TWO, ["LEFT", "RIGHT"], "star-citizen")


if __name__ == "__main__":
    unittest.main()
