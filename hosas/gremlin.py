"""Read and write Joystick Gremlin R15 profiles (profile version 14).

Two format rules matter enough to repeat here, because breaking either one
produces an unhelpful fatal error inside Gremlin rather than a parse message:

1. Top-level children must appear in this order:
       inputs, settings, logical-device, library, modes, scripts, devices
   A missing <settings> node gives "Missing settings node in profile".

2. The property tag is <name>, not <n>.

An <input> does not itself say where it goes. It points at a root action by
UUID; the root action points at a map-to-vjoy action by UUID; that action
holds the vJoy device/input. Reading the mapping means walking that chain.
"""

from __future__ import annotations

import uuid
import xml.etree.ElementTree as ET
from typing import Optional

from .files import replacing
from .model import (
    GremlinMapping,
    GremlinProfile,
    PhysicalInput,
    VJoyTarget,
)

PROFILE_VERSION = "14"

TOP_LEVEL_ORDER = [
    "inputs",
    "settings",
    "logical-device",
    "library",
    "modes",
    "scripts",
    "devices",
]

DEFAULT_SETTINGS = {
    "startup-mode": "Use Heuristic",
    "macro-default-delay": "0.05",
}


class GremlinFormatError(Exception):
    """The profile is structurally wrong in a way we refuse to guess about."""


# --------------------------------------------------------------------------
# Reading
# --------------------------------------------------------------------------


def _properties(action_el: ET.Element) -> dict:
    """Collect <property><name>k</name><value>v</value></property> pairs."""
    out = {}
    for prop in action_el.findall("property"):
        name_el = prop.find("name")
        # Tolerate the <n> variant some hand-edited profiles end up with, so
        # we can at least report on them rather than silently seeing nothing.
        if name_el is None:
            name_el = prop.find("n")
        if name_el is None or not (name_el.text or "").strip():
            continue
        value_el = prop.find("value")
        value = (value_el.text or "").strip() if value_el is not None else ""
        out[name_el.text.strip()] = value
    return out


def _text(parent: ET.Element, tag: str, default: str = "") -> str:
    el = parent.find(tag)
    if el is None or el.text is None:
        return default
    return el.text.strip()


def parse_profile(path: str) -> GremlinProfile:
    """Parse a Gremlin profile into physical -> vJoy mappings."""
    try:
        tree = ET.parse(path)
    except ET.ParseError as exc:
        raise GremlinFormatError(f"{path}: not well-formed XML: {exc}") from exc

    root = tree.getroot()
    if root.tag != "profile":
        raise GremlinFormatError(
            f"{path}: root element is <{root.tag}>, expected <profile>"
        )

    profile = GremlinProfile(version=root.get("version", ""), path=path)
    profile.top_level_order = [child.tag for child in root]

    # Library: id -> element, so we can walk root-action -> map-to-vjoy.
    library = {}
    lib_el = root.find("library")
    if lib_el is not None:
        for action in lib_el.findall("action"):
            aid = action.get("id")
            if aid:
                library[aid] = action

    settings_el = root.find("settings")
    if settings_el is not None:
        for child in settings_el:
            profile.settings[child.tag] = (child.text or "").strip()

    modes_el = root.find("modes")
    if modes_el is not None:
        modes = [(m.text or "").strip() for m in modes_el.findall("mode")]
        profile.modes = [m for m in modes if m] or ["Default"]

    devices_el = root.find("devices")
    if devices_el is not None:
        for dev in devices_el.findall("device"):
            did = _text(dev, "device-id")
            if did:
                profile.devices[did] = _text(dev, "device-name")

    inputs_el = root.find("inputs")
    if inputs_el is None:
        raise GremlinFormatError(f"{path}: no <inputs> node")

    for inp in inputs_el.findall("input"):
        device_id = _text(inp, "device-id")
        input_type = _text(inp, "input-type")
        mode = _text(inp, "mode", "Default")
        raw_id = _text(inp, "input-id")
        try:
            input_id = int(raw_id)
        except ValueError:
            raise GremlinFormatError(
                f"{path}: <input-id>{raw_id}</input-id> is not an integer"
            ) from None

        physical = PhysicalInput(device_id, input_type, input_id, mode)

        cfg = inp.find("action-configuration")
        root_id = _text(cfg, "root-action") if cfg is not None else ""
        if not root_id or root_id not in library:
            profile.unmapped.append((physical, "no root action in library"))
            continue

        mappings = _mappings_from_root(physical, root_id, library)
        if not mappings:
            profile.unmapped.append((physical, "root action has no map-to-vjoy"))
        else:
            profile.mappings.extend(mappings)
            if len(mappings) > 1:
                # Gremlin applies all of them. Keeping only the first is how a
                # mapping vanishes without anyone noticing.
                profile.fan_outs.append(
                    (physical, [m.target for m in mappings])
                )

    return profile


def _mappings_from_root(
    physical: PhysicalInput, root_id: str, library: dict
) -> list:
    """Every map-to-vjoy action reachable from this root action."""
    root_action = library[root_id]
    child_ids = [
        (c.text or "").strip()
        for c in root_action.findall("./actions/action-id")
        if (c.text or "").strip()
    ]

    found = []
    for child_id in child_ids:
        action = library.get(child_id)
        if action is None or action.get("type") != "map-to-vjoy":
            continue
        props = _properties(action)
        try:
            target = VJoyTarget(
                device_id=int(props.get("vjoy-device-id", "1")),
                input_type=props.get("vjoy-input-type", physical.input_type),
                input_id=int(props["vjoy-input-id"]),
            )
        except (KeyError, ValueError):
            continue
        found.append(
            GremlinMapping(
                physical=physical,
                target=target,
                root_action_id=root_id,
                map_action_id=child_id,
                axis_mode=props.get("axis-mode", "absolute"),
                axis_scaling=props.get("axis-scaling", "1.0"),
                button_inverted=props.get("button-inverted", "False"),
            )
        )
    return found


