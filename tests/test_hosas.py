"""Test suite. Run with:  python -m unittest discover -s tests  (or run_tests.py)

The tests that matter most are the ones covering failures that are silent in
the real system: the 9th axis, renumbering, duplicate preset names, and any
write that loses an element from a .binds file.
"""

import os
import shutil
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from hosas import _minitoml, binds, config, diff, doctor, generate, gremlin, join
from hosas import search as search_mod
from hosas import validate
from hosas.model import ERROR, WARNING, GremlinMapping, PhysicalInput, VJoyTarget
from hosas.model import parse_elite_key

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
EXAMPLES = os.path.join(ROOT, "examples")
# Frozen fixture: the live examples/ files change as the mapping evolves.
PROFILE = os.path.join(EXAMPLES, "archive", "HOSAS-EliteDangerous.v1.xml")
BINDS = os.path.join(EXAMPLES, "FlightStick-Dual.binds")
CONFIG = os.path.join(ROOT, "examples", "archive", "hosas.v1.toml")  # frozen fixture: single vJoy device, 2 POVs

LEFT = "11111111-aa22-11f1-8001-444553540000"
RIGHT = "22222222-aa22-11f1-8002-444553540000"


def load_all():
    profile = gremlin.parse_profile(PROFILE)
    elite = binds.parse_binds(BINDS)
    cfg = config.load(CONFIG)
    return profile, elite, cfg, join.build(profile, elite, cfg)


def mapping(guid, input_type, input_id, vjoy_id, vjoy_type=None, mode="Default"):
    return GremlinMapping(
        physical=PhysicalInput(guid, input_type, input_id, mode),
        target=VJoyTarget(1, vjoy_type or input_type, vjoy_id),
    )


def codes(issues):
    return {i.code for i in issues}


# --------------------------------------------------------------------------


class TestGremlinParsing(unittest.TestCase):
    def test_reads_every_mapping(self):
        profile = gremlin.parse_profile(PROFILE)
        self.assertEqual(profile.version, "14")
        self.assertEqual(len(profile.mappings), 34)
        self.assertEqual(profile.modes, ["Default"])
        self.assertEqual(len(profile.devices), 4)
        self.assertEqual(profile.unmapped, [])

    def test_all_mappings_target_one_vjoy_device(self):
        profile = gremlin.parse_profile(PROFILE)
        self.assertEqual(profile.vjoy_device_ids(), {1})

    def test_known_chain_links(self):
        profile = gremlin.parse_profile(PROFILE)
        found = {
            (m.physical.device_id, m.physical.input_type, m.physical.input_id):
                (m.target.input_type, m.target.input_id)
            for m in profile.mappings
        }
        self.assertEqual(found[(RIGHT, "button", 18)], ("button", 12))
        self.assertEqual(found[(LEFT, "axis", 1)], ("axis", 1))
        self.assertEqual(found[(RIGHT, "hat", 1)], ("hat", 1))
        self.assertEqual(found[(LEFT, "hat", 1)], ("hat", 2))

    def test_rejects_non_profile_root(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "bad.xml")
            with open(path, "w") as handle:
                handle.write("<notaprofile/>")
            with self.assertRaises(gremlin.GremlinFormatError):
                gremlin.parse_profile(path)

    def test_reports_input_without_map_action(self):
        tree = ET.parse(PROFILE)
        root = tree.getroot()
        library = root.find("library")
        first_root_id = root.find("./inputs/input/action-configuration/root-action").text
        for action in library.findall("action"):
            if action.get("id") == first_root_id:
                library.remove(action)
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "orphan.xml")
            tree.write(path)
            profile = gremlin.parse_profile(path)
        self.assertEqual(len(profile.unmapped), 1)


class TestGremlinWriting(unittest.TestCase):
    def test_top_level_order_is_enforced(self):
        root = gremlin.build_profile_xml([], {})
        self.assertEqual([c.tag for c in root], gremlin.TOP_LEVEL_ORDER)

    def test_settings_node_always_present(self):
        root = gremlin.build_profile_xml([], {})
        settings = root.find("settings")
        self.assertIsNotNone(settings)
        self.assertEqual(settings.find("startup-mode").text, "Use Heuristic")

    def test_property_tag_is_name_not_n(self):
        root = gremlin.build_profile_xml([mapping(LEFT, "button", 1, 13)], {})
        text = gremlin.serialise(root)
        self.assertIn("<name>vjoy-input-id</name>", text)
        self.assertNotIn("<n>", text)

    def test_axis_and_button_carry_the_right_properties(self):
        root = gremlin.build_profile_xml(
            [mapping(LEFT, "axis", 1, 1), mapping(LEFT, "button", 1, 13),
             mapping(LEFT, "hat", 1, 2)],
            {},
        )
        text = gremlin.serialise(root)
        self.assertIn("axis-scaling", text)
        self.assertIn("button-inverted", text)
        # A hat action carries neither of the analogue-only properties.
        hat_action = [
            a for a in root.findall("./library/action")
            if a.get("type") == "map-to-vjoy"
            and gremlin._properties(a)["vjoy-input-type"] == "hat"
        ][0]
        props = gremlin._properties(hat_action)
        self.assertNotIn("axis-mode", props)
        self.assertNotIn("button-inverted", props)

    def test_round_trip_preserves_every_mapping(self):
        profile = gremlin.parse_profile(PROFILE)
        root = gremlin.build_profile_xml(profile.mappings, profile.devices)
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "out.xml")
            gremlin.write_profile(path, root)
            again = gremlin.parse_profile(path)
        before = {(m.physical.key(), m.target.key()) for m in profile.mappings}
        after = {(m.physical.key(), m.target.key()) for m in again.mappings}
        self.assertEqual(before, after)
        self.assertEqual(len(again.mappings), len(profile.mappings))

    def test_fresh_uuids_are_unique(self):
        profile = gremlin.parse_profile(PROFILE)
        root = gremlin.build_profile_xml(
            profile.mappings, profile.devices, uuid_factory=None
        )
        ids = [a.get("id") for a in root.findall("./library/action")]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(len(ids), 2 * len(profile.mappings))


