"""Validation rules.

The rules exist because each of these failures is silent somewhere:
a 9th axis is dropped by vJoy, a duplicate target makes two sticks fight,
button 33 simply never fires in Elite, and a dead bind looks correct in the
menu right up until you press it in combat.
"""

from __future__ import annotations

from collections import defaultdict

from .model import (
    ERROR,
    INFO,
    MAX_VJOY_AXES,
    MAX_VJOY_BUTTONS,
    MAX_VJOY_POVS,
    UNBOUND_DEVICES,
    WARNING,
    Issue,
)
from .binds import split_filename


def _context(function: str) -> str:
    """Rough grouping so two binds that can never be live together are not
    reported as conflicting with each other."""
    name = function
    if name.startswith("UI_"):
        # Menu navigation. Sharing a hat between UI_Up and a ship function is
        # the standard HOTAS pattern: the menu context wins while a panel is
        # open, so it is not a conflict Elite will actually suffer from.
        return "Menu"
    if name.endswith("_Landing"):
        return "Landing"
    if name.startswith("Humanoid"):
        return "OnFoot"
    if "Buggy" in name or name.startswith("Drive"):
        return "SRV"
    if name.startswith("MultiCrew"):
        return "MultiCrew"
    if name.startswith("Cam") or "FreeCam" in name or name.startswith("Photo"):
        return "Camera"
    if name.startswith("Galaxy") or name.startswith("System") or name.endswith("Map"):
        return "Map"
    if name.startswith("Fighter") or name.startswith("Order"):
        return "Fighter"
    return "Ship"


# --------------------------------------------------------------------------
# Gremlin-side rules
# --------------------------------------------------------------------------


def validate_profile_structure(profile) -> list:
    """The two shapes that make Gremlin die with an unhelpful fatal error.

    Checked on read as well as on write: a profile that arrived from anywhere
    else - a backup, a hand edit, an older Gremlin - can be in either state,
    and the tool should say so before the user opens it in Gremlin.
    """
    from .gremlin import TOP_LEVEL_ORDER

    issues = []
    order = list(getattr(profile, "top_level_order", []))
    if not order:
        return issues

    if "settings" not in order:
        issues.append(
            Issue(
                ERROR,
                "NO_SETTINGS_NODE",
                "the profile has no <settings> node",
                'Gremlin fails with "Missing settings node in profile". Add '
                "<settings><startup-mode>Use Heuristic</startup-mode>"
                "<macro-default-delay>0.05</macro-default-delay></settings> "
                "between <inputs> and <logical-device>.",
            )
        )

    known = [tag for tag in order if tag in TOP_LEVEL_ORDER]
    expected = [tag for tag in TOP_LEVEL_ORDER if tag in known]
    if known != expected:
        issues.append(
            Issue(
                ERROR,
                "TOP_LEVEL_ORDER",
                "top-level nodes are out of order: " + ", ".join(order),
                "Gremlin requires exactly: " + ", ".join(TOP_LEVEL_ORDER)
                + ". Run 'generate' to rewrite the profile in the right order.",
            )
        )

    unknown = [tag for tag in order if tag not in TOP_LEVEL_ORDER]
    if unknown:
        issues.append(
            Issue(
                WARNING,
                "UNKNOWN_TOP_LEVEL",
                f"unrecognised top-level node(s): {', '.join(unknown)}",
                "These are not part of the profile format this tool knows and "
                "would be dropped if the profile is regenerated.",
            )
        )

    declared = set(getattr(profile, "devices", {}))
    used = {m.physical.device_id for m in getattr(profile, "mappings", [])}
    undeclared = sorted(used - declared)
    for guid in undeclared:
        issues.append(
            Issue(
                WARNING,
                "DEVICE_UNDECLARED",
                f"input device {guid} is used but not listed in the profile's "
                "own <devices> block",
                "Gremlin may not resolve the device when the profile loads.",
            )
        )

    for physical, targets in getattr(profile, "fan_outs", []):
        names = ", ".join(t.label() for t in targets)
        issues.append(
            Issue(
                INFO,
                "FAN_OUT",
                f"{physical.short()} drives {len(targets)} vJoy inputs: {names}",
                "Intentional in Gremlin, but worth knowing: one press moves "
                "several virtual inputs at once.",
            )
        )

    return issues


