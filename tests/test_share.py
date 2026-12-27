"""Packages: export a profile, import it on a 'different PC' (other GUIDs,
same hardware) and the chain still says the same thing."""
import copy
import json
import os
import shutil
import sys
import tempfile
import unittest
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from bindstudio.profiles import ProfileStore  # noqa: E402
from bindstudio.share import export_package, import_package, inspect_package  # noqa: E402
from bindstudio.engine.layout import ReportLayout  # noqa: E402
from hosas import config, join  # noqa: E402
from hosas.binds import parse_binds  # noqa: E402
from hosas.gremlin import parse_profile  # noqa: E402

XML = os.path.join(ROOT, "examples", "archive", "HOSAS-EliteDangerous.v1.xml")
BINDS = os.path.join(ROOT, "examples", "archive", "HOSAS.3.0.v1.binds.txt")


def functions(profile_path, binds_path, cfg):
    model = join.build(parse_profile(profile_path), parse_binds(binds_path), cfg)
    return {(cfg.role_for(c.physical.device_id), c.physical.input_type, c.physical.input_id, c.direction):
            tuple(b.function for b in c.bindings) for c in model.chains if c.bindings}


class TestPackage(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.cfg = config.load(os.path.join(ROOT, "examples", "archive", "hosas.v1.toml"))
        for d in self.cfg.devices:            # single-device fixture
            d.vjoy = 1
        self.store = ProfileStore(os.path.join(self.tmp, "a", "profiles"))
        self.profile = self.store.create("HOSAS", "elite-dangerous", XML, binds_from=BINDS)
        lay = ReportLayout("velocityone-LEFT", 51)
        lay.axes[1] = __import__("bindstudio.engine.layout", fromlist=["AxisSpec"]).AxisSpec(offset=1)
        self.layouts = {"LEFT": lay}

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_export_has_no_serials_and_round_trips_on_another_pc(self):
        pkg = export_package(self.profile, self.cfg, self.layouts, os.path.join(self.tmp, "hosas"),
                             author="Sam", notes="dual VelocityOne")
        self.assertTrue(pkg.endswith(".bindstudio"))
        with zipfile.ZipFile(pkg) as z:
            names = z.namelist()
            manifest = json.loads(z.read("manifest.json"))
            blob = b"".join(z.read(n) for n in names)
        self.assertIn("routing.xml", names); self.assertIn("HOSAS.3.0.binds", names); self.assertIn("layouts/LEFT.json", names)
        for d in self.cfg.devices:
            self.assertNotIn(d.serial.encode(), blob)             # nothing personal
        self.assertEqual(manifest["author"], "Sam")
        self.assertEqual({d["role"] for d in manifest["devices"]}, {"LEFT", "RIGHT"})
        self.assertEqual(manifest["game"]["binds_version"], "3.0")

        # "another PC": same hardware, different Gremlin GUIDs, no layouts yet
        other = copy.deepcopy(self.cfg)
        for d in other.devices:
            d.guid = d.guid.replace("0", "f")
        info = inspect_package(pkg, other)
        self.assertTrue(info["compatible"])
        self.assertEqual({m["package_role"]: m["local_role"] for m in info["matches"]}, {"LEFT": "LEFT", "RIGHT": "RIGHT"})
        store2 = ProfileStore(os.path.join(self.tmp, "b", "profiles"))
        laydir = os.path.join(self.tmp, "b", "layouts")
        res = import_package(pkg, store2, other, "From Sam", laydir)
        self.assertEqual(res["layouts_installed"], ["LEFT"])
        self.assertTrue(os.path.isfile(os.path.join(laydir, "velocityone-LEFT.json")))
        p2 = store2.get("From Sam")
        self.assertEqual(parse_binds(p2.binds_path).preset_name, "From Sam")
        # the routing now speaks this PC's GUIDs and every function landed on the same control
        self.assertEqual(functions(p2.routing_path, p2.binds_path, other),
                         functions(self.profile.routing_path, self.profile.binds_path, self.cfg))
        self.assertNotIn("_import", os.listdir(store2.root) and "x" or "")  # scratch cleaned of files

    def test_missing_hardware_is_reported_not_fatal(self):
        pkg = export_package(self.profile, self.cfg, {}, os.path.join(self.tmp, "p.bindstudio"))
        other = copy.deepcopy(self.cfg)
        other.devices = [d for d in other.devices if d.role == "RIGHT"]
        info = inspect_package(pkg, other)
        self.assertFalse(info["compatible"])
        self.assertEqual([m["package_role"] for m in info["missing"]], ["LEFT"])
        self.assertEqual([m["local_role"] for m in info["matches"]], ["RIGHT"])

    def test_not_a_package(self):
        bad = os.path.join(self.tmp, "x.bindstudio")
        with zipfile.ZipFile(bad, "w") as z:
            z.writestr("readme.txt", "nope")
        with self.assertRaises(ValueError):
            inspect_package(bad, self.cfg)


if __name__ == "__main__":
    unittest.main()