class TestBindsParsing(unittest.TestCase):
    def test_reads_axis_button_and_pov_bindings(self):
        elite = binds.parse_binds(BINDS)
        by_function = {b.function: b for b in elite.vjoy_bindings()}
        self.assertEqual(by_function["RollAxis"].key, "Joy_RXAxis")
        self.assertEqual(by_function["PrimaryFire"].key, "Joy_12")
        self.assertEqual(by_function["IncreaseEnginesPower"].key, "Joy_POV1Up")
        self.assertTrue(by_function["PitchAxis"].inverted)
        self.assertFalse(by_function["RollAxis"].inverted)

    def test_unbound_slots_are_ignored(self):
        elite = binds.parse_binds(BINDS)
        self.assertNotIn("YawLeftButton", {b.function for b in elite.bindings})

    def test_counts(self):
        elite = binds.parse_binds(BINDS)
        self.assertEqual(len(elite.vjoy_bindings()), 28)
        self.assertEqual(elite.duplicate_functions, [])

    def test_filename_split(self):
        self.assertEqual(binds.split_filename("HOSAS.3.0.binds"), ("HOSAS", "3", "0"))
        self.assertEqual(binds.split_filename("Custom.4.0.binds"), ("Custom", "4", "0"))
        self.assertEqual(
            binds.split_filename("FlightStick-Dual.binds"),
            ("FlightStick-Dual", None, None),
        )

    def test_key_parsing(self):
        self.assertEqual(parse_elite_key("Joy_12").input_id, 12)
        self.assertEqual(parse_elite_key("Joy_RZAxis").input_id, 6)
        self.assertEqual(parse_elite_key("Joy_UAxis").input_id, 7)
        self.assertEqual(parse_elite_key("Joy_VAxis").input_id, 8)
        pov = parse_elite_key("Joy_POV2Left")
        self.assertEqual((pov.input_type, pov.input_id, pov.direction),
                         ("hat", 2, "Left"))
        self.assertIsNone(parse_elite_key("Key_Space"))
        self.assertIsNone(parse_elite_key(""))


class TestBindsWriting(unittest.TestCase):
    def test_no_element_is_lost(self):
        elite = binds.parse_binds(BINDS)
        _, _, cfg, model = load_all()
        spec = generate.spec_from_model(model)
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "HOSAS.3.0.binds")
            binds.write_binds(elite, generate.to_bindings(spec, cfg), out,
                              preset_name="HOSAS")
            again = binds.parse_binds(out)
        self.assertEqual(set(elite.functions), set(again.functions))
        self.assertEqual(len(elite.functions), len(again.functions))

    def test_preset_name_written_and_versioned(self):
        elite = binds.parse_binds(BINDS)
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "HOSAS.3.0.binds")
            binds.write_binds(elite, [], out)
            again = binds.parse_binds(out)
        self.assertEqual(again.preset_name, "HOSAS")
        self.assertEqual((again.major_version, again.minor_version), ("3", "0"))

    def test_preset_name_must_match_filename(self):
        elite = binds.parse_binds(BINDS)
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "HOSAS.3.0.binds")
            with self.assertRaises(binds.BindsFormatError):
                binds.write_binds(elite, [], out, preset_name="SomethingElse")

    def test_stale_vjoy_binds_are_cleared(self):
        elite = binds.parse_binds(BINDS)
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "HOSAS.3.0.binds")
            binds.write_binds(elite, [], out)  # nothing desired
            again = binds.parse_binds(out)
        self.assertEqual(again.vjoy_bindings(), [])
        # ...but the elements themselves survive, or Elite drops the preset.
        self.assertEqual(set(elite.functions), set(again.functions))

    def test_digital_function_keeps_both_slots(self):
        from hosas.model import EliteBinding

        elite = binds.parse_binds(BINDS)
        desired = [EliteBinding("PrimaryFire", "Primary", "vJoy", "Joy_3")]
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "HOSAS.3.0.binds")
            binds.write_binds(elite, desired, out)
            tree = ET.parse(out)
        element = tree.getroot().find("PrimaryFire")
        self.assertIsNotNone(element.find("Primary"))
        self.assertIsNotNone(element.find("Secondary"))
        self.assertEqual(element.find("Primary").get("Key"), "Joy_3")


