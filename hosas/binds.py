"""Read and write Elite Dangerous .binds files.

Shape of the format:

    <Root PresetName="HOSAS" MajorVersion="3" MinorVersion="0">
      <RollAxis>                                    <- analogue
        <Binding Device="vJoy" Key="Joy_RXAxis" />
        <Inverted Value="0" />
        <Deadzone Value="0.00000000" />
      </RollAxis>
      <PrimaryFire>                                 <- digital
        <Primary Device="vJoy" Key="Joy_12" />
        <Secondary Device="{NoDevice}" Key="" />
      </PrimaryFire>
      <MouseSensitivity Value="1.00000000" />       <- plain setting
    </Root>

Writing is deliberately template-preserving: we copy the existing file and
edit only the elements we manage. A .binds file that loses elements Elite
expects is discarded wholesale by the game, with no error shown, so building
one from scratch is a worse trade than editing one in place.
"""

from __future__ import annotations

import copy
import os
import re
import xml.etree.ElementTree as ET
from typing import Optional

from .files import replacing
from .model import (
    DEFAULT_VJOY_ALIASES,
    EliteBinding,
    EliteBinds,
    UNBOUND_DEVICES,
    parse_elite_key,
)

NO_DEVICE = "{NoDevice}"
AXIS_SLOT = "Binding"
DIGITAL_SLOTS = ("Primary", "Secondary")

#: HOSAS.3.0.binds -> ("HOSAS", "3", "0")
_FILENAME_RE = re.compile(r"^(?P<stem>.+?)\.(?P<major>\d+)\.(?P<minor>\d+)\.binds$", re.I)


class BindsFormatError(Exception):
    pass


# --------------------------------------------------------------------------
# Reading
# --------------------------------------------------------------------------


def parse_binds(path: str) -> EliteBinds:
    try:
        tree = ET.parse(path)
    except ET.ParseError as exc:
        raise BindsFormatError(f"{path}: not well-formed XML: {exc}") from exc

    root = tree.getroot()
    if root.tag != "Root":
        raise BindsFormatError(f"{path}: root element is <{root.tag}>, expected <Root>")

    binds = EliteBinds(
        path=path,
        preset_name=root.get("PresetName"),
        major_version=root.get("MajorVersion"),
        minor_version=root.get("MinorVersion"),
        tree=tree,
    )

    seen = {}
    for element in root:
        name = element.tag
        binds.functions.append(name)
        seen[name] = seen.get(name, 0) + 1
        if seen[name] == 2:
            binds.duplicate_functions.append(name)

        for slot in (AXIS_SLOT,) + DIGITAL_SLOTS:
            slot_el = element.find(slot)
            if slot_el is None:
                continue
            device = (slot_el.get("Device") or "").strip()
            key = (slot_el.get("Key") or "").strip()
            if device.lower() in UNBOUND_DEVICES and not key:
                continue
            binds.bindings.append(
                EliteBinding(
                    function=name,
                    slot=slot,
                    device=device,
                    key=key,
                    device_index=_int_attr(slot_el.get("DeviceIndex")),
                    inverted=_value_bool(element.find("Inverted")),
                    deadzone=_value_str(element.find("Deadzone")),
                    toggle_on=_value_str(element.find("ToggleOn")),
                    parsed=parse_elite_key(key),
                )
            )

    return binds


def _int_attr(raw: Optional[str]) -> int:
    try:
        return int(str(raw).strip()) if raw not in (None, "") else 0
    except ValueError:
        return 0


def _value_str(el: Optional[ET.Element]) -> Optional[str]:
    if el is None:
        return None
    return el.get("Value")


def _value_bool(el: Optional[ET.Element]) -> Optional[bool]:
    raw = _value_str(el)
    if raw is None:
        return None
    return raw.strip() not in ("0", "", "false", "False")


# --------------------------------------------------------------------------
# Filenames and preset names
# --------------------------------------------------------------------------


def split_filename(path: str):
    """Return (stem, major, minor) for a .binds path, or (stem, None, None)."""
    base = os.path.basename(path)
    m = _FILENAME_RE.match(base)
    if m:
        return m.group("stem"), m.group("major"), m.group("minor")
    if base.lower().endswith(".binds"):
        return base[: -len(".binds")], None, None
    return base, None, None


