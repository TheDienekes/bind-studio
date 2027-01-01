"""Xbox controllers through XInput, and controllers that are ignored or removed."""
import unittest
from unittest import mock

from bindstudio import hidhide
from bindstudio.engine import xinput
from bindstudio.engine.descriptor import layout_from
from bindstudio.engine.hid_reader import Stick, Watcher, enumerate_controllers
from hosas import config
from test_any_device import FakeHid, SAID
from test_robust import VELOCITY, Base

XBOX = (0x045E, 0x02FF)
REST = (0, 0, 0, 0, 0, 0, 0)
PATH = rb"\\?\HID#VID_045E&PID_02FF&IG_00#8&176c2fd7&0&0000#{4d1e55b2-f16f-11cf-88cb-001111000030}"


class XboxHid(FakeHid):
    """An Xbox controller next to the others. Its HID side never says anything, as on Windows."""

    def enumerate(self, vid=0, pid=0):
        mine = {"vendor_id": XBOX[0], "product_id": XBOX[1], "serial_number": "X1", "product_string": "Controller (Xbox One For Windows)",
                "manufacturer_string": "Microsoft", "usage_page": 1, "usage": 5, "path": PATH}
        return super().enumerate(vid, pid) + ([mine] if vid in (0, XBOX[0]) and pid in (0, XBOX[1]) else [])


class WithXbox(Base):
    def setUp(self):
        super().setUp()
        self.slots = {0: [1, REST]}
        hid = XboxHid(*self.hid.found)
        for p in (mock.patch.dict("sys.modules", {"hid": hid}),
                  mock.patch.object(xinput, "read", lambda s: tuple(self.slots[s]) if s in self.slots else None)):
            p.start()
            self.addCleanup(p.stop)

    def press(self, *state):
        self.slots[0] = [self.slots[0][0] + 1, state]


class TestXInput(WithXbox):
    def test_report_is_what_the_descriptor_says(self):
        self.assertEqual(xinput.DESCRIPTOR, SAID["xbox"])
        layout = layout_from(xinput.DESCRIPTOR)
        see = lambda *s: layout.decode(b"\0" + xinput.report(*s))
        rest = see(*REST)
        self.assertGreaterEqual(len(xinput.report(*REST)) + 1, layout.report_len)
        self.assertFalse(any(rest.buttons.values()))
        self.assertIsNone(rest.hats[1])
        for n in range(1, 6):
            self.assertAlmostEqual(rest.axes[n], 0, places=3)
        self.assertEqual([n for n, on in see(0x1000 | 0x0080, 0, 0, 0, 0, 0, 0).buttons.items() if on], [1, 10])
        self.assertEqual([see(b, 0, 0, 0, 0, 0, 0).hats[1] for b in (1, 9, 8, 10, 2, 6, 4, 5)], list(range(8)))
        up = see(0, 255, 0, 32767, 32767, -32768, -32768)
        self.assertEqual([round(up.axes[n]) for n in (1, 2, 3, 4, 5)], [1, -1, 1, -1, 1])

    def test_stick_reads_it_and_notices_unplugging(self):
        stick = Stick("X1", *XBOX).open()
        stick.latest()
        self.press(0x1000, 0, 0, 0, 0, 0, 0)
        self.assertTrue(layout_from(stick.descriptor).decode(stick.latest()).buttons[1])
        self.assertEqual(stick.reports, 2)
        stick.latest()
        self.assertEqual(stick.reports, 2)                    # nothing new, nothing counted
        self.slots.clear()
        stick.latest()
        self.assertFalse(stick.connected)

    def test_watcher_sees_a_press(self):
        w = Watcher().open(c for c in enumerate_controllers() if c["xinput"])
        self.assertEqual(w.poll(), [])
        self.press(0x1000, 0, 0, 0, 0, 0, 0)
        self.assertEqual(w.poll(), ["045e:02ff:X1"])


class TestIgnore(WithXbox):
    def row(self, api, part="045e"):
        return next(d for d in api.devices()["devices"] if d["key"].startswith(part))

    def test_xbox_is_ignored_until_someone_wants_it(self):
        api, _ = self.start()
        api.devices_scan()
        self.assertTrue(self.row(api)["ignored"])
        self.assertFalse(self.row(api, "10f5")["ignored"])
        self.assertEqual(api.devices_watch(True)["watching"], 2)
        api.device_ignore(self.row(api)["key"], False)
        self.assertEqual(api.devices_watch(True)["watching"], 3)
        api.devices_watch(False)
        again, _ = self.start()                               # it is remembered
        self.assertFalse(self.row(again)["ignored"])
        again.devices_ignore_xbox(True)
        self.assertTrue(self.row(again)["ignored"])
        again.devices_ignore_xbox(False)
        third, _ = self.start()
        self.assertFalse(self.row(third)["ignored"])

    def test_still_plugged_in_after_naming_another(self):
        api, _ = self.start()
        rows = [d for d in api.devices_scan()["devices"] if d["klass"] == "stick"]
        api.device_add(rows[0]["key"], "LEFT")
        self.assertTrue(all(d["present"] for d in api.devices()["devices"]))

    def test_a_named_one_is_not_ignored(self):
        api, _ = self.start()
        api.devices_scan()
        key = self.row(api)["key"]
        self.assertTrue(api.device_add(key, "PAD").get("ok"))
        self.assertFalse(self.row(api)["ignored"])
        self.assertIn("error", api.device_ignore(key, True))
        self.assertEqual(api.state()["layouts"]["PAD"]["axes"], 5)