class TestJoin(unittest.TestCase):
    def test_full_chain(self):
        _, _, cfg, model = load_all()
        chains = {
            (c.physical.device_id, c.physical.input_type, c.physical.input_id,
             c.direction): c
            for c in model.chains
        }
        self.assertEqual(
            chains[(RIGHT, "button", 18, None)].function_text(), "PrimaryFire"
        )
        self.assertEqual(
            chains[(LEFT, "axis", 1, None)].function_text(), "LateralThrust"
        )
        self.assertEqual(
            chains[(RIGHT, "hat", 1, "Up")].function_text(), "IncreaseEnginesPower"
        )

    def test_wasted_inputs_found(self):
        _, _, _, model = load_all()
        wasted = {(c.physical.input_type, c.target.input_id) for c in model.wasted}
        self.assertIn(("button", 2), wasted)
        self.assertEqual(len(model.wasted), 12)
        self.assertEqual(len(model.dead), 0)

    def test_dead_bind_detected(self):
        profile, elite, cfg, _ = load_all()
        # Drop the mapping that populates vJoy button 12 (PrimaryFire).
        profile.mappings = [
            m for m in profile.mappings
            if not (m.target.input_type == "button" and m.target.input_id == 12)
        ]
        model = join.build(profile, elite, cfg)
        self.assertEqual([b.function for b in model.dead], ["PrimaryFire"])

    def test_every_mapping_appears_exactly_once(self):
        profile, _, _, model = load_all()
        seen = [c.mapping.physical.key() for c in model.chains]
        self.assertEqual(len(set(seen)), len(profile.mappings))


class TestValidation(unittest.TestCase):
    def setUp(self):
        self.cfg = config.load(CONFIG)

    def test_live_config_is_clean(self):
        profile, elite, cfg, model = load_all()
        issues = validate.validate_all(profile, elite, cfg, model)
        self.assertEqual([i for i in issues if i.severity == ERROR], [])

    def test_ninth_axis_is_rejected(self):
        mappings = [mapping(LEFT, "axis", i, i) for i in range(1, 9)]
        mappings.append(mapping(RIGHT, "axis", 1, 9))
        issues = validate.validate_mappings(mappings, self.cfg)
        self.assertIn("AXIS_LIMIT", codes(issues))
        self.assertIn("AXIS_INDEX", codes(issues))
        message = " ".join(i.message + i.detail for i in issues)
        self.assertIn("8", message)

    def test_duplicate_vjoy_target(self):
        mappings = [mapping(LEFT, "button", 1, 5), mapping(RIGHT, "button", 2, 5)]
        issues = validate.validate_mappings(mappings, self.cfg)
        self.assertIn("DUP_TARGET", codes(issues))

    def test_same_target_in_different_modes_is_fine(self):
        mappings = [
            mapping(LEFT, "button", 1, 5, mode="Default"),
            mapping(LEFT, "button", 1, 5, mode="Combat"),
        ]
        issues = validate.validate_mappings(mappings, self.cfg)
        self.assertNotIn("DUP_TARGET", codes(issues))

    def test_unconfigured_vjoy_device_rejected(self):
        # With both sticks on vJoy 1, a mapping onto device 2 is a stray -
        # not a second device by design.
        import copy
        cfg = copy.deepcopy(self.cfg)
        for d in cfg.devices:
            d.vjoy = 1
        a = mapping(LEFT, "button", 1, 1)
        b = mapping(RIGHT, "button", 1, 1)
        b.target = VJoyTarget(2, "button", 1)
        issues = validate.validate_mappings([a, b], cfg)
        self.assertIn("VJOY_DEVICE", codes(issues))
        self.assertNotIn("DUP_TARGET", codes(issues))      # different devices, no clash

    def test_two_vjoy_devices_one_per_stick_are_fine(self):
        import copy
        cfg = copy.deepcopy(self.cfg)
        for d in cfg.devices:
            d.vjoy = 2 if d.role == "LEFT" else 1
        a = mapping(LEFT, "button", 1, 1); a.target = VJoyTarget(2, "button", 1)
        b = mapping(RIGHT, "button", 1, 1)
        issues = validate.validate_mappings([a, b], cfg)
        self.assertNotIn("VJOY_DEVICE", codes(issues))
        self.assertNotIn("DUP_TARGET", codes(issues))
        # both devices claiming the same Elite DeviceIndex is caught
        cfg.elite_index = {1: 0, 2: 0}
        self.assertIn("ELITE_INDEX", codes(validate.validate_mappings([a, b], cfg)))
        # POV budget is per device
        cfg.elite_index = {}
        cfg.povs_per_device = {2: 1}
        h = mapping(LEFT, "hat", 1, 2); h.target = VJoyTarget(2, "hat", 2)
        self.assertIn("POV_INDEX", codes(validate.validate_mappings([h], cfg)))
        h.target = VJoyTarget(2, "hat", 1)
        self.assertNotIn("POV_INDEX", codes(validate.validate_mappings([h], cfg)))

    def test_physical_input_out_of_range(self):
        issues = validate.validate_mappings([mapping(LEFT, "button", 25, 1)], self.cfg)
        self.assertIn("PHYS_RANGE", codes(issues))
        issues = validate.validate_mappings([mapping(LEFT, "axis", 9, 1)], self.cfg)
        self.assertIn("PHYS_RANGE", codes(issues))

    def test_pov_beyond_configured_count(self):
        issues = validate.validate_mappings([mapping(LEFT, "hat", 1, 3)], self.cfg)
        self.assertIn("POV_INDEX", codes(issues))
        issues = validate.validate_mappings([mapping(LEFT, "hat", 1, 2)], self.cfg)
        self.assertNotIn("POV_INDEX", codes(issues))

    def test_button_above_32_warns(self):
        cfg = config.load(CONFIG)
        cfg.vjoy_buttons = 64
        issues = validate.validate_mappings([mapping(LEFT, "button", 1, 33)], cfg)
        self.assertIn("BUTTON_32", codes(issues))
        self.assertEqual(
            [i.severity for i in issues if i.code == "BUTTON_32"], [WARNING]
        )

    def test_duplicate_elite_function_detected(self):
        tree = ET.parse(BINDS)
        root = tree.getroot()
        root.append(ET.fromstring('<PrimaryFire><Primary Device="vJoy" Key="Joy_4" />'
                                  '<Secondary Device="{NoDevice}" Key="" /></PrimaryFire>'))
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "Dupe.3.0.binds")
            tree.write(path)
            elite = binds.parse_binds(path)
            issues = validate.validate_binds(elite, self.cfg)
        self.assertIn("DUP_FUNCTION", codes(issues))

    def test_preset_name_mismatch(self):
        tree = ET.parse(BINDS)
        tree.getroot().set("PresetName", "NotTheFilename")
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "HOSAS.3.0.binds")
            tree.write(path)
            elite = binds.parse_binds(path)
            issues = validate.validate_binds(elite, self.cfg)
        self.assertIn("PRESET_MISMATCH", codes(issues))

    def test_absent_device_flagged(self):
        tree = ET.parse(BINDS)
        element = tree.getroot().find("GalaxyMapOpen")
        element.find("Primary").set("Device", "SaitekX52")
        element.find("Primary").set("Key", "Joy_2")
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "HOSAS.3.0.binds")
            tree.write(path)
            elite = binds.parse_binds(path)
            profile = gremlin.parse_profile(PROFILE)
            present = validate.present_device_names(profile, self.cfg)
            issues = validate.validate_binds(elite, self.cfg, present)
        self.assertIn("ABSENT_DEVICE", codes(issues))

    def test_hat_shared_between_menu_and_ship_is_not_a_conflict(self):
        """UI_Up on the same hat as SelectTarget is the standard HOTAS pattern."""
        tree = ET.parse(BINDS)
        element = tree.getroot().find("UI_Up")
        element.find("Primary").set("Device", "vJoy")
        element.find("Primary").set("Key", "Joy_POV2Up")  # already SelectTarget
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "HOSAS.3.0.binds")
            tree.write(path)
            elite = binds.parse_binds(path)
            issues = validate.validate_binds(elite, self.cfg)
        self.assertNotIn("KEY_CONFLICT", codes(issues))

    def test_two_menu_functions_on_one_key_still_conflict(self):
        tree = ET.parse(BINDS)
        for fn in ("UI_Up", "UI_Down"):
            element = tree.getroot().find(fn)
            element.find("Primary").set("Device", "vJoy")
            element.find("Primary").set("Key", "Joy_3")
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "HOSAS.3.0.binds")
            tree.write(path)
            elite = binds.parse_binds(path)
            issues = validate.validate_binds(elite, self.cfg)
        self.assertIn("KEY_CONFLICT", codes(issues))

    def test_key_conflict_within_one_context(self):
        tree = ET.parse(BINDS)
        element = tree.getroot().find("DeployHeatSink")
        element.find("Primary").set("Device", "vJoy")
        element.find("Primary").set("Key", "Joy_12")  # already PrimaryFire
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "HOSAS.3.0.binds")
            tree.write(path)
            elite = binds.parse_binds(path)
            issues = validate.validate_binds(elite, self.cfg)
        self.assertIn("KEY_CONFLICT", codes(issues))


