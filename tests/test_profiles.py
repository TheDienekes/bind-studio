"""Profiles: one folder each, clone/rename keep Elite's PresetName == filename
stem, delete archives instead of destroying, deploy copies into the game
folder and reports sync state, routing-only profiles need no binds file."""

import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from bindstudio.profiles import ProfileError, ProfileStore, safe_name  # noqa: E402
from hosas.binds import parse_binds  # noqa: E402

XML = os.path.join(ROOT, "examples", "archive", "HOSAS-EliteDangerous.v1.xml")
BINDS = os.path.join(ROOT, "examples", "archive", "HOSAS.3.0.v1.binds.txt")


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.store = ProfileStore(os.path.join(self.tmp, "profiles"))
        self.game_dir = os.path.join(self.tmp, "Bindings")
        os.makedirs(self.game_dir)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def elite(self, name="HOSAS", **kw):
        kw.setdefault("deploy_to", self.game_dir)
        return self.store.create(name, "elite-dangerous", XML, binds_from=BINDS, **kw)


class TestCreate(Base):
    def test_first_profile_becomes_active_and_preset_matches_stem(self):
        p = self.elite()
        self.assertEqual(self.store.active().name, "HOSAS")
        self.assertTrue(os.path.isfile(p.routing_path))
        self.assertEqual(os.path.basename(p.binds_path), "HOSAS.3.0.binds")
        self.assertEqual(parse_binds(p.binds_path).preset_name, "HOSAS")
        self.assertEqual(p.preset, "HOSAS")

    def test_name_is_sanitised_and_unique(self):
        p = self.elite('My: "Combat" <setup>?')
        self.assertEqual(p.name, safe_name('My: "Combat" <setup>?'))
        self.assertNotIn(":", p.name)
        self.assertEqual(parse_binds(p.binds_path).preset_name, p.name)
        with self.assertRaises(ProfileError):
            self.elite(p.name.lower())

    def test_empty_binds_strips_every_vjoy_binding(self):
        p = self.elite("Fresh", keep_binds=False)
        binds = parse_binds(p.binds_path)
        self.assertEqual(len(binds.vjoy_bindings(("vjoy",))), 0)
        self.assertEqual(binds.preset_name, "Fresh")
        # the file is still a complete Elite file, not a stub
        self.assertGreater(len(binds.functions), 100)

    def test_routing_only_profile_has_no_binds(self):
        p = self.store.create("Star Citizen", "vjoy-only", XML)
        self.assertIsNone(p.binds_path)
        self.assertEqual(p.deploy_status()["code"], "n/a")
        with self.assertRaises(ProfileError):
            self.store.deploy(p.name)

    def test_elite_needs_a_binds_file_to_start_from(self):
        with self.assertRaises(ProfileError):
            self.store.create("X", "elite-dangerous", XML)


class TestCloneRenameDelete(Base):
    def test_clone_copies_and_renames_preset(self):
        self.elite()
        c = self.store.clone("HOSAS", "HOSAS combat")
        self.assertEqual(os.path.basename(c.binds_path), "HOSAS combat.3.0.binds")
        self.assertEqual(parse_binds(c.binds_path).preset_name, "HOSAS combat")
        self.assertEqual(c.deploy_to, self.game_dir)
        self.assertEqual({p.name for p in self.store.list()}, {"HOSAS", "HOSAS combat"})
        # the original is untouched
        self.assertEqual(parse_binds(self.store.get("HOSAS").binds_path).preset_name, "HOSAS")

    def test_rename_moves_folder_binds_and_preset_and_keeps_active(self):
        self.elite()
        p = self.store.rename("HOSAS", "Explorer")
        self.assertEqual(p.name, "Explorer")
        self.assertTrue(p.folder.endswith("Explorer"))
        self.assertEqual(sorted(os.listdir(p.folder)), ["Explorer.3.0.binds", "profile.json", "routing.xml"])
        self.assertEqual(parse_binds(p.binds_path).preset_name, "Explorer")
        self.assertEqual(self.store.active().name, "Explorer")
        with self.assertRaises(ProfileError):
            self.store.get("HOSAS")

    def test_delete_archives_and_refuses_the_last_one(self):
        self.elite()
        with self.assertRaises(ProfileError):
            self.store.delete("HOSAS")
        self.store.clone("HOSAS", "Other")
        dest = self.store.delete("HOSAS")
        self.assertTrue(os.path.isdir(dest))
        self.assertTrue(dest.startswith(self.store.archive_dir))
        self.assertTrue(os.path.isfile(os.path.join(dest, "HOSAS.3.0.binds")))
        self.assertEqual([p.name for p in self.store.list()], ["Other"])
        self.assertEqual(self.store.active().name, "Other")