#: Elite renamed the flight axes when it added the "alternate flight values"
#: (2.x); a 1.x preset still says RollAxis, a 3.0/4.0 preset says RollAxisRaw.
#: Everything else kept its name.
LEGACY_TO_MODERN = {
    "RollAxis": "RollAxisRaw",
    "PitchAxis": "PitchAxisRaw",
    "YawAxis": "YawAxisRaw",
    "LateralThrust": "LateralThrustRaw",
    "VerticalThrust": "VerticalThrustRaw",
}
MODERN_TO_LEGACY = {v: k for k, v in LEGACY_TO_MODERN.items()}


def schema_of(binds) -> dict:
    """What generation of Elite wrote this preset, judged by its contents.

    Elite loads legacy (1.x) presets in a compatibility mode and saves them
    back in the same shape - without DeviceIndex, so two same-named devices
    collapse into one. Only a 3.0/4.0-shaped preset can tell them apart.
    """
    names = set(binds.functions)
    modern = "RollAxisRaw" in names or "KeyboardLayout" in names or "TargetWingman0" in names
    odyssey = any(n.startswith("Humanoid") for n in names)
    version = f"{binds.major_version}.{binds.minor_version}" if binds.major_version else None
    if odyssey or (binds.major_version == "4"):
        gen = "4.0"
    elif modern:
        gen = "3.0" if binds.major_version in (None, "3") else version or "3.0"
    else:
        gen = "legacy"
    return {
        "generation": gen, "version": version, "elements": len(names),
        "device_index_capable": gen != "legacy",
        "note": ("legacy 1.x-shaped preset: Elite keeps it in compatibility mode and never writes "
                 "DeviceIndex, so two vJoy devices merge - rebase on a 4.0 template"
                 if gen == "legacy" else ""),
    }


def adapt_functions(desired, template) -> list:
    """Rename bindings so they exist in ``template``'s schema: a legacy
    RollAxis lands on RollAxisRaw in a 3.0/4.0 template and vice versa.
    Functions the template lacks are kept (the writer appends them)."""
    have = set(template.functions)
    out = []
    for b in desired:
        fn = b.function
        if fn not in have:
            alt = LEGACY_TO_MODERN.get(fn) or MODERN_TO_LEGACY.get(fn)
            if alt and alt in have:
                b = EliteBinding(**{**b.__dict__, "function": alt})
        out.append(b)
    return out


def default_bindings_dir() -> Optional[str]:
    """%LOCALAPPDATA%\\Frontier Developments\\Elite Dangerous\\Options\\Bindings"""
    local = os.environ.get("LOCALAPPDATA")
    if not local:
        return None
    path = os.path.join(
        local, "Frontier Developments", "Elite Dangerous", "Options", "Bindings"
    )
    return path if os.path.isdir(path) else None


# --------------------------------------------------------------------------
# Writing
# --------------------------------------------------------------------------


def _ensure_child(parent: ET.Element, tag: str) -> ET.Element:
    el = parent.find(tag)
    if el is None:
        el = ET.SubElement(parent, tag)
    return el