def validate_mappings(mappings, config) -> list:
    """Rules that apply to the physical -> vJoy half of the chain."""
    issues = []

    # --- which vJoy devices may be targeted ---------------------------------
    # One per stick is the design (Elite's 8-axis / 32-button limits are per
    # device). Anything outside the configured set is a typo or a stale file.
    vjoy_devices = {m.target.device_id for m in mappings}
    allowed = set(config.vjoy_ids()) if hasattr(config, "vjoy_ids") else {getattr(config, "vjoy_device_id", 1)}
    stray = sorted(vjoy_devices - allowed)
    if stray:
        issues.append(
            Issue(
                ERROR,
                "VJOY_DEVICE",
                f"mappings target vJoy device(s) {stray}, but hosas.toml only "
                f"knows {sorted(allowed)}",
                "Set `vjoy = N` on the [[devices]] entry that should use it, or "
                "fix the profile. Elite tells vJoy devices apart by DeviceIndex.",
            )
        )
    if len(vjoy_devices) > 1 and hasattr(config, "twins"):
        for pair in config.twins():
            if set(pair) & vjoy_devices:
                issues.append(
                    Issue(
                        WARNING,
                        "VJOY_TWINS",
                        f"vJoy devices {pair} have identical capabilities "
                        f"({config.vjoy_axes} axes, {config.buttons_for(pair[0])} buttons, "
                        f"{config.povs_for(pair[0])} POVs)",
                        "Elite identifies a device by VID/PID plus capabilities and merges twins into "
                        "one. Give device 2 a different button count (31) in vJoyConf and set "
                        "[vjoy.buttons_per_device] to match (the app's vJoy setup does both).",
                    )
                )
    if len(vjoy_devices) > 1 and hasattr(config, "elite_index_for"):
        seen_idx = {}
        for dev in sorted(vjoy_devices):
            idx = config.elite_index_for(dev)
            if idx in seen_idx:
                issues.append(
                    Issue(
                        ERROR,
                        "ELITE_INDEX",
                        f"vJoy devices {seen_idx[idx]} and {dev} both map to Elite "
                        f"DeviceIndex {idx}",
                        "Fix [vjoy.elite_index] in hosas.toml - each device needs its own.",
                    )
                )
            seen_idx[idx] = dev

    # --- axis budget: a vJoy device has exactly 8 axes, no more -------------
    axes_by_scope = defaultdict(set)
    for mapping in mappings:
        if mapping.target.input_type != "axis":
            continue
        scope = (mapping.target.device_id, mapping.physical.mode)
        axes_by_scope[scope].add(mapping.target.input_id)

    for (device_id, mode), used in sorted(axes_by_scope.items()):
        limit = min(getattr(config, "vjoy_axes", MAX_VJOY_AXES), MAX_VJOY_AXES)
        if len(used) > limit:
            overflow = sorted(used)[limit:]
            issues.append(
                Issue(
                    ERROR,
                    "AXIS_LIMIT",
                    f"vJoy {device_id} mode '{mode}': {len(used)} axes assigned, "
                    f"the device has {limit}",
                    "A vJoy device supports exactly X, Y, Z, Rx, Ry, Rz, Slider, "
                    f"Dial. Assignments beyond that are dropped: {overflow}. "
                    "Two sticks have 16 physical axes; only 8 can be routed.",
                )
            )
        out_of_range = sorted(i for i in used if i < 1 or i > MAX_VJOY_AXES)
        if out_of_range:
            issues.append(
                Issue(
                    ERROR,
                    "AXIS_INDEX",
                    f"vJoy axis index out of range 1-{MAX_VJOY_AXES}: {out_of_range}",
                )
            )

    # --- one physical input per vJoy target ---------------------------------
    by_target = defaultdict(list)
    for mapping in mappings:
        by_target[(mapping.physical.mode, mapping.target.key())].append(mapping)
    for (mode, tkey), group in sorted(by_target.items()):
        if len(group) < 2:
            continue
        who = ", ".join(config.describe(m.physical) for m in group)
        issues.append(
            Issue(
                ERROR,
                "DUP_TARGET",
                f"mode '{mode}': {group[0].target.label()} is driven by "
                f"{len(group)} physical inputs",
                f"{who} - they will fight each other on the same virtual input.",
            )
        )

    # --- vJoy button and POV ranges, per device -----------------------------
    dev_tag = (lambda d: f"vJoy {d}: ") if len(vjoy_devices) > 1 else (lambda d: "")
    for device_id in sorted(vjoy_devices):
        button_ids = sorted(
            {m.target.input_id for m in mappings
             if m.target.input_type == "button" and m.target.device_id == device_id}
        )
        if button_ids:
            limit = (config.buttons_for(device_id) if hasattr(config, "buttons_for")
                     else getattr(config, "vjoy_buttons", MAX_VJOY_BUTTONS))
            limit = min(limit, MAX_VJOY_BUTTONS)
            bad = [b for b in button_ids if b < 1 or b > limit]
            if bad:
                issues.append(
                    Issue(
                        ERROR,
                        "BUTTON_INDEX",
                        f"{dev_tag(device_id)}vJoy button index outside 1-{limit}: {bad}",
                    )
                )
            elite_limit = getattr(config, "elite_button_limit", 32)
            above = [b for b in button_ids if b > elite_limit]
            if above:
                issues.append(
                    Issue(
                        WARNING,
                        "BUTTON_32",
                        f"{dev_tag(device_id)}{len(above)} buttons above {elite_limit}: {above}",
                        "Elite reliably reads only the first 32 buttons of a device. "
                        "Bindings on higher buttons may never fire.",
                    )
                )

        pov_ids = sorted(
            {m.target.input_id for m in mappings
             if m.target.input_type == "hat" and m.target.device_id == device_id}
        )
        if pov_ids:
            configured = (config.povs_for(device_id) if hasattr(config, "povs_for")
                          else getattr(config, "vjoy_povs", MAX_VJOY_POVS))
            configured = min(configured, MAX_VJOY_POVS)
            bad = [p for p in pov_ids if p < 1 or p > configured]
            if bad:
                issues.append(
                    Issue(
                        ERROR,
                        "POV_INDEX",
                        f"{dev_tag(device_id)}hat mapped to POV {bad}, but vJoy device "
                        f"{device_id} is configured for {configured} POV hat(s)",
                        "Raise vjoy.povs (or vjoy.povs_per_device) in hosas.toml to match "
                        "the vJoy device configuration, or remap the hat.",
                    )
                )

    # --- physical input ranges ---------------------------------------------
    unknown_devices = set()
    for mapping in mappings:
        phys = mapping.physical
        spec = config.device_for(phys.device_id)
        if not spec.described:
            unknown_devices.add(phys.device_id)
        caps = {"axis": spec.axes, "button": spec.buttons, "hat": spec.hats}
        cap = caps.get(phys.input_type)
        if cap is None:
            issues.append(
                Issue(
                    ERROR,
                    "INPUT_TYPE",
                    f"unknown input type '{phys.input_type}' on {spec.role}",
                )
            )
        elif phys.input_id < 1 or phys.input_id > cap:
            issues.append(
                Issue(
                    ERROR,
                    "PHYS_RANGE",
                    f"{config.describe(phys)} is outside 1-{cap} for "
                    f"{phys.input_type}s on {spec.role}",
                )
            )

    for guid in sorted(unknown_devices):
        issues.append(
            Issue(
                INFO,
                "DEVICE_UNKNOWN",
                f"device {guid} is not described in hosas.toml",
                "Add it under [[devices]] to get role names and exact input "
                "range checks instead of defaults.",
            )
        )

    return issues


