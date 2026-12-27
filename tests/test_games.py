"""Any game: a layout is for a known game or for any name the user picks or
types, names of buttons never come from another game, and layouts made before
1.2 keep showing what they showed."""

import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)

from bindstudio import app, games, share  # noqa: E402
from bindstudio.profiles import OTHER, ProfileError, ProfileStore  # noqa: E402
from test_any_device import TestNewUser as _NewUser  # noqa: E402
from test_overlay import ACTIONMAPS  # noqa: E402
from test_profiles import BINDS, XML  # noqa: E402


class Names(unittest.TestCase):
    def test_typing_a_known_game_is_picking_it(self):
        self.assertEqual(games.find("star citizen"), ("star-citizen", ""))
        self.assertEqual(games.find("elite-dangerous"), ("elite-dangerous", ""))
        self.assertEqual(games.find("  DCS   World\n"), (OTHER, "DCS World"))
        self.assertEqual(games.find(OTHER), (OTHER, ""))
        self.assertEqual(games.find("x" * 90)[1], "x" * 60)

    def test_games_on_this_pc(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        second = os.path.join(tmp, "More Games")
        for folder, name, n in ((tmp, "Elite Dangerous", 1), (tmp, "Steamworks Common Redistributables", 2), (second, "No Man's Sky", 3), (second, "DCS World", 4)):
            os.makedirs(os.path.join(folder, "steamapps"), exist_ok=True)
            with open(os.path.join(folder, "steamapps", f"appmanifest_{n}.acf"), "w", encoding="utf-8") as fh:
                fh.write(f'"AppState"\n{{\n\t"appid"\t\t"{n}"\n\t"name"\t\t"{name}"\n}}')
        with open(os.path.join(tmp, "steamapps", "libraryfolders.vdf"), "w", encoding="utf-8") as fh:
            fh.write('"libraryfolders"\n{\n "0"\n {\n  "path"\t\t"%s"\n }\n}' % second.replace("\\", "\\\\"))
        got = games.suggestions(tmp)
        self.assertEqual(got["here"], ["DCS World", "No Man's Sky"])            # Elite is known already, the other one is no game
        self.assertNotIn("DCS World", got["popular"])
        self.assertIn("Star Citizen", [k["label"] for k in got["known"]])

    def test_no_steam(self):
        with mock.patch.object(games, "_steam_folder", return_value=None):
            self.assertEqual(games.suggestions()["here"], [])
        self.assertEqual(games.steam_games(os.path.join(ROOT, "nowhere")), [])


class Layouts(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.store = ProfileStore(os.path.join(self.tmp, "profiles"))

    def test_the_name_stays_with_the_layout(self):
        self.store.create("Sky", OTHER, XML, game_name="No Man's Sky")
        self.assertEqual(self.store.get("Sky").summary()["game_label"], "No Man's Sky")
        self.assertEqual(self.store.clone("Sky", "Sky 2").game_label, "No Man's Sky")
        self.assertEqual(self.store.set_game("Sky", "star-citizen").game_label, "Star Citizen")
        self.assertEqual(self.store.set_game("Sky", OTHER).game_label, "Another game")

    def test_elite_layouts_stay_elites(self):
        self.store.create("HOSAS", "elite-dangerous", XML, binds_from=BINDS)
        self.store.create("Sky", OTHER, XML)
        with self.assertRaises(ProfileError):
            self.store.set_game("HOSAS", OTHER, "DCS World")
        with self.assertRaises(ProfileError):
            self.store.set_game("Sky", "elite-dangerous")

    def test_a_shared_layout_brings_its_game(self):
        from hosas import config
        cfg = config.load(os.path.join(ROOT, "examples", "archive", "hosas.v1.toml"))
        p = self.store.create("Sky", OTHER, XML, game_name="No Man's Sky")
        path = share.export_package(p, cfg, {}, os.path.join(self.tmp, "sky"))
        got = share.import_package(path, self.store, cfg, "From a friend", os.path.join(self.tmp, "layouts"))
        self.assertEqual(self.store.get(got["profile"]).game_label, "No Man's Sky")


class App(_NewUser):
    """In the app, set up from nothing with two sticks."""

    def use(self, file):
        patch = mock.patch.object(app.starcitizen, "find_actionmaps", return_value=file)
        patch.start()
        self.addCleanup(patch.stop)

    def binds(self):
        path = self.at("actionmaps.xml")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(ACTIONMAPS)
        return path

    def test_names_come_from_the_layouts_own_game(self):
        self.use(self.binds())
        api, _ = self.set_up(self.TWO, ["RIGHT", "LEFT"], "star-citizen")
        ov = api.overlay_state()
        self.assertEqual(ov["names"]["source"], "star-citizen")
        self.assertEqual(ov["all"]["controls"]["LEFT.button.13"], {"text": "Boost", "minor": "", "own": False})
        self.assertTrue(api.profile_new("Sky", "No Man's Sky", True).get("ok"))
        self.assertEqual(api.state()["profile_info"]["game_label"], "No Man's Sky")
        ov = api.overlay_state()
        self.assertEqual((ov["names"]["source"], ov["all"]["controls"]["LEFT.button.13"]["text"]), ("own", ""))
        ov = api.overlay_name("LEFT", "button", 13, None, "Jetpack")
        self.assertEqual(ov["all"]["controls"]["LEFT.button.13"], {"text": "Jetpack", "minor": "", "own": True})
        self.assertEqual(api.profile_set_game("star citizen")["profile_info"]["game"], "star-citizen")
        self.assertEqual(api.overlay_state()["all"]["controls"]["RIGHT.axis.2"]["text"], "Pitch")
        self.assertIn("own layout", api.profile_set_game("Elite Dangerous")["error"])

    def test_the_overlay_window_gets_only_what_it_draws(self):
        self.use(None)
        api, _ = self.set_up(self.TWO, ["RIGHT", "LEFT"], "star-citizen")
        api._overlay.refresh()
        with open(api._overlay.path("layout.json"), encoding="utf-8") as fh:
            self.assertEqual(sorted(json.load(fh)), ["panels", "version"])

    def old_layout(self, source=None):
        api, _ = self.set_up(self.TWO, ["RIGHT", "LEFT"], OTHER)
        path = os.path.join(api._profile.folder, "profile.json")
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        del data["game_name"]
        data["updated"] = "2026-01-02T03:04:05"
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(data, fh)
        if source:
            api.overlay_source(source)
        return app.Api().state()["profile_info"]

    def test_an_old_layout_that_showed_star_citizen_still_does(self):
        self.use(self.binds())
        info = self.old_layout()
        self.assertEqual((info["game"], info["updated"]), ("star-citizen", "2026-01-02T03:04:05"))

    def test_only_the_layout_in_use_is_guessed(self):
        self.use(self.binds())
        api, _ = self.set_up(self.TWO, ["RIGHT", "LEFT"], OTHER)
        first = api.state()["profile_info"]["name"]
        self.assertTrue(api.profile_new("BF6", "x", False).get("ok"))
        api.profile_select(first)
        for folder in (p.folder for p in api._store.list()):
            path = os.path.join(folder, "profile.json")
            with open(path, encoding="utf-8") as fh:
                data = json.load(fh)
            data.pop("game_name")
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(data, fh)
        labels = {p["name"]: p["game_label"] for p in app.Api().state()["profiles"]}
        self.assertEqual(labels.pop("BF6"), "Another game")
        self.assertEqual(labels[first], "Star Citizen")

    def test_an_old_layout_with_its_own_names_keeps_them(self):
        self.use(self.binds())
        self.assertEqual(self.old_layout("own")["game_label"], "Another game")

    def test_an_old_layout_without_star_citizen(self):
        self.use(None)
        self.assertEqual(self.old_layout()["game"], OTHER)


for _name in [n for n in dir(_NewUser) if n.startswith("test_")]:       # those run in their own file
    setattr(App, _name, None)
del _NewUser


if __name__ == "__main__":
    unittest.main()