def write_binds(
    template: EliteBinds,
    desired,
    out_path: str,
    preset_name: Optional[str] = None,
    major: Optional[str] = None,
    minor: Optional[str] = None,
    vjoy_device: str = "vJoy",
    vjoy_aliases=DEFAULT_VJOY_ALIASES,
    clear_unlisted: bool = True,
) -> str:
    """Write a .binds file based on ``template`` with ``desired`` applied.

    ``desired`` is a list of EliteBinding. Any element in the template that is
    currently bound to the vJoy device but is not in ``desired`` is reset to
    {NoDevice} when ``clear_unlisted`` is true, so stale binds cannot survive a
    renumbering. Every other element is copied through untouched.

    The PresetName written always matches the output filename stem, because a
    mismatch makes Elite ignore the preset.
    """
    if template.tree is None:
        raise BindsFormatError("template has no parsed tree to write from")

    stem, file_major, file_minor = split_filename(out_path)
    preset_name = preset_name or stem
    if preset_name != stem:
        raise BindsFormatError(
            f"PresetName {preset_name!r} must match filename stem {stem!r}; "
            "Elite ignores presets whose name and filename disagree"
        )
    major = major or file_major or template.major_version or "3"
    minor = minor or file_minor or template.minor_version or "0"

    tree = copy.deepcopy(template.tree)
    root = tree.getroot()
    root.set("PresetName", preset_name)
    root.set("MajorVersion", str(major))
    root.set("MinorVersion", str(minor))

    wanted = {}
    for binding in desired:
        wanted[(binding.function, binding.slot)] = binding
    # DeviceIndex is only written when it carries information (two vJoy
    # devices in play); a single-device file stays byte-for-byte familiar.
    write_index = any(getattr(b, "device_index", 0) for b in desired)

    # First pass: clear every vJoy binding we are not about to rewrite.
    if clear_unlisted:
        for element in root:
            for slot in (AXIS_SLOT,) + DIGITAL_SLOTS:
                slot_el = element.find(slot)
                if slot_el is None:
                    continue
                device = (slot_el.get("Device") or "").strip().lower()
                if device not in vjoy_aliases:
                    continue
                if (element.tag, slot) in wanted:
                    continue
                slot_el.set("Device", NO_DEVICE)
                slot_el.set("Key", "")
                slot_el.attrib.pop("DeviceIndex", None)

    # Second pass: apply what we want.
    missing = []
    for (function, slot), binding in wanted.items():
        element = root.find(function)
        if element is None:
            element = ET.SubElement(root, function)
            missing.append(function)
        slot_el = _ensure_child(element, slot)
        # Attribute order as Elite writes it: Device, DeviceIndex, Key.
        attrs = {"Device": binding.device or vjoy_device}
        if write_index:
            attrs["DeviceIndex"] = str(int(getattr(binding, "device_index", 0) or 0))
        attrs["Key"] = binding.key
        slot_el.attrib.clear()
        slot_el.attrib.update(attrs)

        if slot == AXIS_SLOT:
            inverted = _ensure_child(element, "Inverted")
            inverted.set("Value", "1" if binding.inverted else "0")
            deadzone = _ensure_child(element, "Deadzone")
            deadzone.set("Value", binding.deadzone or "0.00000000")
            # Elite writes the sibling slots in a fixed order; keep them tidy.
            _order_children(element, ["Binding", "Inverted", "Deadzone"])
        else:
            # A digital function must carry both slots or Elite may drop it.
            other = "Secondary" if slot == "Primary" else "Primary"
            if element.find(other) is None:
                sib = ET.SubElement(element, other)
                sib.set("Device", NO_DEVICE)
                sib.set("Key", "")
            if binding.toggle_on is not None:
                _ensure_child(element, "ToggleOn").set("Value", binding.toggle_on)
            _order_children(element, ["Primary", "Secondary", "ToggleOn"])

    _write_tree(tree, out_path)
    return out_path


def _order_children(element: ET.Element, order) -> None:
    ranked = sorted(
        list(element),
        key=lambda c: (order.index(c.tag) if c.tag in order else len(order)),
    )
    for child in list(element):
        element.remove(child)
    for child in ranked:
        element.append(child)


def _write_tree(tree: ET.ElementTree, out_path: str) -> None:
    root = tree.getroot()
    ET.indent(root, space="\t")
    body = ET.tostring(root, encoding="unicode")
    # Elite writes its own .binds files with CRLF line endings. Matching that
    # keeps a generated file byte-for-byte conventional with the game's own.
    with replacing(out_path, newline="\r\n") as handle:
        handle.write('<?xml version="1.0" encoding="UTF-8" ?>\n')
        handle.write(body)
        handle.write("\n")


def function_kinds(binds) -> dict:
    """name -> 'axis' | 'digital' | 'setting' for every element in the file."""
    out = {}
    if binds.tree is None:
        return out
    for element in binds.tree.getroot():
        if element.find(AXIS_SLOT) is not None:
            out[element.tag] = "axis"
        elif element.find("Primary") is not None:
            out[element.tag] = "digital"
        else:
            out[element.tag] = "setting"
    return out


def scan_bindings_dir(directory: str):
    """Parse every .binds file in a directory. Returns list of (path, binds, error)."""
    results = []
    if not os.path.isdir(directory):
        return results
    for name in sorted(os.listdir(directory)):
        if not name.lower().endswith(".binds"):
            continue
        path = os.path.join(directory, name)
        try:
            results.append((path, parse_binds(path), None))
        except (BindsFormatError, OSError) as exc:
            results.append((path, None, str(exc)))
    return results
