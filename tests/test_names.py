"""One naming scheme: physical controls, what Elite sees, friendly functions."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from hosas import names  # noqa: E402


class TestNames(unittest.TestCase):
    def test_physical(self):
        self.assertEqual(names.control("button", 5, "A · left cluster"), "Btn 5 · A · left cluster")
        self.assertEqual(names.control("axis", 2), "Axis 2 · stick fwd/back")
        self.assertEqual(names.control("hat", 1, "8-way hat", "Up"), "Hat 1 · 8-way hat · Up")

    def test_elite_side(self):
        self.assertEqual(names.sees("axis", 2), "Joy_YAxis")
        self.assertEqual(names.sees("button", 17), "Joy_17")
        self.assertEqual(names.sees("hat", 1, "Up"), "Joy_POV1Up")
        self.assertEqual(names.sees("axis", 1, half="Pos"), "Pos_Joy_XAxis")
        self.assertEqual(names.sees("button", 3, device=2, devices=2), "Joy_3 · vJoy 2")
        self.assertEqual(names.sees("button", 3, device=1, devices=1), "Joy_3")

    def test_functions(self):
        self.assertEqual(names.function("HyperSuperCombination"), "Frame shift drive (jump)")
        self.assertEqual(names.function("PitchAxis_Landing"), "Pitch (landing)")
        self.assertEqual(names.function("SomeNewUIThingFSS"), "Some new UI thing FSS")
        self.assertEqual(names.category("UI_Select"), "Panels")
        self.assertEqual(names.category("CycleNextHostileTarget"), "Combat")
        self.assertEqual(names.category("AheadThrust_Landing"), "Flight")
        self.assertEqual(names.category("MouseXMode"), "Settings")
        self.assertIn(names.category("ShipSpotLightToggle"), ("Utility",))
        for c in {names.category(f) for f in names.FRIENDLY}:
            self.assertIn(c, names.CATEGORY_ORDER, c)


if __name__ == "__main__":
    unittest.main()