class TestDiff(unittest.TestCase):
    def _renumbered(self):
        """Insert a button at vJoy 5, pushing 5..12 up by one - the exact
        failure the tool exists to catch."""
        profile = gremlin.parse_profile(PROFILE)
        for m in profile.mappings:
            if m.target.input_type == "button" and 5 <= m.target.input_id <= 12:
                m.target = VJoyTarget(1, "button", m.target.input_id + 1)
        return profile

    def test_moves_reported(self):
        old = gremlin.parse_profile(PROFILE)
        new = self._renumbered()
        result = diff.diff_profiles(old, new)
        self.assertEqual(len(result.moved), 8)
        self.assertFalse(result.clean)

    def test_impacted_elite_bindings_named(self):
        old = gremlin.parse_profile(PROFILE)
        new = self._renumbered()
        elite = binds.parse_binds(BINDS)
        cfg = config.load(CONFIG)
        result = diff.diff_profiles(old, new, elite, cfg)
        impacted = {i.binding.function for i in result.impacts}
        self.assertIn("PrimaryFire", impacted)  # was Joy_12, now driven by nothing
        self.assertIn("EjectAllCargo", impacted)  # was Joy_5
        self.assertNotIn("ShipSpotLightToggle", impacted)  # Joy_1, below the insert
        text = diff.format_report(result, cfg)
        self.assertIn("NOW WRONG", text)

    def test_identical_profiles_are_clean(self):
        old = gremlin.parse_profile(PROFILE)
        new = gremlin.parse_profile(PROFILE)
        result = diff.diff_profiles(old, new, binds.parse_binds(BINDS),
                                    config.load(CONFIG))
        self.assertTrue(result.clean)
        self.assertEqual(result.unchanged, 34)


