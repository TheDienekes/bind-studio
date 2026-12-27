"""Shareable binding packages: one profile, portable between PCs and people.

A ``.bindstudio`` file is a zip:

    manifest.json     what it is for - game, devices (by USB vid:pid), vJoy
                      layout it expects, author, notes
    routing.xml       physical -> vJoy routing table
    <Preset>.binds    the game's binds file (games that have one)
    layouts/ROLE.json the learned report layout per role (same model -> no
                      calibration needed on import)

Devices are matched on import by vid:pid - "VelocityOne Flightstick x2" -
not by serial, so a package made on one PC applies to anyone with the same
hardware. That is the unit a community library would index on:
(device set, game). Nothing personal goes in: no serials, no paths.
"""

from __future__ import annotations

import json
import os
import re
import time
import zipfile
from typing import Dict, List, Optional

from hosas.files import replacing
from hosas.gremlin import parse_profile
from bindstudio.engine.layout import ReportLayout
from bindstudio.games import find as find_game
from bindstudio.profiles import GAMES, OTHER
from hosas.binds import parse_binds, split_filename

FORMAT = 1
EXT = ".bindstudio"


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def _labels_for(cfg, role: str) -> Dict[str, str]:
    return {f"{k[1]}.{k[2]}": v for k, v in cfg.labels.items() if k[0] == role}


def build_manifest(profile, cfg, layouts: Dict[str, object], author: str = "", notes: str = "",
                   app_version: str = "") -> dict:
    devices = []
    for d in cfg.devices:
        devices.append({
            "role": d.role, "guid": d.guid, "vid": d.vid or 0x10F5, "pid": d.pid or 0x7055, "product": d.name,
            "axes": d.axes, "buttons": d.buttons, "hats": d.hats, "orientation": d.orientation,
            "vjoy": cfg.vjoy_for_role(d.role), "labels": _labels_for(cfg, d.role),
            "layout": f"layouts/{d.role}.json" if d.role in layouts else None,
        })
    ids = cfg.vjoy_ids()
    game = {"id": profile.game, "label": profile.game_label}
    if profile.binds_path and os.path.isfile(profile.binds_path):
        b = parse_binds(profile.binds_path)
        game["binds_version"] = f"{b.major_version}.{b.minor_version}" if b.major_version else None
        game["preset"] = profile.preset
    return {
        "format": FORMAT, "name": profile.name, "author": author, "notes": notes,
        "created": _now(), "app_version": app_version, "game": game, "devices": devices,
        "vjoy": {"ids": ids,
                 "buttons": {str(d): cfg.buttons_for(d) for d in ids},
                 "povs": {str(d): cfg.povs_for(d) for d in ids},
                 "elite_index": {str(d): cfg.elite_index_for(d) for d in ids}},
    }


def export_package(profile, cfg, layouts: Dict[str, object], out_path: str,
                   author: str = "", notes: str = "", app_version: str = "") -> str:
    """Write ``<out_path>`` (given the .bindstudio extension if missing)."""
    if not out_path.lower().endswith(EXT):
        out_path += EXT
    manifest = build_manifest(profile, cfg, layouts, author, notes, app_version)
    with zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("manifest.json", json.dumps(manifest, indent=2))
        z.write(profile.routing_path, "routing.xml")
        if profile.binds_path and os.path.isfile(profile.binds_path):
            z.write(profile.binds_path, os.path.basename(profile.binds_path))
        for role, lay in layouts.items():
            z.writestr(f"layouts/{role}.json", json.dumps(lay.to_dict(), indent=2))
    return out_path


def inspect_package(path: str, cfg) -> dict:
    """Manifest plus how it fits this PC: which package devices match a
    local role (by vid:pid), what vJoy devices it needs."""
    with zipfile.ZipFile(path, "r") as z:
        names = set(z.namelist())
        if "manifest.json" not in names or "routing.xml" not in names:
            raise ValueError("not a BindStudio package (manifest.json / routing.xml missing)")
        manifest = json.loads(z.read("manifest.json").decode("utf-8"))
    if int(manifest.get("format", 0)) > FORMAT:
        raise ValueError(f"package format {manifest.get('format')} is newer than this app understands ({FORMAT})")
    local = {}
    for d in cfg.devices:
        local.setdefault((d.vid or 0x10F5, d.pid or 0x7055), []).append(d.role)
    matches, missing = [], []
    used = set()
    pkg_devices = manifest.get("devices", [])
    picks = {}
    # pass 1: same model AND same role name (LEFT stays LEFT); pass 2: same model, any free role
    for same_name in (True, False):
        for pd in pkg_devices:
            if pd["role"] in picks:
                continue
            key = (int(pd.get("vid", 0)), int(pd.get("pid", 0)))
            cands = [r for r in local.get(key, []) if r not in used]
            pick = (pd["role"] if pd["role"] in cands else None) if same_name else (cands[0] if cands else None)
            if pick:
                used.add(pick)
                picks[pd["role"]] = pick
    for pd in pkg_devices:
        key = (int(pd.get("vid", 0)), int(pd.get("pid", 0)))
        if pd["role"] in picks:
            matches.append({"package_role": pd["role"], "local_role": picks[pd["role"]], "product": pd.get("product", "")})
        else:
            missing.append({"package_role": pd["role"], "product": pd.get("product", ""),
                            "vidpid": f"{key[0]:04X}:{key[1]:04X}"})
    return {
        "manifest": manifest, "path": path,
        "matches": matches, "missing": missing,
        "compatible": not missing,
        "vjoy_needed": len(manifest.get("vjoy", {}).get("ids", [])) or 1,
        "vjoy_have": len(cfg.vjoy_ids()),
        "has_binds": any(n.lower().endswith(".binds") for n in names),
        "layouts": sorted(n[len("layouts/"):-5] for n in names if n.startswith("layouts/") and n.endswith(".json")),
    }


