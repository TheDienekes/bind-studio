"""Optional metadata: which GUID is LEFT, what physical control a number is,
and the per-device input counts used by validation.

This is deliberately *not* a second source of truth for the mapping. The
mapping is read from the two live files. This file only carries the things
neither file knows: that 22222222... is the right-hand stick, and that its
button 6 is the trigger.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Optional

try:  # Python 3.11+
    import tomllib
except ModuleNotFoundError:  # pragma: no cover - older interpreters
    try:
        import tomli as tomllib  # type: ignore
    except ModuleNotFoundError:
        from . import _minitoml as tomllib  # type: ignore

from .files import replacing
from .model import DEFAULT_VJOY_ALIASES, ELITE_BUTTON_LIMIT, MAX_VJOY_AXES

CONFIG_FILENAME = "hosas.toml"


@dataclass
class DeviceSpec:
    role: str
    guid: str
    name: str = ""
    axes: int = 8
    buttons: int = 32
    hats: int = 4
    described: bool = True
    #: USB serial number - the stable per-unit identity that survives reboots
    #: and port changes. Gremlin's GUID is the other identity; both are kept.
    serial: str = ""
    #: The stick's own left/right-hand setting, where the device has one.
    #: On the VelocityOne it renumbers the base button clusters.
    orientation: str = ""
    #: Which vJoy device this stick's routes go to (0 = the default device).
    #: One vJoy device per stick is how both sticks get all 8 axes and 32
    #: Elite buttons each - Elite's limits are per device.
    vjoy: int = 0
    #: USB vendor/product id (0 = the VelocityOne defaults in hid_reader).
    vid: int = 0
    pid: int = 0


@dataclass
class Config:
    path: Optional[str] = None
    vjoy_device_id: int = 1
    vjoy_axes: int = MAX_VJOY_AXES
    vjoy_buttons: int = 128
    vjoy_povs: int = 4
    elite_button_limit: int = ELITE_BUTTON_LIMIT
    vjoy_aliases: tuple = DEFAULT_VJOY_ALIASES
    devices: list = field(default_factory=list)
    #: Controllers taken out of use. Layouts still name them, so their ids stay known.
    removed: list = field(default_factory=list)
    #: vJoy devices as Gremlin lists them in <devices>: [(guid, name), ...]
    vjoy_devices: list = field(default_factory=list)
    labels: dict = field(default_factory=dict)  # (role, type, id) -> name
    #: vJoy device id -> Elite's DeviceIndex for it (default: id - 1). Elite
    #: numbers same-named devices in enumeration order, which is normally
    #: vJoy id order; flip these if the game shows them the other way round.
    elite_index: dict = field(default_factory=dict)
    #: vJoy device id -> POV count, where a device differs from [vjoy].povs.
    povs_per_device: dict = field(default_factory=dict)
    #: vJoy device id -> button count where it differs from [vjoy].buttons.
    #: Elite identifies a device by VID/PID PLUS its capabilities, so two
    #: identical vJoy devices collapse into one - "give one 31 buttons and
    #: the other 32" is the documented cure.
    buttons_per_device: dict = field(default_factory=dict)

    # ---------------------------------------------------------------- vJoy devices

    def vjoy_for_role(self, role: str) -> int:
        for d in self.devices:
            if d.role == role.upper():
                return d.vjoy or self.vjoy_device_id
        return self.vjoy_device_id

    def vjoy_ids(self) -> list:
        """Every vJoy device id the sticks route to, in order."""
        ids = {d.vjoy or self.vjoy_device_id for d in self.devices} or {self.vjoy_device_id}
        return sorted(ids)

    def roles_for_vjoy(self, device_id: int) -> list:
        return [d.role for d in self.devices if (d.vjoy or self.vjoy_device_id) == device_id]

    def elite_index_for(self, device_id: int) -> int:
        return int(self.elite_index.get(device_id, device_id - 1))

    def vjoy_for_elite_index(self, index: int) -> int:
        for dev, idx in self.elite_index.items():
            if int(idx) == int(index):
                return int(dev)
        return int(index) + 1

    def povs_for(self, device_id: int) -> int:
        return int(self.povs_per_device.get(device_id, self.vjoy_povs))

    def buttons_for(self, device_id: int) -> int:
        return int(self.buttons_per_device.get(device_id, self.vjoy_buttons))

    def twins(self) -> list:
        """Pairs of vJoy devices with identical capabilities - Elite would merge them."""
        sig = {}
        for d in self.vjoy_ids():
            sig.setdefault((self.vjoy_axes, self.buttons_for(d), self.povs_for(d)), []).append(d)
        return [ids for ids in sig.values() if len(ids) > 1]

    # ---------------------------------------------------------------- lookups

    def guid_for_role(self, role: str) -> Optional[str]:
        role = (role or "").strip()
        if "-" in role:  # already a GUID
            return role
        for dev in self.devices + self.removed:
            if dev.role.upper() == role.upper():
                return dev.guid
        return None

    def device_table(self) -> dict:
        """The <devices> block for a generated profile: physical then vJoy."""
        out = {}
        for dev in self.removed + self.devices:
            out[dev.guid] = dev.name or "Unknown device"
        for guid, name in self.vjoy_devices:
            out[guid] = name
        return out

    def device_for(self, guid: str) -> DeviceSpec:
        for dev in self.devices + self.removed:
            if dev.guid.lower() == (guid or "").lower():
                return dev
        return DeviceSpec(
            role=short_guid(guid), guid=guid, name="", described=False
        )

    def role_for(self, guid: str) -> str:
        return self.device_for(guid).role

    def device_for_serial(self, serial: str):
        """Look a stick up by USB serial, the identity hidapi gives us."""
        serial = (serial or "").strip()
        for dev in self.devices:
            if dev.serial and dev.serial == serial:
                return dev
        return None

    def label_for(self, physical) -> str:
        role = self.role_for(physical.device_id)
        key = (role.upper(), physical.input_type, physical.input_id)
        return self.labels.get(key, "")

    def describe(self, physical) -> str:
        """'RIGHT button 18 (B18)' - role, raw number, friendly name."""
        role = self.role_for(physical.device_id)
        base = physical.short(role)
        label = self.label_for(physical)
        return f"{base} ({label})" if label else base

    def known_roles(self) -> list:
        return [d.role for d in self.devices]


def _hexint(raw) -> int:
    """0x10F5, "0x10f5", "10f5" or 4341 -> 4341."""
    if raw in (None, "", 0):
        return 0
    if isinstance(raw, int):
        return raw
    text = str(raw).strip().lower()
    return int(text, 16) if text.startswith("0x") or any(c in "abcdef" for c in text) else int(text)


def short_guid(guid: str) -> str:
    return (guid or "?")[:8]


def load(path: Optional[str]) -> Config:
    """Load a config file. Returns defaults if the path is None or missing."""
    if not path or not os.path.isfile(path):
        return Config()
    with open(path, "rb") as handle:
        data = tomllib.load(handle)

    cfg = Config(path=path)

    vjoy = data.get("vjoy", {})
    cfg.vjoy_device_id = int(vjoy.get("device_id", cfg.vjoy_device_id))
    cfg.vjoy_axes = int(vjoy.get("axes", cfg.vjoy_axes))
    cfg.vjoy_buttons = int(vjoy.get("buttons", cfg.vjoy_buttons))
    cfg.vjoy_povs = int(vjoy.get("povs", cfg.vjoy_povs))
    for k, v in (vjoy.get("elite_index") or {}).items():
        cfg.elite_index[int(k)] = int(v)
    for k, v in (vjoy.get("povs_per_device") or {}).items():
        cfg.povs_per_device[int(k)] = int(v)
    for k, v in (vjoy.get("buttons_per_device") or {}).items():
        cfg.buttons_per_device[int(k)] = int(v)

    elite = data.get("elite", {})
    cfg.elite_button_limit = int(elite.get("button_limit", cfg.elite_button_limit))
    aliases = elite.get("device_aliases")
    if aliases:
        cfg.vjoy_aliases = tuple(a.strip().lower() for a in aliases)

    for entry, where in ([(e, cfg.devices) for e in data.get("devices", [])]
                         + [(e, cfg.removed) for e in data.get("removed_devices", [])]):
        where.append(
            DeviceSpec(
                role=str(entry.get("role", "?")).upper(),
                guid=str(entry.get("guid", "")),
                name=str(entry.get("name", "")),
                axes=int(entry.get("axes", 8)),
                buttons=int(entry.get("buttons", 32)),
                hats=int(entry.get("hats", 4)),
                serial=str(entry.get("serial", "")).strip(),
                orientation=str(entry.get("orientation", "")).strip().lower(),
                vjoy=int(entry.get("vjoy", 0) or 0),
                vid=_hexint(entry.get("vid", 0)),
                pid=_hexint(entry.get("pid", 0)),
            )
        )

    for entry in data.get("vjoy_devices", []):
        guid = str(entry.get("guid", "")).strip()
        if guid:
            cfg.vjoy_devices.append((guid, str(entry.get("name", "vJoy Device"))))

    for role, entries in (data.get("labels") or {}).items():
        for dotted, name in entries.items():
            kind, _, raw_id = str(dotted).partition(".")
            try:
                cfg.labels[(role.upper(), kind.strip(), int(raw_id))] = str(name)
            except ValueError:
                continue

    return cfg


def discover(explicit: Optional[str], *near_paths) -> Config:
    """Find a config: explicit path, then beside each given file, then cwd."""
    if explicit:
        return load(explicit)
    candidates = []
    for path in near_paths:
        if path:
            candidates.append(os.path.join(os.path.dirname(os.path.abspath(path)),
                                           CONFIG_FILENAME))
    candidates.append(os.path.join(os.getcwd(), CONFIG_FILENAME))
    candidates.append(
        os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                     CONFIG_FILENAME)
    )
    for candidate in candidates:
        if os.path.isfile(candidate):
            return load(candidate)
    return Config()


def renumber_labels(path: str, role: str, kind: str, mapping: dict) -> int:
    """Rewrite ``"kind.N" = "..."`` lines under ``[labels.ROLE]`` so each label
    follows its physical control to its new number. Line-level edit: comments
    and everything else in the file are untouched. Returns lines changed."""
    import re
    with open(path, "r", encoding="utf-8") as fh:
        lines = fh.read().split("\n")
    section = re.compile(r"^\s*\[labels\.([A-Za-z0-9_]+)\]\s*$")
    any_section = re.compile(r"^\s*\[")
    key = re.compile(r'^(\s*)"%s\.(\d+)"(\s*=.*)$' % re.escape(kind))
    inside = False
    changed = 0
    for i, line in enumerate(lines):
        m = section.match(line)
        if m:
            inside = m.group(1).upper() == role.upper()
            continue
        if any_section.match(line):
            inside = False
            continue
        if not inside:
            continue
        m = key.match(line)
        if m and int(m.group(2)) in mapping:
            new = int(mapping[int(m.group(2))])
            if new != int(m.group(2)):
                lines[i] = f'{m.group(1)}"{kind}.{new}"{m.group(3)}'
                changed += 1
    if changed:
        with replacing(path) as fh:
            fh.write("\n".join(lines))
    return changed


def add_labels(path: str, role: str, names: dict) -> int:
    """Name controls that have no name yet: ``{"button.5": "side button"}``
    under ``[labels.ROLE]``. Existing names and the rest of the file stay.
    Returns how many were added."""
    import json
    import re
    have = {f"{k}.{n}" for (r, k, n) in load(path).labels if r == role.upper()}
    new = []
    for key, name in names.items():
        name = re.sub(r"[\x00-\x1f\x7f]+", " ", str(name)).strip()[:60]
        if name and key not in have and re.fullmatch(r"(axis|button|hat)\.\d+", key):
            new.append(f'"{key}" = {json.dumps(name, ensure_ascii=False)}')
    if not new:
        return 0
    with open(path, "r", encoding="utf-8") as fh:
        lines = fh.read().split("\n")
    header = re.compile(r"^\s*\[labels\.%s\]\s*$" % re.escape(role), re.I)
    at = next((i for i, line in enumerate(lines) if header.match(line)), None)
    if at is None:
        while lines and not lines[-1].strip():
            lines.pop()
        lines += ["", f"[labels.{role.upper()}]"] + new + [""]
    else:
        lines[at + 1:at + 1] = new
    with replacing(path) as fh:
        fh.write("\n".join(lines))
    return len(new)


def set_vjoy_per_stick(path: str, per_role: dict, povs_per_device: Optional[dict] = None,
                       buttons: Optional[int] = None, buttons_per_device: Optional[dict] = None) -> int:
    """Line-level edit of hosas.toml: give each [[devices]] entry its ``vjoy``
    device, optionally set [vjoy] buttons and add [vjoy.povs_per_device].
    Comments and everything else survive. Returns lines changed/added."""
    import re
    with open(path, "r", encoding="utf-8") as fh:
        lines = fh.read().split("\n")
    changed = 0
    # --- [[devices]] blocks: set vjoy = N right after role = "X"
    role_re = re.compile(r'^\s*role\s*=\s*"([^"]+)"')
    vjoy_re = re.compile(r'^(\s*)vjoy\s*=\s*\d+(.*)$')
    i, current_role, block_start = 0, None, None
    out = []
    in_devices = False
    pending_role_line = None
    for line in lines:
        header = line.strip()
        if header.startswith("[[") or header.startswith("["):
            in_devices = header == "[[devices]]"
            current_role = None
        if in_devices:
            m = role_re.match(line)
            if m:
                current_role = m.group(1).upper()
                out.append(line)
                want = per_role.get(current_role)
                # look ahead: is there already a vjoy = line in this block?
                pending_role_line = (len(out) - 1, want)
                continue
            m = vjoy_re.match(line)
            if m and current_role in per_role:
                new = f"{m.group(1)}vjoy = {per_role[current_role]}{m.group(2)}"
                if new != line:
                    changed += 1
                out.append(new)
                pending_role_line = None
                continue
        out.append(line)
    # add vjoy = N to blocks that had none
    lines = out
    out = []
    in_devices, current_role, has_vjoy, block = False, None, False, []

    def flush():
        nonlocal changed
        if block and in_block_devices and current_role in per_role and not has_vjoy:
            # insert after the role line
            for k, ln in enumerate(block):
                if role_re.match(ln):
                    block.insert(k + 1, f'vjoy = {per_role[current_role]}   # one vJoy device per stick')
                    changed += 1
                    break
        out.extend(block)

    in_block_devices = False
    for line in lines:
        header = line.strip()
        if header.startswith("[[") or (header.startswith("[") and not header.startswith("[[")):
            flush()
            block, in_block_devices, current_role, has_vjoy = [], header == "[[devices]]", None, False
        block.append(line)
        m = role_re.match(line)
        if m and in_block_devices:
            current_role = m.group(1).upper()
        if vjoy_re.match(line) and in_block_devices:
            has_vjoy = True
    flush()
    lines = out
    # --- [vjoy] buttons
    if buttons is not None:
        in_vjoy = False
        for k, line in enumerate(lines):
            h = line.strip()
            if h.startswith("["):
                in_vjoy = h == "[vjoy]"
            m = re.match(r'^(\s*)buttons\s*=\s*\d+(.*)$', line)
            if in_vjoy and m:
                new = f"{m.group(1)}buttons = {buttons}{m.group(2)}"
                if new != line:
                    lines[k] = new
                    changed += 1
    # --- [vjoy.povs_per_device] / [vjoy.buttons_per_device]
    for table, values, why in (
        ("povs_per_device", povs_per_device, "# Per-device POV count where it differs from [vjoy].povs."),
        ("buttons_per_device", buttons_per_device,
         "# Elite identifies a device by VID/PID PLUS capabilities: two identical vJoy devices\n"
         "# collapse into one. Different button counts (32 vs 31) keep them apart."),
    ):
        if not values:
            continue
        text = "\n".join(lines)
        if f"[vjoy.{table}]" not in text:
            block = [""] + why.split("\n") + [f"[vjoy.{table}]"] + [f"{k} = {v}" for k, v in sorted(values.items())]
            for k, line in enumerate(lines):
                if line.strip() == "[elite]":
                    lines[k:k] = block + [""]
                    break
            else:
                lines += block
            changed += len(block)
        else:                                  # the table is there: add only the devices it lacks
            at = next(k for k, line in enumerate(lines) if line.strip() == f"[vjoy.{table}]") + 1
            end = next((k for k in range(at, len(lines)) if lines[k].strip().startswith("[")), len(lines))
            have = {line.split("=")[0].strip() for line in lines[at:end] if "=" in line and not line.strip().startswith("#")}
            new = [f"{k} = {v}" for k, v in sorted(values.items()) if str(k) not in have]
            lines[at:at] = new
            changed += len(new)
    with replacing(path) as fh:
        fh.write("\n".join(lines))
    return changed


def set_elite_index(path: str, mapping: dict) -> int:
    """Write/replace the [vjoy.elite_index] table (vJoy id -> Elite DeviceIndex)
    in hosas.toml, line-level. Returns lines written."""
    with open(path, "r", encoding="utf-8") as fh:
        lines = fh.read().split("\n")
    marker = "# Which vJoy device Elite calls DeviceIndex"
    # drop an existing table together with its own comment lines
    try:
        k = next(i for i, ln in enumerate(lines) if ln.strip() == "[vjoy.elite_index]")
    except StopIteration:
        k = None
    if k is not None:
        end = k + 1
        while end < len(lines) and lines[end].strip() and not lines[end].strip().startswith("["):
            end += 1
        begin = k
        while begin > 0 and lines[begin - 1].strip().startswith("#") and (
                lines[begin - 1].strip().startswith(marker) or begin - 1 > 0 and lines[begin - 2].strip().startswith(marker)):
            begin -= 1
        while end < len(lines) and lines[end].strip() == "" and (end + 1 < len(lines) and lines[end + 1].strip() == ""):
            end += 1
        del lines[begin:end]
    body = [f"{k2} = {v}" for k2, v in sorted(mapping.items())]
    block = [marker + " 0 and 1. Swap if the game has the sticks",
             "# the wrong way round (BindStudio: vJoy panel -> Swap Elite indices).",
             "[vjoy.elite_index]"] + body
    for i, line in enumerate(lines):
        if line.strip() == "[elite]":
            lines[i:i] = block + [""]
            break
    else:
        lines += [""] + block
    import re
    text = re.sub(r"\n{3,}", "\n\n", "\n".join(lines))
    with replacing(path) as fh:
        fh.write(text)
    return len(block)