class TestRemove(WithXbox):
    def setUp(self):
        super().setUp()
        self.set_up()
        self.api, _ = self.start()
        self.api.devices_scan()

    def routes(self, role):
        return [(r.kind, r.number, r.vkind, r.vnumber, r.vdevice) for r in self.api._routes if r.role == role]

    def test_remove_and_bring_back(self):
        api, was = self.api, self.routes("LEFT")
        self.assertTrue(was)
        api.toggle(True)
        r = api.device_remove("LEFT")
        self.assertTrue(r.get("ok"), r.get("error"))
        self.assertEqual(r["roles"], ["RIGHT"])
        self.assertTrue(r["enabled"])                         # the other one goes on
        self.assertEqual(self.routes("LEFT"), [])
        self.assertTrue(next(d for d in api.devices()["devices"] if d["key"] == r["key"])["ignored"])
        self.assertTrue(api.fill_vjoy().get("ok"))            # changing the layout meanwhile keeps its part
        self.assertTrue(api.device_add(r["key"], "LEFT").get("ok"))
        self.assertEqual(self.routes("LEFT"), was)
        self.assertEqual(sorted(d.role for d in config.load(self.at("hosas.toml")).devices), ["LEFT", "RIGHT"])

    def test_another_one_takes_the_job(self):
        api, was = self.api, self.routes("LEFT")
        api.device_remove("LEFT")
        r = api.device_add("045e:02ff:X1", "LEFT")
        self.assertTrue(r.get("ok"), r.get("error"))
        self.assertEqual(self.routes("LEFT"), was)
        cfg = config.load(self.at("hosas.toml"))
        self.assertEqual((len(cfg.devices), cfg.removed), (2, []))
        self.assertEqual(api.state()["layouts"]["LEFT"]["axes"], 5)

    def test_remove_all(self):
        for role in ("LEFT", "RIGHT"):
            self.assertTrue(self.api.device_remove(role).get("ok"))
        self.assertEqual(self.api.state()["roles"], [])
        self.assertIn("error", self.api.device_remove("LEFT"))
        again, first = self.start()
        self.assertEqual((first["roles"], first["notices"]), ([], []))


class TestShowToGames(unittest.TestCase):
    A, B = r"HID\VID_10F5&PID_7055&MI_00\8&20f3703e&0&0000", r"HID\VID_10F5&PID_7055&MI_00\8&2f37bc80&0&0000"

    def test_only_this_one(self):
        path = "\\\\?\\" + self.A.lower().replace("\\", "#") + "#{4d1e55b2}"
        dev = {"key": "k", "vid": 0x10F5, "pid": 0x7055, "path": path.encode()}
        self.assertEqual(hidhide.hidden_paths(dev, [self.A, self.B], [VELOCITY]), [self.A])
        self.assertEqual(hidhide._without([self.A, self.B], [dev]), [self.B])
        away = {**dev, "path": None}
        self.assertEqual(hidhide.hidden_paths(away, [self.A, self.B], [VELOCITY]), [])      # its twin is in use
        self.assertEqual(hidhide.hidden_paths(away, [self.A, self.B], []), [self.A, self.B])

    def test_unhide_runs_one_command_per_entry(self):
        on_list, ran = [self.A, self.B], []

        def elevated(cmds):
            ran.extend(cmds)
            on_list.remove(self.A)
        dev = {"vid": 0x10F5, "pid": 0x7055, "path": "\\\\?\\" + self.A.replace("\\", "#") + "#{x}"}
        with mock.patch.object(hidhide, "find_cli", return_value="cli.exe"), mock.patch.object(hidhide, "_run_elevated", elevated), \
                mock.patch.object(hidhide, "_run", lambda *_a: "\n".join(f'--dev-hide "{p}"' for p in on_list)):
            self.assertEqual(hidhide.unhide(config.Config(), dev), 1)
        self.assertEqual(ran, [f'"cli.exe" --dev-unhide "{self.A}"'])


if __name__ == "__main__":
    unittest.main()