def import_package(path: str, store, cfg, name: str, layouts_dir: str,
                   install_layouts: bool = True, role_map: Optional[Dict[str, str]] = None) -> dict:
    """Create profile ``name`` from a package. Routing/binds are copied and
    the binds preset renamed to the profile name. With ``install_layouts``
    a package layout is written for each matching local role that has no
    layout of its own yet (same model -> same report shape)."""
    info = inspect_package(path, cfg)
    role_map = role_map or {m["package_role"]: m["local_role"] for m in info["matches"]}
    manifest = info["manifest"]
    tmpdir = os.path.join(store.root, "_import")
    os.makedirs(tmpdir, exist_ok=True)
    with zipfile.ZipFile(path, "r") as z:
        if any(i.file_size > 20_000_000 for i in z.infolist()):
            raise ValueError("this package holds files far bigger than a layout, so it was not opened")
        routing = os.path.join(tmpdir, "routing.xml")
        with open(routing, "wb") as fh:
            fh.write(z.read("routing.xml"))
        binds_src = None
        for n in z.namelist():
            if n.lower().endswith(".binds") and "/" not in n:
                binds_src = os.path.join(tmpdir, re.sub(r'[<>:"\\|?*\x00-\x1f]+', "-", n))
                with open(binds_src, "wb") as fh:
                    fh.write(z.read(n))
        # nothing is made from a package that can't be read to the end
        parse_profile(routing)
        if binds_src:
            parse_binds(binds_src)
        installed = []
        if install_layouts:
            for pkg_role, local_role in role_map.items():
                member = f"layouts/{pkg_role}.json"
                if member not in z.namelist():
                    continue
                dest = os.path.join(layouts_dir, f"velocityone-{local_role}.json")
                if os.path.isfile(dest):
                    continue                       # never clobber a calibrated stick
                ReportLayout.from_dict(json.loads(z.read(member)))
                os.makedirs(layouts_dir, exist_ok=True)
                with open(dest, "wb") as fh:
                    fh.write(z.read(member))
                installed.append(local_role)
    # Roles in the routing table are GUIDs from the author's config; remap
    # them to this PC's GUIDs for the matching roles.
    _remap_guids(routing, manifest, cfg, role_map)
    about = manifest.get("game", {})
    game, game_name = about.get("id", "elite-dangerous"), ""
    if game not in GAMES or game == OTHER:       # a game this copy has no reader for is just a name
        game, game_name = find_game(about.get("label"))
        if GAMES[game]["binds"]:
            game, game_name = OTHER, ""
        if game_name.startswith("Other game (") or game_name == GAMES[OTHER]["label"]:
            game_name = ""
    p = store.create(name, game, routing, binds_from=binds_src, keep_binds=True, game_name=game_name,
                     notes=f"imported from {os.path.basename(path)}"
                           + (f" by {manifest.get('author')}" if manifest.get("author") else ""))
    for f in (routing, binds_src):
        if f and os.path.isfile(f):
            os.remove(f)
    return {"profile": p.name, "matches": info["matches"], "missing": info["missing"],
            "layouts_installed": installed, "manifest": manifest}


def _remap_guids(routing_path: str, manifest: dict, cfg, role_map: Dict[str, str]) -> int:
    """The package's <device-id> GUIDs belong to the author's hosas.toml;
    swap in the local GUIDs for matched roles. Unmatched roles stay as they
    are (the validator will flag them)."""
    with open(routing_path, "r", encoding="utf-8") as fh:
        text = fh.read()
    n = 0
    for pd in manifest.get("devices", []):
        local_role = role_map.get(pd["role"])
        src_guid = pd.get("guid")
        if not local_role:
            continue
        dst_guid = cfg.guid_for_role(local_role)
        if not dst_guid:
            continue
        if src_guid:
            text, k = re.subn(re.escape(src_guid), dst_guid, text, flags=re.I)
            n += k
    with replacing(routing_path) as fh:
        fh.write(text)
    return n
