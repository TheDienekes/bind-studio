"""The overlay: names out of Star Citizen's file, settings that stay valid, the
layout both the overlay window and the 3D view draw from, names typed by hand,
and bringing data over from an older copy."""

import json
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from bindstudio import overlay, starcitizen  # noqa: E402
from bindstudio.bringover import bring_over  # noqa: E402

ACTIONMAPS = """<ActionMaps><ActionProfiles version="1" profileName="default">
 <options type="keyboard" instance="1" Product="Keyboard"/>
 <options type="joystick" instance="1" Product=" vJoy Device    {X}"/>
 <options type="joystick" instance="2" Product=" vJoy Device    {X}"/>
 <actionmap name="spaceship_movement">
  <action name="v_afterburner"><rebind input="js2_button13"/></action>
  <action name="v_made_up_thing"><rebind input="js1_hat1_up"/></action>
  <action name="v_yaw"><rebind input="js1_ "/></action>
  <action name="v_pitch"><rebind input="js1_y"/></action>
  <action name="v_roll"><rebind input="kb1_q"/></action>
 </actionmap></ActionProfiles></ActionMaps>"""


def row(role, kind, number, device, target=None, direction=None, labels=()):
    return {"role": role, "kind": kind, "number": number, "device": device, "target": target or number, "direction": direction,
            "label": f"{kind} {number}", "function_labels": list(labels)}


class Folder(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def write(self, name, text):
        path = os.path.join(self.tmp, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
        return path


class TestStarCitizen(Folder):
    def test_reads_names_per_virtual_controller(self):
        got = starcitizen.read(self.write("actionmaps.xml", ACTIONMAPS), [1, 2])
        self.assertEqual(got[2]["button13"]["main"], [starcitizen.friendly("v_afterburner")])
        self.assertEqual(got[1]["hat1_up"]["main"], ["Made up thing"])
        self.assertEqual(got[1]["y"]["main"], [starcitizen.friendly("v_pitch")])

    def test_order_follows_the_vjoy_numbers_in_use(self):
        got = starcitizen.read(self.write("actionmaps.xml", ACTIONMAPS), [5, 3])
        self.assertIn("y", got[3])
        self.assertIn("button13", got[5])

    def test_finds_the_install_the_launcher_started_last(self):
        log = self.write("log.log", '"Launching Star Citizen LIVE from (C:\\\\A\\\\LIVE)"\n"Launching Star Citizen PTU from (D:\\\\B\\\\PTU)"\n')
        self.assertEqual(starcitizen._from_launcher_log(log), ["D:\\B\\PTU", "C:\\A\\LIVE"])


class TestSettings(Folder):
    def test_nonsense_is_ignored_and_numbers_stay_in_range(self):
        s = overlay.clean_settings({"opacity": 7, "scale": "wide", "lit": "red", "arrange": "diagonal", "on": 1, "bogus": 1, "text": "#ABCDEF"})
        self.assertEqual(s["opacity"], 1)
        self.assertEqual((s["scale"], s["lit"], s["arrange"]), tuple(overlay.DEFAULTS[k] for k in ("scale", "lit", "arrange")))
        self.assertIs(s["on"], True)
        self.assertNotIn("bogus", s)
        self.assertEqual(s["text"], "#abcdef")

    def test_every_command_gets_a_new_number(self):
        o = overlay.Overlay(self.tmp, lambda s: {"panels": []})
        o.command("spot", "top-left")
        first = o.settings["cmd"]["id"]
        o.change({"opacity": 0.5})
        self.assertEqual(o.settings["cmd"]["id"], first)
        o.command("lock")
        self.assertEqual(o.settings["cmd"], {"id": first + 1, "do": "lock", "value": ""})
        with open(o.path("settings.json"), encoding="utf-8") as fh:
            self.assertEqual(json.load(fh)["opacity"], 0.5)


class TestLayout(Folder):
    ROWS = [row("LEFT", "button", 1, 2, labels=["Boost"]), row("LEFT", "axis", 2, 2), row("LEFT", "hat", 1, 2)]

    def panel(self, settings=None, velocityone=False, places=None, **kw):
        dev = {"role": "LEFT", "title": "Left hand", "vjoy": 2, "velocityone": velocityone, "places": places or {}}
        out = overlay.build(overlay.controls_from_rows(self.ROWS), [dev], {**overlay.DEFAULTS, **(settings or {})}, **kw)
        return [c for line in out["panels"][0]["lines"] for c in line]

    def test_any_controller_lists_what_it_does(self):
        self.assertEqual([c["text"] for c in self.panel()], ["Boost"])

    def test_free_controls_show_on_request(self):
        self.assertGreater(len(self.panel({"unused": True})), 1)

    def test_a_typed_name_wins_and_an_empty_one_hides(self):
        names = {2: {"button1": {"main": ["Decoy"], "minor": []}}}
        self.assertEqual([c["text"] for c in self.panel(names=names)], ["Decoy"])
        self.assertEqual([c["text"] for c in self.panel(names=names, own={"LEFT.button.1": "Whee"})], ["Whee"])
        self.assertEqual(self.panel(names=names, own={"LEFT.button.1": ""}), [])

    def test_velocityone_cells_know_their_place_on_the_model(self):
        cells = self.panel(velocityone=True, places={1: "trigger"})
        self.assertEqual([(c["chip"], c["spot"], c["ref"]["number"]) for c in cells], [("Trigger", "trigger", 1)])


class TestBringOver(Folder):
    def test_copies_layouts_and_keeps_what_was_there(self):
        self.write("old/profiles/Ships/profile.json", "{}")
        self.write("old/bindstudio/layouts/velocityone-LEFT.json", "new")
        self.write("now/bindstudio/layouts/velocityone-LEFT.json", "before")
        now = os.path.join(self.tmp, "now")
        self.assertEqual(bring_over(os.path.join(self.tmp, "old", "profiles"), now), 1)
        self.assertTrue(os.path.isfile(os.path.join(now, "profiles", "Ships", "profile.json")))
        kept = [f for _b, _d, fs in os.walk(os.path.join(now, "before-bring-over")) for f in fs]
        self.assertEqual(kept, ["velocityone-LEFT.json"])

    def test_refuses_a_folder_without_data_and_itself(self):
        with self.assertRaises(ValueError):
            bring_over(self.tmp, os.path.join(self.tmp, "now"))
        self.write("now/profiles/x", ""), self.write("now/bindstudio/layouts/x", "")
        with self.assertRaises(ValueError):
            bring_over(os.path.join(self.tmp, "now"), os.path.join(self.tmp, "now"))


if __name__ == "__main__":
    unittest.main()