class TestDoctor(unittest.TestCase):
    def test_duplicate_preset_name_detected(self):
        with tempfile.TemporaryDirectory() as tmp:
            for name in ("HOSAS.3.0.binds", "HOSAS-backup.3.0.binds"):
                tree = ET.parse(BINDS)
                tree.getroot().set("PresetName", "HOSAS")
                tree.write(os.path.join(tmp, name))
            issues = doctor.check_bindings_dir(tmp)
        self.assertIn("DUPLICATE_PRESET", codes(issues))
        message = " ".join(i.detail for i in issues if i.code == "DUPLICATE_PRESET")
        self.assertIn("saving", message)

    def test_clean_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            tree = ET.parse(BINDS)
            tree.getroot().set("PresetName", "HOSAS")
            tree.write(os.path.join(tmp, "HOSAS.3.0.binds"))
            issues = doctor.check_bindings_dir(tmp)
        self.assertEqual([i for i in issues if i.severity == ERROR], [])

    def test_custom_preset_noted(self):
        with tempfile.TemporaryDirectory() as tmp:
            tree = ET.parse(BINDS)
            tree.getroot().set("PresetName", "Custom")
            tree.write(os.path.join(tmp, "Custom.4.0.binds"))
            issues = doctor.check_bindings_dir(tmp)
        self.assertIn("CUSTOM_PRESET", codes(issues))

    def test_unparseable_file_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(tmp, "Broken.3.0.binds"), "w") as handle:
                handle.write("<Root><PrimaryFire></Root>")
            issues = doctor.check_bindings_dir(tmp)
        self.assertIn("UNPARSEABLE", codes(issues))


class TestGenerate(unittest.TestCase):
    def test_export_import_round_trip(self):
        _, _, cfg, model = load_all()
        spec = generate.spec_from_model(model)
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "mapping.toml")
            generate.save(spec, path)
            again = generate.load(path)
        self.assertEqual(len(spec.entries), len(again.entries))
        self.assertEqual(
            sum(len(e.binds) for e in spec.entries),
            sum(len(e.binds) for e in again.entries),
        )

    def test_generates_both_files_that_reparse_identically(self):
        profile, elite, cfg, model = load_all()
        spec = generate.spec_from_model(model)
        with tempfile.TemporaryDirectory() as tmp:
            gremlin_out = os.path.join(tmp, "profile.xml")
            binds_out = os.path.join(tmp, "HOSAS.3.0.binds")
            generate.generate(spec, cfg, gremlin_out, binds_out, elite)
            new_profile = gremlin.parse_profile(gremlin_out)
            new_binds = binds.parse_binds(binds_out)

        before = {(m.physical.key(), m.target.key()) for m in profile.mappings}
        after = {(m.physical.key(), m.target.key()) for m in new_profile.mappings}
        self.assertEqual(before, after)

        before_b = {(b.function, b.slot, b.key) for b in elite.vjoy_bindings()}
        after_b = {(b.function, b.slot, b.key) for b in new_binds.vjoy_bindings()}
        self.assertEqual(before_b, after_b)

    def test_generation_blocks_on_a_ninth_axis(self):
        _, _, cfg, model = load_all()
        spec = generate.spec_from_model(model)
        spec.entries.append(
            generate.MappingEntry(device="RIGHT", input_type="axis", input_id=6,
                                  vjoy=9)
        )
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(generate.MappingError) as caught:
                generate.generate(spec, cfg, os.path.join(tmp, "p.xml"))
            self.assertIn("AXIS", str(caught.exception))

    def test_unknown_device_role_is_named(self):
        cfg = config.load(CONFIG)
        spec = generate.MappingSpec()
        spec.entries.append(
            generate.MappingEntry(device="MIDDLE", input_type="button",
                                  input_id=1, vjoy=1)
        )
        with self.assertRaises(generate.MappingError) as caught:
            generate.to_mappings(spec, cfg)
        self.assertIn("MIDDLE", str(caught.exception))

    def test_binds_generation_requires_a_template(self):
        _, _, cfg, model = load_all()
        spec = generate.spec_from_model(model)
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(generate.MappingError):
                generate.generate(spec, cfg,
                                  binds_out=os.path.join(tmp, "X.3.0.binds"))


class TestSearch(unittest.TestCase):
    def setUp(self):
        _, _, self.cfg, self.model = load_all()

    def _functions(self, query):
        chains = search_mod.search(self.model, query)
        return [f for c in chains for f in c.functions()]

    def test_physical_to_function(self):
        self.assertIn("DeployHardpointToggle", self._functions("left trigger"))

    def test_function_to_physical(self):
        chains = search_mod.search(self.model, "what do I press to deploy hardpoints")
        self.assertTrue(chains)
        self.assertEqual(chains[0].physical.device_id, LEFT)
        self.assertEqual(chains[0].physical.input_id, 15)

    def test_camel_case_is_split(self):
        self.assertIn("IncreaseEnginesPower", self._functions("increase engines"))

    def test_vjoy_number_lookup(self):
        self.assertIn("PrimaryFire", self._functions("Joy_12"))

    def test_no_match(self):
        self.assertEqual(search_mod.search(self.model, "warp core breach"), [])


class TestConfig(unittest.TestCase):
    def test_roles_and_labels(self):
        cfg = config.load(CONFIG)
        self.assertEqual(cfg.role_for(LEFT), "LEFT")
        self.assertEqual(cfg.role_for(RIGHT), "RIGHT")
        self.assertEqual(cfg.guid_for_role("RIGHT"), RIGHT)
        self.assertEqual(
            cfg.label_for(PhysicalInput(LEFT, "axis", 7)), "trim wheel"
        )

    def test_serials_identify_sticks(self):
        cfg = config.load(CONFIG)
        self.assertEqual(cfg.device_for_serial("LEFTSTICK00001").role, "LEFT")
        self.assertEqual(cfg.device_for_serial("RIGHTSTICK0001").role, "RIGHT")
        self.assertIsNone(cfg.device_for_serial("nope"))
        self.assertEqual(cfg.device_for(LEFT).serial, "LEFTSTICK00001")

    def test_unknown_device_falls_back_gracefully(self):
        cfg = config.load(CONFIG)
        spec = cfg.device_for("abcdef12-0000-0000-0000-000000000000")
        self.assertFalse(spec.described)
        self.assertEqual(spec.role, "abcdef12")

    def test_missing_config_gives_defaults(self):
        cfg = config.load("/nonexistent/hosas.toml")
        self.assertEqual(cfg.vjoy_device_id, 1)
        self.assertEqual(cfg.devices, [])

    def test_device_table_includes_vjoy(self):
        cfg = config.load(CONFIG)
        table = cfg.device_table()
        self.assertEqual(len(table), 4)
        self.assertIn("33333333-aa3f-11f1-8003-444553540000", table)