class TestDeploy(Base):
    def test_deploy_copies_backs_up_and_reports_sync(self):
        p = self.elite()
        self.assertEqual(p.deploy_status()["code"], "missing")
        res = self.store.deploy("HOSAS")
        self.assertEqual(res["target"], os.path.join(self.game_dir, "HOSAS.3.0.binds"))
        self.assertIsNone(res["backup"])
        self.assertEqual(self.store.get("HOSAS").deploy_status()["code"], "synced")
        # game copy drifts (Elite rewrote it) -> stale; deploying again backs it up
        with open(res["target"], "ab") as fh:
            fh.write(b"\r\n")
        self.assertEqual(self.store.get("HOSAS").deploy_status()["code"], "stale")
        res2 = self.store.deploy("HOSAS")
        self.assertTrue(res2["backup"] and os.path.isfile(res2["backup"]))
        self.assertEqual(self.store.get("HOSAS").deploy_status()["code"], "synced")

    def test_pull_brings_the_games_edits_back(self):
        p = self.elite()
        self.store.deploy("HOSAS")
        self.assertFalse(self.store.pull("HOSAS")["changed"])          # identical: no-op
        target = p.deployed_path()
        text = open(target, encoding="utf-8", newline="").read().replace(
            '<Primary Device="vJoy" Key="Joy_1" />', '<Primary Device="vJoy" Key="Joy_31" />', 1)
        open(target, "w", encoding="utf-8", newline="").write(text)
        self.assertEqual(self.store.get("HOSAS").deploy_status()["code"], "stale")
        res = self.store.pull("HOSAS")
        self.assertTrue(res["changed"] and os.path.isfile(res["backup"]))
        self.assertEqual(self.store.get("HOSAS").deploy_status()["code"], "synced")
        self.assertIn("Joy_31", open(self.store.get("HOSAS").binds_path, encoding="utf-8").read())

    def test_missing_game_folder(self):
        p = self.elite(deploy_to=os.path.join(self.tmp, "nope"))
        self.assertEqual(p.deploy_status()["code"], "no-folder")
        self.store.set_paths("HOSAS", deploy_to=self.game_dir)
        self.assertEqual(self.store.get("HOSAS").deploy_status()["code"], "missing")


class TestPaths(Base):
    def test_files_outside_the_folder_stay_absolute_inside_go_relative(self):
        p = self.elite()
        self.store.set_paths("HOSAS", routing=XML)
        self.assertEqual(self.store.get("HOSAS").routing_path, os.path.abspath(XML))
        inside = os.path.join(p.folder, "routing.xml")
        self.store.set_paths("HOSAS", routing=inside)
        self.assertEqual(self.store.get("HOSAS").routing, "routing.xml")

    def test_summary_is_json_shaped(self):
        import json
        p = self.elite()
        json.dumps(p.summary())
        self.assertEqual(p.summary()["game_label"], "Elite Dangerous")


if __name__ == "__main__":
    unittest.main()