# --------------------------------------------------------------------------
# Writing
# --------------------------------------------------------------------------


def _prop(parent: ET.Element, ptype: str, name: str, value: str) -> None:
    prop = ET.SubElement(parent, "property", {"type": ptype})
    ET.SubElement(prop, "name").text = name
    ET.SubElement(prop, "value").text = value


def build_profile_xml(
    mappings,
    devices: dict,
    modes=None,
    settings=None,
    version: str = PROFILE_VERSION,
    uuid_factory=None,
) -> ET.Element:
    """Build a complete <profile> element from mappings.

    ``mappings`` is a list of GremlinMapping. Existing action UUIDs are reused
    where they are unique; anything that would collide gets a fresh one, because
    two <action> elements sharing an id is a malformed profile. Pass a
    ``uuid_factory`` to mint fresh ids for everything.

    Several mappings for the same physical input are written as ONE <input>
    whose root action lists every map-to-vjoy action, which is how Gremlin
    represents one control driving several virtual inputs.
    """
    new_uuid = uuid_factory or (lambda: str(uuid.uuid4()))
    modes = list(modes or ["Default"])
    settings = dict(settings or DEFAULT_SETTINGS)
    reuse_ids = uuid_factory is None

    root = ET.Element("profile", {"version": version})
    inputs_el = ET.SubElement(root, "inputs")
    library_el_actions = []

    used_ids = set()

    def claim(existing: str) -> str:
        """Reuse an id when it is safe, otherwise mint one. Never collide."""
        candidate = existing if (reuse_ids and existing) else ""
        if not candidate or candidate in used_ids:
            candidate = new_uuid()
            while candidate in used_ids:  # pragma: no cover - uuid4 collision
                candidate = new_uuid()
        used_ids.add(candidate)
        return candidate

    grouped = {}
    for mapping in mappings:
        grouped.setdefault(mapping.physical.key(), []).append(mapping)

    for group in grouped.values():
        phys = group[0].physical
        root_id = claim(group[0].root_action_id)
        map_ids = [claim(m.map_action_id) for m in group]

        inp = ET.SubElement(inputs_el, "input")
        ET.SubElement(inp, "device-id").text = phys.device_id
        ET.SubElement(inp, "input-type").text = phys.input_type
        ET.SubElement(inp, "mode").text = phys.mode
        ET.SubElement(inp, "input-id").text = str(phys.input_id)
        cfg = ET.SubElement(inp, "action-configuration")
        ET.SubElement(cfg, "root-action").text = root_id
        ET.SubElement(cfg, "behavior").text = phys.input_type

        library_el_actions.append((root_id, map_ids, group))

    settings_el = ET.SubElement(root, "settings")
    for key in ("startup-mode", "macro-default-delay"):
        if key in settings:
            ET.SubElement(settings_el, key).text = settings[key]
    for key, value in settings.items():
        if key not in ("startup-mode", "macro-default-delay"):
            ET.SubElement(settings_el, key).text = value

    ET.SubElement(root, "logical-device")

    library_el = ET.SubElement(root, "library")
    for root_id, map_ids, group in library_el_actions:
        root_action = ET.SubElement(
            library_el, "action", {"id": root_id, "type": "root"}
        )
        actions_el = ET.SubElement(root_action, "actions")
        for map_id in map_ids:
            ET.SubElement(actions_el, "action-id").text = map_id
        _prop(root_action, "string", "action-label", "Root")
        _prop(root_action, "activation-mode", "activation-mode", "disallowed")

        for map_id, mapping in zip(map_ids, group):
            map_action = ET.SubElement(
                library_el, "action", {"id": map_id, "type": "map-to-vjoy"}
            )
            target = mapping.target
            _prop(map_action, "int", "vjoy-device-id", str(target.device_id))
            _prop(map_action, "int", "vjoy-input-id", str(target.input_id))
            _prop(map_action, "input_type", "vjoy-input-type", target.input_type)
            if target.input_type == "axis":
                _prop(map_action, "axis_mode", "axis-mode", mapping.axis_mode)
                _prop(map_action, "float", "axis-scaling", mapping.axis_scaling)
            elif target.input_type == "button":
                _prop(map_action, "bool", "button-inverted", mapping.button_inverted)
            _prop(map_action, "string", "action-label", "Map to vJoy")
            _prop(map_action, "activation-mode", "activation-mode", "both")

    modes_el = ET.SubElement(root, "modes")
    for mode in modes:
        ET.SubElement(modes_el, "mode").text = mode

    ET.SubElement(root, "scripts")

    devices_el = ET.SubElement(root, "devices")
    for did, name in devices.items():
        dev = ET.SubElement(devices_el, "device")
        ET.SubElement(dev, "device-id").text = did
        ET.SubElement(dev, "device-name").text = name

    _assert_top_level_order(root)
    return root


def _assert_top_level_order(root: ET.Element) -> None:
    tags = [child.tag for child in root]
    if tags != TOP_LEVEL_ORDER:
        raise GremlinFormatError(
            "refusing to write a profile with out-of-order top-level nodes: "
            f"got {tags}, need {TOP_LEVEL_ORDER}"
        )


def serialise(root: ET.Element) -> str:
    ET.indent(root, space="    ")
    body = ET.tostring(root, encoding="unicode")
    return '<?xml version="1.0" ?>\n' + body + "\n"


def write_profile(path: str, root: ET.Element) -> None:
    with replacing(path, newline="\n") as handle:
        handle.write(serialise(root))