class TestMiniToml(unittest.TestCase):
    def test_tables_and_arrays_of_tables(self):
        data = _minitoml.loads(
            """
            # a comment
            [vjoy]
            device_id = 1
            ratio = 1.5
            on = true
            names = ["a", "b"]

            [[axis]]
            device = "LEFT"
            input = 1
              [[axis.bind]]
              function = "LateralThrust"
              inverted = false

            [[axis]]
            device = "RIGHT"
            input = 2
              [[axis.bind]]
              function = "RollAxis"
            """
        )
        self.assertEqual(data["vjoy"]["device_id"], 1)
        self.assertEqual(data["vjoy"]["ratio"], 1.5)
        self.assertIs(data["vjoy"]["on"], True)
        self.assertEqual(data["vjoy"]["names"], ["a", "b"])
        self.assertEqual(len(data["axis"]), 2)
        self.assertEqual(data["axis"][0]["bind"][0]["function"], "LateralThrust")
        self.assertIs(data["axis"][0]["bind"][0]["inverted"], False)
        self.assertEqual(data["axis"][1]["bind"][0]["function"], "RollAxis")

    def test_quoted_keys_with_dots(self):
        data = _minitoml.loads('[labels.LEFT]\n"axis.1" = "stick left/right"\n')
        self.assertEqual(data["labels"]["LEFT"]["axis.1"], "stick left/right")

    def test_hash_inside_string_is_not_a_comment(self):
        data = _minitoml.loads('a = "one # two"  # real comment\n')
        self.assertEqual(data["a"], "one # two")

    def test_matches_stdlib_when_available(self):
        try:
            import tomllib
        except ModuleNotFoundError:
            self.skipTest("tomllib not available on this interpreter")
        with open(CONFIG, "rb") as handle:
            expected = tomllib.load(handle)
        with open(CONFIG, "rb") as handle:
            actual = _minitoml.load(handle)
        self.assertEqual(expected, actual)

    def test_real_config_parses(self):
        with open(CONFIG, "rb") as handle:
            data = _minitoml.load(handle)
        self.assertEqual(len(data["devices"]), 2)
        self.assertEqual(data["vjoy"]["axes"], 8)
        self.assertEqual(data["elite"]["device_aliases"], ["vJoy", "vJoy Device"])