class TestConfigEditors(unittest.TestCase):
    """hosas.toml line-level editors keep comments and are idempotent."""

    def test_per_stick_and_elite_index(self):
        from hosas import config
        src = os.path.join(ROOT, "examples", "archive", "hosas.v1.toml")     # frozen single-device fixture
        with tempfile.TemporaryDirectory() as tmp:
            p = os.path.join(tmp, "hosas.toml")
            shutil.copy(src, p)
            # a different mapping first, so the edit is observable whatever the file says today
            self.assertGreater(config.set_vjoy_per_stick(p, {"RIGHT": 2, "LEFT": 1}, povs_per_device={2: 1}, buttons=31), 0)
            self.assertGreater(config.set_vjoy_per_stick(p, {"RIGHT": 1, "LEFT": 2}, povs_per_device={2: 1}, buttons=32), 0)
            self.assertEqual(config.set_vjoy_per_stick(p, {"RIGHT": 1, "LEFT": 2}, povs_per_device={2: 1}, buttons=32), 0)
            self.assertGreater(config.set_vjoy_per_stick(p, {"RIGHT": 1, "LEFT": 2}, buttons_per_device={2: 31}), 0)
            self.assertEqual(config.set_vjoy_per_stick(p, {"RIGHT": 1, "LEFT": 2}, buttons_per_device={2: 31}), 0)
            c = config.load(p)
            self.assertEqual(c.buttons_for(2), 31)
            self.assertEqual(c.twins(), [])
            self.assertEqual(c.vjoy_ids(), [1, 2])
            self.assertEqual(c.vjoy_for_role("LEFT"), 2)
            self.assertEqual(c.povs_for(2), 1)
            self.assertEqual(c.povs_for(1), c.vjoy_povs)
            self.assertEqual(c.vjoy_buttons, 32)
            self.assertEqual(c.roles_for_vjoy(2), ["LEFT"])
            config.set_elite_index(p, {1: 1, 2: 0})
            config.set_elite_index(p, {1: 1, 2: 0})
            c = config.load(p)
            self.assertEqual(c.elite_index_for(1), 1)
            self.assertEqual(c.vjoy_for_elite_index(0), 2)
            text = open(p, encoding="utf-8").read()
            self.assertEqual(text.count("[vjoy.elite_index]"), 1)
            self.assertEqual(text.count("[vjoy.povs_per_device]"), 1)
            self.assertIn("# HOSAS tool metadata.", text)       # comments survive
            self.assertIn("USB serial, confirmed", text)


class TestVJoySetup(unittest.TestCase):
    def test_commands(self):
        from hosas import config
        from bindstudio.vjoysetup import commands, run_setup
        src = os.path.join(ROOT, "examples", "archive", "hosas.v1.toml")
        with tempfile.TemporaryDirectory() as tmp:
            p = os.path.join(tmp, "hosas.toml")
            shutil.copy(src, p)
            config.set_vjoy_per_stick(p, {"RIGHT": 1, "LEFT": 2}, povs_per_device={2: 1}, buttons=32)
            c = config.load(p)
        cmds = commands(c, "vJoyConfig.exe")
        self.assertEqual(cmds, ['"vJoyConfig.exe" 1 -f -a x y z rx ry rz sl0 sl1 -b 32 -p 2',
                                '"vJoyConfig.exe" 2 -f -a x y z rx ry rz sl0 sl1 -b 32 -p 1'])
        self.assertTrue(run_setup(c, dry_run=True)["dry_run"])


