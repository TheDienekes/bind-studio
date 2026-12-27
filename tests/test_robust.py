"""Damaged files, controllers pulled out, and pairs without serial numbers."""
import os
import shutil
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from bindstudio import app
from bindstudio.engine import hid_reader, vjoy_out
from bindstudio.engine.layout import AxisSpec, ButtonSpec, ReportLayout
from bindstudio.engine.router import Route, Router
from bindstudio.profiles import safe_name
from hosas.files import replacing
from test_any_device import FakeHid, SAID

VELOCITY = (0x10F5, 0x7055)
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class Base(unittest.TestCase):
    """The app in a data folder of its own, with two sticks that don't exist."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        shutil.copytree(os.path.join(REPO, "examples"), self.at("examples"))
        os.makedirs(self.at("bindstudio", "layouts"))
        shutil.copy(os.path.join(REPO, "bindstudio", "layouts", "velocityone.json"), self.at("bindstudio", "layouts"))
        self.hid = FakeHid(*[(*VELOCITY, s, "VelocityOne Flightstick", SAID["velocityone"], []) for s in ("SER-A", "SER-B")])
        for p in [mock.patch.dict(sys.modules, {"hid": self.hid}), mock.patch.object(app, "VJoy", vjoy_out.FakeVJoy)] + [
                mock.patch.object(app, name, self.at(*where)) for name, where in {
                    "ROOT": (), "LAYOUT_DIR": ("bindstudio", "layouts"), "PROFILES_DIR": ("profiles",),
                    "LAYOUT_PATH": ("bindstudio", "layouts", "velocityone.json"),
                    "DEFAULT_PROFILE": ("examples", "HOSAS-EliteDangerous.xml"),
                    "DEFAULT_BINDS": ("examples", "HOSAS.3.0.binds"),
                    "STARTER_DEVICES": ("examples", "devices.json")}.items()]:
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.object(app, "layout_path_for", lambda role: self.at("bindstudio", "layouts", f"velocityone-{role}.json"))
        p.start()
        self.addCleanup(p.stop)

    def at(self, *parts):
        return os.path.join(self.tmp, *parts)

    def start(self):
        api = app.Api()
        self.addCleanup(api.shutdown)
        return api, api.boot()

    def set_up(self):
        api, _ = self.start()
        for row, role in zip(api.devices_scan()["devices"], ("LEFT", "RIGHT")):
            self.assertTrue(api.device_add(row["key"], role).get("ok"))
        self.assertTrue(api.layout_fit().get("ok"))
        api.shutdown()
        return api

    def damage(self, *parts, data=b"\x00{{{"):
        with open(self.at(*parts), "wb") as fh:
            fh.write(data)


class TestDamagedFiles(Base):
    def test_settings_come_back_from_the_last_good_copy(self):
        self.set_up()
        for data in (b"", b"\x00{{{", b"[[devices]\nrole="):
            self.damage("hosas.toml", data=data)
            _, first = self.start()
            self.assertEqual(first["roles"], ["LEFT", "RIGHT"])
            self.assertIn("last good start", first["notices"][0])
        self.assertTrue([f for f in os.listdir(self.tmp) if ".broken-" in f])

    def test_without_a_copy_it_still_opens(self):
        self.damage("hosas.toml")
        _, first = self.start()
        self.assertEqual((first["roles"], len(first["notices"])), ([], 1))

    def test_a_taught_controller(self):
        self.set_up()
        self.damage("bindstudio", "layouts", "velocityone.json")
        api, first = self.start()
        self.assertNotIn("error", {k: v for k, v in first.items() if v})
        self.assertTrue(first["layouts"]["LEFT"]["buttons"])           # read from the controller again
        self.assertEqual(len(first["notices"]), 1)

    def test_the_layout(self):
        self.set_up()
        folder = os.path.join("profiles", os.listdir(self.at("profiles"))[0])
        folder = next(os.path.join("profiles", d) for d in os.listdir(self.at("profiles")) if os.path.isdir(self.at("profiles", d)))
        routes = len(self.start()[0]._routes)
        for name in ("profile.json", "routing.xml"):
            self.damage(folder, name)
            api, first = self.start()
            self.assertEqual(len(first["notices"]), 1, name)
            self.assertTrue(first["profile_info"])
            self.assertTrue(api._router)
        shutil.rmtree(self.at(folder, "archive"))                      # no earlier version: starts from the standard one
        self.damage(folder, "routing.xml", data=b"")
        api, first = self.start()
        self.assertEqual(len(api._routes), routes)
        self.assertEqual({r.role for r in api._routes}, {"LEFT", "RIGHT"})

    def test_the_games_bindings(self):
        api = self.set_up()
        path = api._binds_path
        with open(path, "rb") as fh:
            good = fh.read()
        archive = os.path.join(os.path.dirname(path), "archive")
        os.makedirs(archive, exist_ok=True)
        shutil.copy(path, os.path.join(archive, os.path.basename(path) + ".99990101-000000.bak"))
        with open(path, "wb") as fh:
            fh.write(b"<Root")
        api, first = self.start()
        self.assertIn("bindings", first["notices"][0])
        self.assertNotIn("error", api.bindings())
        with open(path, "rb") as fh:
            self.assertEqual(fh.read(), good)

    def test_a_damaged_game_file_is_not_taken_over(self):
        self.set_up()
        api, _ = self.start()
        game = self.at("game")
        os.makedirs(game)
        api._use(api._store.set_paths(api._profile.name, deploy_to=game))
        self.assertTrue(api.profile_deploy().get("ok"))
        with open(api._profile.deployed_path(), "wb") as fh:
            fh.write(b"<Root")
        self.assertIn("yours was kept", api.profile_pull()["error"])
        self.assertNotIn("error", api.bindings())

    def test_a_failed_write_keeps_the_old_file(self):
        path = self.at("x.txt")
        with open(path, "w") as fh:
            fh.write("old")
        with self.assertRaises(RuntimeError):
            with replacing(path) as fh:
                fh.write("ne")
                raise RuntimeError
        with open(path) as fh:
            self.assertEqual(fh.read(), "old")
        self.assertFalse([f for f in os.listdir(self.tmp) if f.endswith(".tmp")])


class TestUnplugged(unittest.TestCase):
    def test_nothing_stays_pressed_and_it_comes_back(self):
        layout = ReportLayout("x")
        layout.axes[1] = AxisSpec(offset=1, size=1, lo=0, hi=255)
        layout.buttons[1] = ButtonSpec(byte=2, bit=0)
        hid = FakeHid((1, 2, "S", "Stick", b"", []))
        with mock.patch.dict(sys.modules, {"hid": hid}):
            stick = hid_reader.Stick("S", 1, 2).open()
            stick._pad = False
            queue = [[1, 255, 1]]

            def read(_n):
                if queue is None:
                    raise OSError("read error")
                return queue.pop(0) if queue else []
            stick._dev.read = read
            out = vjoy_out.FakeVJoy(1)
            router = Router({"A": stick}, {"A": layout}, {1: out}, [Route("A", "axis", 1, "axis", 1), Route("A", "button", 1, "button", 1)])
            router.toggle(True)
            router.step()
            self.assertEqual((router.vjoy_outs[1]["axes"][1], router.vjoy_outs[1]["buttons"][1]), (1.0, True))
            queue = None
            router.step()
            self.assertFalse(router.state["A"].connected)
            self.assertEqual((router.vjoy_outs[1]["axes"][1], router.vjoy_outs[1]["buttons"][1]), (0.0, False))
            router.start()
            self.addCleanup(router.stop)
            end = time.time() + 6
            while not router.state["A"].connected and time.time() < end:
                time.sleep(.05)
            self.assertTrue(router.state["A"].connected)
            self.assertTrue(router.enabled)


class TestPairs(Base):
    def paths(self, *sockets):
        self.hid.found = [(1, 2, "", "Pad", b"", []) for _ in sockets]
        plain = FakeHid.enumerate
        names = [rf"\\?\HID#VID_0001&PID_0002{part}#{socket}#{{guid}}".encode() for part, socket in sockets]
        self.hid.enumerate = lambda *a: [{**d, "path": names[int(d["path"])]} for d in plain(self.hid, *a)]

    def test_two_without_a_serial_number_are_two(self):
        self.paths(("", "7&aaa&0&0000"), ("", "7&bbb&0&0000"))
        both = hid_reader.enumerate_controllers()
        self.assertEqual(len({c["serial"] for c in both}), 2)
        first = both[0]
        # the other one is pulled out: this one is still the same controller
        self.paths(("", "7&aaa&0&0000"))
        known = {(1, 2, c["serial"]) for c in both}
        self.assertIn(hid_reader.enumerate_controllers(known)[0]["serial"], {c["serial"] for c in both})
        self.assertEqual(hid_reader.enumerate_controllers()[0]["serial"], "")
        self.assertTrue(first["path"])

    def test_one_with_several_parts_is_one(self):
        self.paths(("&MI_00", "7&aaa&0&0000"), ("&MI_01", "7&ccc&0&0000"))
        self.assertEqual([c["serial"] for c in hid_reader.enumerate_controllers()], [""])


class TestSmallThings(Base):
    def test_names_windows_keeps_for_itself(self):
        self.assertEqual([safe_name(n) for n in ("CON", "nul.x", "Console", "x" * 79 + " y")], ["Layout CON", "Layout nul.x", "Console", "x" * 79])

    def test_a_button_box_can_run(self):
        api = self.set_up()
        api, _ = self.start()
        for lay in api._layouts.values():
            lay.axes.clear()
        self.assertTrue(api.toggle(True)["enabled"])

    def test_administrator_commands_survive_cmd(self):
        from bindstudio import elevate
        ps = elevate.script(['"C:\\a b\\x.exe" 1', '"C:\\a b\\x.exe" --it "C:\\it\'s.exe"'])
        self.assertIn("""'/s /c ""C:\\a b\\x.exe" 1 & "C:\\a b\\x.exe" --it "C:\\it''s.exe""'""", ps)

    def test_the_engine_says_why_it_is_off(self):
        api, _ = self.start()
        self.assertIn("No controller has been named", api.toggle(True)["error"])


if __name__ == "__main__":
    unittest.main()