class TestRegressions(unittest.TestCase):
    """Defects found by adversarial review. Each of these was silent."""

    # -- axis halves used as buttons (Pos_Joy_XAxis - Elite's spelling; the
    #    suffix form Joy_XAxis_Pos we once wrote is still read) --------------

    def _binds_with_axis_half(self, tmp, key="Pos_Joy_XAxis"):
        tree = ET.parse(BINDS)
        tree.getroot().append(
            ET.fromstring(
                f'<DeployHeatSink><Primary Device="vJoy" Key="{key}" />'
                '<Secondary Device="{NoDevice}" Key="" /></DeployHeatSink>'
            )
        )
        # The original DeployHeatSink is unbound; drop it so we do not create
        # a genuine duplicate.
        root = tree.getroot()
        first = root.findall("DeployHeatSink")[0]
        root.remove(first)
        path = os.path.join(tmp, "HOSAS.3.0.binds")
        tree.write(path)
        return binds.parse_binds(path)

    def test_axis_half_gets_its_own_row(self):
        with tempfile.TemporaryDirectory() as tmp:
            elite = self._binds_with_axis_half(tmp)
            profile = gremlin.parse_profile(PROFILE)
            cfg = config.load(CONFIG)
            model = join.build(profile, elite, cfg)
        halves = [c for c in model.chains if c.half]
        self.assertEqual(len(halves), 1)
        self.assertEqual(halves[0].half, "Pos")
        self.assertEqual(halves[0].elite_key(), "Pos_Joy_XAxis")
        self.assertEqual(halves[0].function_text(), "DeployHeatSink")
        # The analogue binding on the same axis keeps its own row.
        plain = [
            c for c in model.chains
            if c.target.input_type == "axis" and c.target.input_id == 1
            and not c.half
        ]
        self.assertEqual(plain[0].function_text(), "LateralThrust")

    def test_axis_half_survives_regeneration_as_a_digital_binding(self):
        with tempfile.TemporaryDirectory() as tmp:
            elite = self._binds_with_axis_half(tmp)
            profile = gremlin.parse_profile(PROFILE)
            cfg = config.load(CONFIG)
            model = join.build(profile, elite, cfg)
            spec = generate.spec_from_model(model)
            out = os.path.join(tmp, "Out.3.0.binds")
            binds.write_binds(elite, generate.to_bindings(spec, cfg), out,
                              preset_name="Out")
            again = binds.parse_binds(out)
            element = ET.parse(out).getroot().find("DeployHeatSink")

        self.assertEqual(element.find("Primary").get("Key"), "Pos_Joy_XAxis")
        self.assertIsNone(element.find("Binding"))  # not turned into an axis
        before = {(b.function, b.slot, b.key) for b in elite.vjoy_bindings()}
        after = {(b.function, b.slot, b.key) for b in again.vjoy_bindings()}
        self.assertEqual(before, after)

    def test_legacy_suffix_spelling_is_read_and_rewritten_the_way_elite_writes_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            elite = self._binds_with_axis_half(tmp, key="Joy_XAxis_Neg")
            profile = gremlin.parse_profile(PROFILE)
            cfg = config.load(CONFIG)
            model = join.build(profile, elite, cfg)
            half = [c for c in model.chains if c.half][0]
            self.assertEqual(half.half, "Neg")
            spec = generate.spec_from_model(model)
            out = os.path.join(tmp, "Out.3.0.binds")
            binds.write_binds(elite, generate.to_bindings(spec, cfg), out, preset_name="Out")
            element = ET.parse(out).getroot().find("DeployHeatSink")
        self.assertEqual(element.find("Primary").get("Key"), "Neg_Joy_XAxis")

    # -- one root action fanning out to several map-to-vjoy actions ---------

    def _fan_out_profile(self, tmp):
        tree = ET.parse(PROFILE)
        root = tree.getroot()
        library = root.find("library")
        first_input = root.find("./inputs/input")
        root_id = first_input.find("./action-configuration/root-action").text
        extra_id = "11111111-2222-3333-4444-555555555555"
        for action in library.findall("action"):
            if action.get("id") == root_id:
                ET.SubElement(action.find("actions"), "action-id").text = extra_id
        library.append(
            ET.fromstring(
                f'<action id="{extra_id}" type="map-to-vjoy">'
                '<property type="int"><name>vjoy-device-id</name>'
                "<value>1</value></property>"
                '<property type="int"><name>vjoy-input-id</name>'
                "<value>6</value></property>"
                '<property type="input_type"><name>vjoy-input-type</name>'
                "<value>axis</value></property></action>"
            )
        )
        path = os.path.join(tmp, "fanout.xml")
        tree.write(path)
        return gremlin.parse_profile(path)

    def test_second_map_action_is_not_dropped(self):
        with tempfile.TemporaryDirectory() as tmp:
            profile = self._fan_out_profile(tmp)
        self.assertEqual(len(profile.mappings), 35)
        self.assertEqual(len(profile.fan_outs), 1)
        physical, targets = profile.fan_outs[0]
        self.assertEqual(sorted(t.input_id for t in targets), [1, 6])

    def test_fan_out_is_reported_not_hidden(self):
        with tempfile.TemporaryDirectory() as tmp:
            profile = self._fan_out_profile(tmp)
        issues = validate.validate_profile_structure(profile)
        self.assertIn("FAN_OUT", codes(issues))

    def test_fan_out_rewrites_as_one_input_with_two_actions(self):
        with tempfile.TemporaryDirectory() as tmp:
            profile = self._fan_out_profile(tmp)
            root = gremlin.build_profile_xml(profile.mappings, profile.devices)
            path = os.path.join(tmp, "out.xml")
            gremlin.write_profile(path, root)
            again = gremlin.parse_profile(path)
        self.assertEqual(len(again.mappings), 35)
        self.assertEqual(len(root.findall("./inputs/input")), 34)

    # -- duplicate action ids ----------------------------------------------

    def test_shared_action_ids_do_not_produce_duplicate_ids(self):
        shared = [
            GremlinMapping(PhysicalInput(LEFT, "button", 1), VJoyTarget(1, "button", 1),
                           root_action_id="same-root", map_action_id="same-map"),
            GremlinMapping(PhysicalInput(LEFT, "button", 2), VJoyTarget(1, "button", 2),
                           root_action_id="same-root", map_action_id="same-map"),
        ]
        root = gremlin.build_profile_xml(shared, {LEFT: "Stick"})
        ids = [a.get("id") for a in root.findall("./library/action")]
        self.assertEqual(len(ids), len(set(ids)), f"duplicate action ids: {ids}")

        # ...and the mappings still survive a reparse.
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "out.xml")
            gremlin.write_profile(path, root)
            again = gremlin.parse_profile(path)
        self.assertEqual(len(again.mappings), 2)
        self.assertEqual(
            sorted(m.target.input_id for m in again.mappings), [1, 2]
        )

    # -- structural checks on a profile we merely read ----------------------

    def test_missing_settings_node_is_an_error(self):
        tree = ET.parse(PROFILE)
        root = tree.getroot()
        root.remove(root.find("settings"))
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "nosettings.xml")
            tree.write(path)
            profile = gremlin.parse_profile(path)
        issues = validate.validate_profile_structure(profile)
        self.assertIn("NO_SETTINGS_NODE", codes(issues))
        self.assertEqual(
            [i.severity for i in issues if i.code == "NO_SETTINGS_NODE"], [ERROR]
        )

    def test_out_of_order_top_level_is_an_error(self):
        tree = ET.parse(PROFILE)
        root = tree.getroot()
        devices = root.find("devices")
        root.remove(devices)
        root.insert(1, devices)  # devices before settings
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "outoforder.xml")
            tree.write(path)
            profile = gremlin.parse_profile(path)
        issues = validate.validate_profile_structure(profile)
        self.assertIn("TOP_LEVEL_ORDER", codes(issues))

    def test_good_profile_has_no_structural_issues(self):
        profile = gremlin.parse_profile(PROFILE)
        issues = validate.validate_profile_structure(profile)
        self.assertEqual([i for i in issues if i.severity == ERROR], [])

    def test_device_not_declared_in_profile(self):
        tree = ET.parse(PROFILE)
        devices = tree.getroot().find("devices")
        for device in devices.findall("device"):
            if device.find("device-id").text == LEFT:
                devices.remove(device)
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "nodevice.xml")
            tree.write(path)
            profile = gremlin.parse_profile(path)
        issues = validate.validate_profile_structure(profile)
        self.assertIn("DEVICE_UNDECLARED", codes(issues))

    # -- minitoml --------------------------------------------------------

    def test_unicode_escapes_decode(self):
        self.assertEqual(_minitoml.loads(r'a = "Aé"')["a"], "Aé")
        self.assertEqual(_minitoml.loads(r'a = "\U0001F600"')["a"], "\U0001F600")

    def test_invalid_escape_raises_rather_than_mangling(self):
        with self.assertRaises(_minitoml.TomlError):
            _minitoml.loads(r'a = "bad\qescape"')

    def test_duplicate_table_rejected(self):
        with self.assertRaises(_minitoml.TomlError):
            _minitoml.loads("[a]\nx = 1\n[a]\ny = 2\n")

    def test_duplicate_key_rejected(self):
        with self.assertRaises(_minitoml.TomlError):
            _minitoml.loads("x = 1\nx = 2\n")

    def test_leading_zero_rejected(self):
        with self.assertRaises(_minitoml.TomlError):
            _minitoml.loads("x = 007\n")

    def test_duplicate_inline_table_key_rejected(self):
        with self.assertRaises(_minitoml.TomlError):
            _minitoml.loads("t = { a = 1, a = 2 }\n")

    def test_lone_surrogate_rejected(self):
        with self.assertRaises(_minitoml.TomlError):
            _minitoml.loads(r'a = "\ud800"')

    def test_hex_octal_binary_integers(self):
        data = _minitoml.loads("a = 0x1A\nb = 0o17\nc = 0b101\n")
        self.assertEqual((data["a"], data["b"], data["c"]), (26, 15, 5))

    def test_dotted_keys_nest(self):
        data = _minitoml.loads("vjoy.device_id = 1\nvjoy.axes = 8\n")
        self.assertEqual(data["vjoy"], {"device_id": 1, "axes": 8})

    def test_dotted_key_config_still_loads(self):
        """A hand-written hosas.toml using dotted keys must work too."""
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "hosas.toml")
            with open(path, "w") as handle:
                handle.write(
                    'vjoy.device_id = 1\nvjoy.povs = 2\n\n'
                    "[[devices]]\n"
                    f'role = "LEFT"\nguid = "{LEFT}"\nbuttons = 24\n'
                )
            cfg = config.load(path)
        self.assertEqual(cfg.vjoy_povs, 2)
        self.assertEqual(cfg.role_for(LEFT), "LEFT")

    def test_matches_tomli_on_tricky_input(self):
        try:
            import tomli
        except ModuleNotFoundError:
            self.skipTest("tomli not installed")
        samples = [
            'a = "one # two"  # comment\n',
            "[t]\nx = 1\ny = 2.5\nz = true\nlist = [1, 2, 3]\n",
            '[[t]]\nn = 1\n  [[t.sub]]\n  m = "x"\n[[t]]\nn = 2\n',
            'inline = { a = 1, b = "two" }\n',
            '[labels.LEFT]\n"axis.1" = "stick"\n',
            'multi = [\n  "a",\n  "b",\n]\n',
            r'esc = "tab\there\nnewline"' + "\n",
            r'uni = "café"' + "\n",
            "neg = -3\nbig = 1_000\n",
        ]
        for text in samples:
            with self.subTest(text=text):
                self.assertEqual(tomli.loads(text), _minitoml.loads(text))


