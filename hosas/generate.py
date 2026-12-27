"""Write mode: one mapping file generates both config files.

The mapping file is a TOML export of the joined model, so the round trip is

    live files  ->  mapping.toml  ->  live files

and the two outputs cannot drift, because both come from the same rows.

Generation refuses to write anything if validation finds an error. A 9th axis
assignment is rejected here with a message rather than silently dropped by
vJoy at runtime, which is the whole point.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Optional

try:  # Python 3.11+
    import tomllib
except ModuleNotFoundError:  # pragma: no cover
    try:
        import tomli as tomllib  # type: ignore
    except ModuleNotFoundError:
        from . import _minitoml as tomllib  # type: ignore

from . import gremlin
from .binds import split_filename, write_binds
from .files import replacing
from .model import (
    ERROR,
    POV_DIRECTIONS,
    EliteBinding,
    GremlinMapping,
    Issue,
    PhysicalInput,
    VJoyTarget,
)
from .validate import validate_mappings


class MappingError(Exception):
    pass


@dataclass
class BindSpec:
    function: str
    slot: str = "Primary"
    direction: Optional[str] = None  # hats
    half: Optional[str] = None  # axis end used as a button: Pos / Neg
    inverted: bool = False
    deadzone: str = "0.00000000"


@dataclass
class MappingEntry:
    device: str  # role name, or GUID
    input_type: str  # axis | button | hat
    input_id: int
    vjoy: int
    mode: str = "Default"
    binds: list = field(default_factory=list)  # list[BindSpec]
    #: Which vJoy device the target lives on (0 = the spec's default).
    device_id: int = 0
    #: Gremlin's per-axis policy. "relative" makes the vJoy axis follow the
    #: input's movement rather than its position - what an endless wheel needs.
    axis_mode: str = "absolute"
    axis_scaling: str = "1.0"


@dataclass
class MappingSpec:
    vjoy_device_id: int = 1
    entries: list = field(default_factory=list)

    def device_of(self, entry) -> int:
        return entry.device_id or self.vjoy_device_id

    def devices(self) -> list:
        return sorted({self.device_of(e) for e in self.entries} or {self.vjoy_device_id})


# --------------------------------------------------------------------------
# Export: joined model -> mapping.toml
# --------------------------------------------------------------------------


def spec_from_model(model) -> MappingSpec:
    cfg = model.config
    spec = MappingSpec()
    by_physical = {}

    for chain in model.chains:
        mapping = chain.mapping
        if mapping is None:
            continue
        # Keyed on physical AND target: one control may drive several vJoy
        # inputs, and collapsing those into one entry would lose all but one.
        key = (mapping.physical.key(), mapping.target.key())
        entry = by_physical.get(key)
        if entry is None:
            entry = MappingEntry(
                device=cfg.role_for(mapping.physical.device_id),
                input_type=mapping.physical.input_type,
                input_id=mapping.physical.input_id,
                vjoy=mapping.target.input_id,
                device_id=mapping.target.device_id,
                mode=mapping.physical.mode,
                axis_mode=mapping.axis_mode or "absolute",
                axis_scaling=mapping.axis_scaling or "1.0",
            )
            by_physical[key] = entry
            spec.entries.append(entry)

        for binding in chain.bindings:
            entry.binds.append(
                BindSpec(
                    function=binding.function,
                    slot=binding.slot,
                    direction=chain.direction,
                    half=chain.half,
                    inverted=bool(binding.inverted),
                    deadzone=binding.deadzone or "0.00000000",
                )
            )

    order = {"axis": 0, "button": 1, "hat": 2}
    devices = sorted({e.device_id for e in spec.entries if e.device_id})
    spec.vjoy_device_id = devices[0] if devices else getattr(cfg, "vjoy_device_id", 1)
    for e in spec.entries:                  # the default device is implicit
        if e.device_id == spec.vjoy_device_id:
            e.device_id = 0
    spec.entries.sort(key=lambda e: (order.get(e.input_type, 9), spec.device_of(e), e.vjoy, e.device))
    return spec


def _toml_str(value: str) -> str:
    return '"' + str(value).replace("\\", "\\\\").replace('"', '\\"') + '"'


def dumps(spec: MappingSpec) -> str:
    """Emit the mapping as TOML. Deliberately hand-rolled: the schema is tiny
    and the standard library has a reader but no writer."""
    lines = [
        "# HOSAS mapping - single source of truth.",
        "# Edit here, then run:",
        "#   hosas generate --mapping mapping.toml \\",
        "#       --gremlin-out profile.xml --binds-out HOSAS.3.0.binds \\",
        "#       --binds <existing .binds to use as the template>",
        "#",
        "# device is the role from hosas.toml (LEFT/RIGHT) or a raw Gremlin GUID.",
        "# input is the physical number on that stick; vjoy is the virtual one.",
        "",
        "[vjoy]",
        f"device_id = {spec.vjoy_device_id}",
        "",
    ]

    for entry in spec.entries:
        lines.append(f"[[{entry.input_type}]]")
        lines.append(f"device = {_toml_str(entry.device)}")
        lines.append(f"input = {entry.input_id}")
        lines.append(f"vjoy = {entry.vjoy}")
        if entry.device_id and entry.device_id != spec.vjoy_device_id:
            lines.append(f"vjoy_device = {entry.device_id}")
        if entry.mode != "Default":
            lines.append(f"mode = {_toml_str(entry.mode)}")
        if entry.input_type == "axis" and entry.axis_mode != "absolute":
            lines.append(f"axis_mode = {_toml_str(entry.axis_mode)}")
        if entry.input_type == "axis" and entry.axis_scaling not in ("1.0", "1"):
            lines.append(f"axis_scaling = {_toml_str(entry.axis_scaling)}")
        for bind in entry.binds:
            lines.append(f"  [[{entry.input_type}.bind]]")
            if bind.direction:
                lines.append(f"  direction = {_toml_str(bind.direction)}")
            if bind.half:
                lines.append(f"  half = {_toml_str(bind.half)}")
            lines.append(f"  function = {_toml_str(bind.function)}")
            if entry.input_type == "axis" and not bind.half:
                lines.append(f"  inverted = {'true' if bind.inverted else 'false'}")
                lines.append(f"  deadzone = {_toml_str(bind.deadzone)}")
            else:
                lines.append(f"  slot = {_toml_str(bind.slot)}")
        lines.append("")

    return "\n".join(lines)


def save(spec: MappingSpec, path: str) -> str:
    with replacing(path, newline="\n") as handle:
        handle.write(dumps(spec))
    return path


# --------------------------------------------------------------------------
# Import: mapping.toml -> MappingSpec
# --------------------------------------------------------------------------


def load(path: str) -> MappingSpec:
    with open(path, "rb") as handle:
        data = tomllib.load(handle)

    spec = MappingSpec(vjoy_device_id=int(data.get("vjoy", {}).get("device_id", 1)))
    for input_type in ("axis", "button", "hat"):
        for raw in data.get(input_type, []):
            entry = MappingEntry(
                device=str(raw.get("device", "")),
                input_type=input_type,
                input_id=int(raw["input"]),
                vjoy=int(raw["vjoy"]),
                device_id=int(raw.get("vjoy_device", 0) or 0),
                mode=str(raw.get("mode", "Default")),
                axis_mode=str(raw.get("axis_mode", "absolute")),
                axis_scaling=str(raw.get("axis_scaling", "1.0")),
            )
            for bind in raw.get("bind", []):
                direction = bind.get("direction")
                half = bind.get("half")
                if input_type == "hat" and direction not in POV_DIRECTIONS:
                    raise MappingError(
                        f"{path}: hat bind for {entry.device} hat {entry.input_id} "
                        f"has direction {direction!r}; expected one of "
                        f"{', '.join(POV_DIRECTIONS)}"
                    )
                if half and half not in ("Pos", "Neg"):
                    raise MappingError(
                        f"{path}: axis half {half!r} must be Pos or Neg"
                    )
                # A whole-axis binding lives in the <Binding> slot; an axis
                # half bound as a button is digital and keeps Primary/Secondary.
                default_slot = (
                    "Binding" if input_type == "axis" and not half else "Primary"
                )
                entry.binds.append(
                    BindSpec(
                        function=str(bind["function"]),
                        slot=str(bind.get("slot", default_slot)),
                        direction=direction,
                        half=half,
                        inverted=bool(bind.get("inverted", False)),
                        deadzone=str(bind.get("deadzone", "0.00000000")),
                    )
                )
            spec.entries.append(entry)
    return spec


# --------------------------------------------------------------------------
# Generation
# --------------------------------------------------------------------------


def to_mappings(spec: MappingSpec, config) -> list:
    """Turn the mapping spec into GremlinMapping objects."""
    out = []
    for entry in spec.entries:
        guid = config.guid_for_role(entry.device)
        if not guid:
            raise MappingError(
                f"device {entry.device!r} is not a known role or GUID. "
                f"Known roles: {', '.join(config.known_roles()) or '(none)'}. "
                "Add it under [[devices]] in hosas.toml."
            )
        out.append(
            GremlinMapping(
                physical=PhysicalInput(guid, entry.input_type, entry.input_id,
                                       entry.mode),
                target=VJoyTarget(spec.device_of(entry), entry.input_type, entry.vjoy),
                axis_mode=entry.axis_mode,
                axis_scaling=entry.axis_scaling,
            )
        )
    return out


def to_bindings(spec: MappingSpec, config) -> list:
    """Turn the mapping spec into EliteBinding objects."""
    out = []
    for entry in spec.entries:
        device_id = spec.device_of(entry)
        target = VJoyTarget(device_id, entry.input_type, entry.vjoy)
        index = config.elite_index_for(device_id) if hasattr(config, "elite_index_for") else device_id - 1
        for bind in entry.binds:
            key = target.elite_key(bind.direction, bind.half)
            if not key:
                raise MappingError(
                    f"cannot build an Elite key for {entry.device} "
                    f"{entry.input_type} {entry.input_id} -> vJoy {entry.vjoy}"
                    + (" (hat binds need a direction)" if entry.input_type == "hat"
                       else "")
                )
            slot = (
                "Binding"
                if entry.input_type == "axis" and not bind.half
                else bind.slot
            )
            out.append(
                EliteBinding(
                    function=bind.function,
                    slot=slot,
                    device="vJoy",
                    key=key,
                    device_index=index,
                    inverted=bind.inverted,
                    deadzone=bind.deadzone,
                )
            )
    return out


def check(spec: MappingSpec, config) -> list:
    """Validate before writing anything. Errors here block generation."""
    mappings = to_mappings(spec, config)
    issues = validate_mappings(mappings, config)

    seen = {}
    for entry in spec.entries:
        for bind in entry.binds:
            slot = (
                "Binding"
                if entry.input_type == "axis" and not bind.half
                else bind.slot
            )
            key = (bind.function, slot)
            if key in seen:
                issues.append(
                    Issue(
                        ERROR,
                        "DUP_ELITE_FUNCTION",
                        f"{bind.function} ({slot}) is assigned twice in the "
                        "mapping file",
                        "Elite can only bind one input per function slot.",
                    )
                )
            seen[key] = entry
    return issues


def generate(
    spec: MappingSpec,
    config,
    gremlin_out: Optional[str] = None,
    binds_out: Optional[str] = None,
    binds_template=None,
    force: bool = False,
) -> dict:
    """Write both files. Returns {'gremlin': path, 'binds': path, 'issues': [...]}"""
    issues = check(spec, config)
    blocking = [i for i in issues if i.severity == ERROR]
    if blocking and not force:
        raise MappingError(
            "refusing to generate - fix these first:\n"
            + "\n".join(f"  {i.code}: {i.message}" for i in blocking)
        )

    written = {"issues": issues}

    if gremlin_out:
        mappings = to_mappings(spec, config)
        devices = config.device_table()
        for mapping in mappings:  # make sure every used device is declared
            devices.setdefault(mapping.physical.device_id, "Unknown device")
        modes = sorted({m.physical.mode for m in mappings}) or ["Default"]
        root = gremlin.build_profile_xml(
            mappings, devices, modes=modes, uuid_factory=None
        )
        gremlin.write_profile(gremlin_out, root)
        written["gremlin"] = gremlin_out

    if binds_out:
        if binds_template is None:
            raise MappingError(
                "generating a .binds file needs a template to edit: pass the "
                "existing binds file with --binds. Building one from scratch "
                "risks dropping elements Elite expects, and Elite discards a "
                "preset it cannot fully read without saying so."
            )
        stem, _, _ = split_filename(binds_out)
        write_binds(
            binds_template,
            to_bindings(spec, config),
            binds_out,
            preset_name=stem,
        )
        written["binds"] = binds_out

    return written