class TestHidHide(unittest.TestCase):
    """The HidHide automation only ever ADDS: our exe, our sticks, cloak on."""

    LEFT = r"HID\VID_10F5&PID_7055&MI_00\8&1A2B3C&0&0000"
    GONE = r"HID\VID_10F5&PID_7055&MI_00\8&DEAD&0&0000"
    PAD = r"HID\VID_045E&PID_02FD\7&ABC&0&0000"

    def gaming(self):
        import json
        return json.dumps([
            {"friendlyName": "VelocityOne Flightstick", "devices": [
                {"present": True, "gamingDevice": True, "deviceInstancePath": self.LEFT},
                {"present": False, "gamingDevice": True, "deviceInstancePath": self.GONE}]},
            {"friendlyName": "vJoy Device", "devices": [
                {"present": True, "gamingDevice": True, "deviceInstancePath": r"HID\HIDCLASS&COL01\1&2D595CF&1&0000"}]},
            {"friendlyName": "Xbox pad", "devices": [
                {"present": True, "gamingDevice": True, "deviceInstancePath": self.PAD}]},
        ])

    def test_instance_paths_pick_only_our_models_that_are_present(self):
        from bindstudio import hidhide
        self.assertEqual(hidhide.instance_paths_for(self.gaming(), [(0x10F5, 0x7055)]), [self.LEFT])
        self.assertEqual(hidhide.instance_paths_for("not json at all", [(0x10F5, 0x7055)]), [])
        # text fallback when the JSON shape is unknown
        raw = f'blah "{self.LEFT}" blah "{self.PAD}"'
        self.assertEqual(hidhide.instance_paths_for(raw, [(0x10F5, 0x7055)]), [self.LEFT])

    def fake_cli(self, hidden, apps, cloak="on", inv="off"):
        """What HidHide 1.5 really prints: each entry as the command that makes it."""
        says = {"--dev-gaming": self.gaming(), "--cloak-state": f"--cloak-{cloak}\r\n", "--inv-state": f"--inv-{inv}\r\n",
                "--dev-list": "".join(f'--dev-hide "{d}"\r\n' for d in hidden), "--app-list": "".join(f'--app-reg "{a}"\r\n' for a in apps)}
        return lambda _cli, *args, **_kw: says[args[0]]

    def test_reads_back_what_hidhide_lists(self):
        from types import SimpleNamespace as Cfg
        from unittest import mock
        from bindstudio import hidhide
        me, cfg = r"C:\Program Files\Bind Studio\BindStudio.exe", Cfg(devices=[Cfg(vid=0x10F5, pid=0x7055)])

        def look(*a, **k):
            with mock.patch.object(hidhide, "_run", self.fake_cli(*a, **k)), mock.patch.object(hidhide.sys, "platform", "win32"), \
                    mock.patch.object(hidhide, "this_process_image", return_value=me):
                return hidhide.status(cfg, "HidHideCLI.exe")
        good = look([self.LEFT.lower()], [me])
        self.assertTrue(good["all_hidden"] and good["app_listed"] and good["cloak"], good)
        self.assertEqual(good["hidden"], [self.LEFT.lower()])
        bad = look([self.PAD], [me + ".old"], cloak="off")
        self.assertEqual(bad["to_hide"], [self.LEFT])
        self.assertFalse(bad["all_hidden"] or bad["app_listed"] or bad["cloak"])
        self.assertEqual(look([], [r"C:\Games\StarCitizen.exe"], inv="on")["blocked"], [r"C:\Games\StarCitizen.exe"])
        self.assertEqual(hidhide.listed(f"{self.LEFT}\n\n--cloak-on\n"), [self.LEFT])       # a bare list reads the same

    def test_letting_the_app_see_devices_hides_nothing(self):
        from bindstudio import hidhide
        cmds = hidhide.commands("cli.exe", r"C:\\BindStudio.exe", [], cloak=False)
        self.assertEqual(len(cmds), 1)
        self.assertIn("--app-reg", cmds[0])

    def test_commands_are_add_only(self):
        from bindstudio import hidhide
        cmds = hidhide.commands(r"C:\HH\HidHideCLI.exe", r"C:\BindStudio\BindStudio.exe", [self.LEFT])
        self.assertEqual(cmds, [
            r'"C:\HH\HidHideCLI.exe" --app-reg "C:\BindStudio\BindStudio.exe"',
            f'"C:\\HH\\HidHideCLI.exe" --dev-hide "{self.LEFT}"',
            r'"C:\HH\HidHideCLI.exe" --cloak-on'])
        self.assertFalse(any("clean" in c or "unreg" in c or "unhide" in c for c in cmds))
        # inverse mode: the list is the BLOCK list - never add ourselves, remove ourselves if present
        inv = hidhide.commands(r"C:\HH\HidHideCLI.exe", r"C:\BindStudio\BindStudio.exe", [self.LEFT], inverse=True)
        self.assertFalse(any("--app-reg" in c for c in inv))
        self.assertEqual(len(inv), 2)
        inv2 = hidhide.commands(r"C:\HH\HidHideCLI.exe", r"C:\BindStudio\BindStudio.exe", [self.LEFT], inverse=True, self_listed=True)
        self.assertEqual(inv2[0], r'"C:\HH\HidHideCLI.exe" --app-unreg "C:\BindStudio\BindStudio.exe"')

    def test_models_never_include_vjoy_and_dry_run_is_safe(self):
        from bindstudio import hidhide
        from hosas import config
        c = config.load(os.path.join(ROOT, "examples", "archive", "hosas.v1.toml"))
        self.assertEqual(hidhide.models_to_hide(c), [(0x10F5, 0x7055)])
        res = hidhide.run_setup(c, dry_run=True)
        self.assertTrue(res["dry_run"] and res["commands"][0].startswith('"'))