class TestCli(unittest.TestCase):
    def _run(self, argv):
        from hosas.cli import main
        import io
        import contextlib

        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            code = main(argv)
        return code, buffer.getvalue()

    def test_show(self):
        code, out = self._run(["show", "-g", PROFILE, "-b", BINDS, "-c", CONFIG])
        self.assertEqual(code, 0)
        self.assertIn("PrimaryFire", out)
        self.assertIn("Joy_POV1Up", out)

    def test_chain_format_matches_the_brief(self):
        code, out = self._run(
            ["show", "-g", PROFILE, "-b", BINDS, "-c", CONFIG, "-f", "chain"]
        )
        self.assertIn("->", out)
        self.assertIn("LateralThrust", out)

    def test_csv_and_json(self):
        _, csv_out = self._run(
            ["show", "-g", PROFILE, "-b", BINDS, "-c", CONFIG, "-f", "csv"]
        )
        self.assertIn("mode,device,physical", csv_out)
        _, json_out = self._run(
            ["show", "-g", PROFILE, "-b", BINDS, "-c", CONFIG, "-f", "json"]
        )
        self.assertIn('"elite_key"', json_out)

    def test_orphans(self):
        code, out = self._run(["orphans", "-g", PROFILE, "-b", BINDS, "-c", CONFIG])
        self.assertEqual(code, 0)
        self.assertIn("wasted inputs", out)
        self.assertIn("dead binds", out)

    def test_validate_exit_code_zero_on_clean_files(self):
        code, out = self._run(
            ["validate", "-g", PROFILE, "-b", BINDS, "-c", CONFIG,
             "--no-bindings-dir"]
        )
        self.assertEqual(code, 0)

    def test_selftest(self):
        code, out = self._run(["selftest", "-g", PROFILE, "-b", BINDS, "-c", CONFIG])
        self.assertEqual(code, 0, out)
        self.assertIn("Round trip clean", out)


if __name__ == "__main__":
    unittest.main(verbosity=2)