# --------------------------------------------------------------------------
# Elite-side rules
# --------------------------------------------------------------------------


def validate_binds(binds, config, present_devices=None) -> list:
    issues = []
    if binds is None:
        return issues

    stem, major, minor = split_filename(binds.path)
    if not binds.preset_name:
        issues.append(
            Issue(
                WARNING,
                "NO_PRESET_NAME",
                f"{stem}.binds has no PresetName attribute on <Root>",
                "Elite matches the file to its preset by name. Add "
                f'PresetName="{stem}" or save the preset from inside the game.',
            )
        )
    elif binds.preset_name != stem:
        issues.append(
            Issue(
                ERROR,
                "PRESET_MISMATCH",
                f"PresetName is '{binds.preset_name}' but the filename stem is "
                f"'{stem}'",
                "Elite ignores presets whose name and filename disagree. Rename "
                f"the file to {binds.preset_name}.{major or '3'}.{minor or '0'}"
                ".binds, or change PresetName.",
            )
        )

    for name in binds.duplicate_functions:
        issues.append(
            Issue(
                ERROR,
                "DUP_FUNCTION",
                f"function <{name}> appears more than once in the binds file",
                "Elite reads one of them; which one is not defined.",
            )
        )

    # Same vJoy key driving two functions that can be live at the same time.
    # Joy_1 on DeviceIndex 0 and Joy_1 on DeviceIndex 1 are different inputs.
    by_key = defaultdict(list)
    indexes = {getattr(b, "device_index", 0) or 0 for b in binds.vjoy_bindings(config.vjoy_aliases)}
    for binding in binds.vjoy_bindings(config.vjoy_aliases):
        idx = getattr(binding, "device_index", 0) or 0
        by_key[(_context(binding.function), idx, binding.key)].append(binding)
    for (context, idx, key), group in sorted(by_key.items()):
        functions = sorted({b.function for b in group})
        if len(functions) > 1:
            where = f"{key} (DeviceIndex {idx})" if len(indexes) > 1 else key
            issues.append(
                Issue(
                    WARNING,
                    "KEY_CONFLICT",
                    f"{where} is bound to {len(functions)} {context} functions: "
                    f"{', '.join(functions)}",
                    "Pressing it triggers all of them.",
                )
            )

    if present_devices is not None:
        absent = sorted(
            d
            for d in binds.devices_referenced()
            if d.lower() not in UNBOUND_DEVICES
            and d.lower() not in present_devices
        )
        if absent:
            issues.append(
                Issue(
                    WARNING,
                    "ABSENT_DEVICE",
                    f"binds reference device(s) not present: {', '.join(absent)}",
                    "A binding whose device is missing at launch can make Elite "
                    "drop the whole preset.",
                )
            )

    return issues


# --------------------------------------------------------------------------
# Join-side rules
# --------------------------------------------------------------------------


def validate_joined(model) -> list:
    issues = []
    cfg = model.config

    for binding in model.dead:
        issues.append(
            Issue(
                ERROR,
                "DEAD_BIND",
                f"{binding.function} is bound to {binding.key}, which no Gremlin "
                "mapping populates",
                "It looks correct in the Elite controls menu and does nothing "
                "when pressed.",
            )
        )

    for chain in model.wasted:
        phys = chain.physical
        issues.append(
            Issue(
                INFO,
                "WASTED_INPUT",
                f"{cfg.describe(phys)} -> {chain.target.label()} is bound to "
                "nothing in Elite",
            )
        )

    for mapping, unbound in model.partial_hats:
        issues.append(
            Issue(
                INFO,
                "PARTIAL_HAT",
                f"{cfg.describe(mapping.physical)} -> "
                f"{mapping.target.label()}: {', '.join(unbound)} unbound",
            )
        )

    for physical, reason in getattr(model.profile, "unmapped", []):
        issues.append(
            Issue(
                WARNING,
                "UNMAPPED_INPUT",
                f"{cfg.describe(physical)} appears in the profile but {reason}",
            )
        )

    return issues


def validate_all(profile, binds, config, model, present_devices=None) -> list:
    issues = []
    issues += validate_profile_structure(profile)
    issues += validate_mappings(profile.mappings, config)
    issues += validate_binds(binds, config, present_devices)
    issues += validate_joined(model)
    return sorted(issues, key=lambda i: i.sort_key())


def present_device_names(profile, config) -> set:
    """Device names we can justify calling 'present' without querying DirectInput.

    Everything Gremlin lists, plus vJoy (Gremlin is feeding it) and the
    keyboard/mouse Elite always has.
    """
    names = {"keyboard", "mouse"}
    names.update(a for a in config.vjoy_aliases)
    for name in profile.devices.values():
        if name:
            names.add(name.strip().lower())
    return names
