#!/usr/bin/env python3
"""Regenerate the data embedded in the two HTML pages from the live files.

    python tools/refresh_pages.py [--gremlin X] [--binds Y]

The pages are snapshots by design (they open anywhere, no Python needed), so
every time the mapping changes this rewrites their `const ROWS/ROUTED/...`
blocks. Run it after `generate`, before republishing.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from hosas import names as N  # noqa: E402

from hosas import config as cfgm, join, validate  # noqa: E402
from hosas.binds import parse_binds  # noqa: E402
from hosas.gremlin import parse_profile  # noqa: E402

PLANNER = os.path.join(ROOT, "hosas-bind-planner.html")
CHAINMAP = os.path.join(ROOT, "hosas-chain-map.html")

#: Essential Elite functions for a HOSAS pilot: (name, function, category, why).
ESSENTIALS = [
    ("Flight assist", "ToggleFlightAssist", "Flight", "toggling FA-off is core combat flying"),
    ("Boost", "UseBoostJuice", "Flight", ""),
    ("Landing gear", "LandingGearToggle", "Flight", ""),
    ("Cargo scoop", "ToggleCargoScoop", "Flight", "mining, rescue, limpets"),
    ("Rotational correction", "DisableRotationCorrectToggle", "Flight", "off for fast station docking"),
    ("Reverse thrust", "ToggleReverseThrottleInput", "Flight", ""),
    ("Jump (combined)", "HyperSuperCombination", "Navigation", ""),
    ("Supercruise", "Supercruise", "Navigation", ""),
    ("Hyperspace", "Hyperspace", "Navigation", ""),
    ("Galaxy map", "GalaxyMapOpen", "Navigation", "route plotting"),
    ("System map", "SystemMapOpen", "Navigation", ""),
    ("Throttle to zero", "SetSpeedZero", "Navigation", "the standard stop for docking"),
    ("Primary fire", "PrimaryFire", "Combat", ""),
    ("Secondary fire", "SecondaryFire", "Combat", ""),
    ("Next fire group", "CycleFireGroupNext", "Combat", ""),
    ("Previous fire group", "CycleFireGroupPrevious", "Combat", ""),
    ("Deploy hardpoints", "DeployHardpointToggle", "Combat", ""),
    ("Heat sink", "DeployHeatSink", "Combat", "silent running and cooling; life-saving"),
    ("Chaff", "FireChaffLauncher", "Combat", "breaks gimbal lock on you"),
    ("Shield cell bank", "UseShieldCell", "Combat", "the panic button in a fight"),
    ("Target ahead", "SelectTarget", "Combat", ""),
    ("Cycle target", "CycleNextTarget", "Combat", ""),
    ("Cycle hostile", "CycleNextHostileTarget", "Combat", ""),
    ("Highest threat", "SelectHighestThreat", "Combat", ""),
    ("Cycle subsystem", "CycleNextSubsystem", "Combat", ""),
    ("Target's target", "SelectTargetsTarget", "Combat", "who is it shooting at"),
    ("Pips to engines", "IncreaseEnginesPower", "Power", ""),
    ("Pips to weapons", "IncreaseWeaponsPower", "Power", ""),
    ("Pips to systems", "IncreaseSystemsPower", "Power", ""),
    ("Balance pips", "ResetPowerDistribution", "Power", ""),
    ("UI focus", "UIFocus", "Panels", "the modifier that lets one hat drive every menu"),
    ("Left panel (nav)", "FocusLeftPanel", "Panels", ""),
    ("Right panel (ship)", "FocusRightPanel", "Panels", ""),
    ("Radar panel", "FocusRadarPanel", "Panels", ""),
    ("Comms panel", "FocusCommsPanel", "Panels", ""),
    ("Quick comms", "QuickCommsPanel", "Panels", ""),
    ("Menu up", "UI_Up", "Panels", ""),
    ("Menu down", "UI_Down", "Panels", ""),
    ("Menu left", "UI_Left", "Panels", ""),
    ("Menu right", "UI_Right", "Panels", ""),
    ("Menu select", "UI_Select", "Panels", ""),
    ("Menu back", "UI_Back", "Panels", ""),
    ("Next panel tab", "CycleNextPanel", "Panels", ""),
    ("Previous panel tab", "CyclePreviousPanel", "Panels", ""),
    ("Lights", "ShipSpotLightToggle", "Utility", ""),
    ("Night vision", "NightVisionToggle", "Utility", ""),
    ("Radar range +", "RadarIncreaseRange", "Utility", ""),
    ("Radar range −", "RadarDecreaseRange", "Utility", ""),
    ("Eject cargo", "EjectAllCargo", "Utility", ""),
    ("Mic mute", "MicrophoneMute", "Utility", ""),
    ("Headlook toggle", "HeadLookToggle", "Utility", ""),
    ("Headlook reset", "HeadLookReset", "Utility", ""),
    ("FSS scanner", "ExplorationFSSEnter", "Exploration", "system scanning"),
    ("Pause", "Pause", "Utility", ""),
]

#: Order in which unbound essentials get offered free controls.
PRIORITY = ["UIFocus", "FocusLeftPanel", "FocusRightPanel", "FocusRadarPanel", "FocusCommsPanel",
            "UI_Select", "UI_Back", "CycleNextPanel", "DeployHeatSink", "FireChaffLauncher",
            "UseShieldCell", "ToggleCargoScoop", "GalaxyMapOpen", "SystemMapOpen",
            "CycleFireGroupPrevious", "CycleNextTarget", "SelectTargetsTarget", "SetSpeedZero",
            "NightVisionToggle", "RadarIncreaseRange", "RadarDecreaseRange", "HeadLookReset",
            "ToggleReverseThrottleInput", "DisableRotationCorrectToggle", "MicrophoneMute",
            "ExplorationFSSEnter", "HeadLookToggle", "QuickCommsPanel", "CyclePreviousPanel", "Pause"]


def replace_const(html: str, name: str, value) -> str:
    pattern = re.compile(r"const " + name + r" = .*?;\n", re.S)
    if not pattern.search(html):
        raise SystemExit(f"could not find `const {name} = ...;` in the page")
    # A function as the replacement, so JSON escapes like − are inserted
    # literally instead of being read as regex backreferences.
    text = f"const {name} = {json.dumps(value, ensure_ascii=False, separators=(',', ':'))};\n"
    return pattern.sub(lambda _m: text, html, count=1)


def main() -> int:
    ap = argparse.ArgumentParser()
    # Default to the app's active profile when one exists, else the examples.
    dg, db = os.path.join(ROOT, "examples", "HOSAS-EliteDangerous.xml"), os.path.join(ROOT, "examples", "HOSAS.3.0.binds")
    try:
        from bindstudio.profiles import ProfileStore
        active = ProfileStore(os.path.join(ROOT, "profiles")).active()
        if active is not None and active.binds_path and os.path.isfile(active.binds_path) \
                and os.path.isfile(active.routing_path):
            dg, db = active.routing_path, active.binds_path
    except Exception:
        pass
    ap.add_argument("--gremlin", default=dg)
    ap.add_argument("--binds", default=db)
    ap.add_argument("--config", default=os.path.join(ROOT, "hosas.toml"))
    args = ap.parse_args()

    cfg = cfgm.load(args.config)
    profile = parse_profile(args.gremlin)
    binds = parse_binds(args.binds)
    model = join.build(profile, binds, cfg)
    issues = validate.validate_all(profile, binds, cfg, model,
                                   validate.present_device_names(profile, cfg))
    present = set(binds.functions)
    bound = {b.function for b in binds.vjoy_bindings(cfg.vjoy_aliases)}

    # ---- planner ----------------------------------------------------------
    routed = {}
    n_devices = len({m.target.device_id for m in profile.mappings} or {1})
    for c in model.chains:
        ph = c.physical
        key = f"{cfg.role_for(ph.device_id)}.{ph.input_type}.{ph.input_id}"
        e = routed.setdefault(key, [c.target.input_type, c.target.input_id, [],
                                    c.target.device_id if n_devices > 1 else 0])
        for b in c.bindings:
            e[2].append([c.direction or "", b.function])

    essentials = [[n, f, cat, why, 1 if f in bound else 0] for n, f, cat, why in ESSENTIALS]

    free = [(cfg.role_for(c.physical.device_id), c.physical.input_type, c.physical.input_id,
             c.target.input_type, c.target.input_id)
            for c in model.chains if not c.bindings and c.target.input_type == "button"]
    free.sort(key=lambda t: (t[0] != "RIGHT", t[2]))
    names = {f: n for n, f, _, _ in ESSENTIALS}
    todo = [f for f in PRIORITY if f not in bound and f in present]
    plan = []
    for (role, kind, num, vk, vn), fn in zip(free, todo):
        plan.append([fn, names.get(fn, fn), role, f"{kind}.{num}", f"Joy_{vn}", ""])

    html = open(PLANNER, encoding="utf-8").read()
    html = replace_const(html, "ROUTED", routed)
    html = replace_const(html, "LABELS", {role: {f"{k[1]}.{k[2]}": v for k, v in cfg.labels.items() if k[0] == role}
                                          for role in ("LEFT", "RIGHT")})
    html = replace_const(html, "FRIENDLY", {f: N.function(f) for f in present})
    html = replace_const(html, "ESSENTIALS", essentials)
    html = replace_const(html, "PLAN", plan)
    # The diagram draws the legend's positions. A stick whose orientation
    # setting has renumbered its clusters (label of button 1 says "right-hand")
    # gets its 1-4 / 5-8 circles mirrored so the numbers sit on the real buttons.
    swap = {role: any(w in cfg.labels.get((role, "button", 1), "").lower()
                      for w in ("right cluster", "right-hand"))
            for role in ("LEFT", "RIGHT")}
    html = replace_const(html, "CLUSTER_SWAP", swap)
    open(PLANNER, "w", encoding="utf-8").write(html)

    # ---- chain map -------------------------------------------------------
    rows = []
    devices = sorted({m.target.device_id for m in profile.mappings}) or [1]
    for c in model.chains:
        ph = c.physical
        rows.append([cfg.role_for(ph.device_id), ph.input_type, ph.input_id, cfg.label_for(ph),
                     f"vJoy {c.target.device_id}" if len(devices) > 1 else "",
                     c.target.input_type, c.target.input_id, c.elite_key(),
                     [b.describe() for b in c.bindings],
                     [N.function(b.function) for b in c.bindings]])
    issue_rows = [[i.severity, i.code, i.message.replace("->", "→"), i.detail] for i in issues]
    stats = {"chains": len(model.bound_chains()), "wasted": len(model.wasted),
             "dead": len(model.dead), "mappings": len(profile.mappings),
             "binds": len(binds.vjoy_bindings(cfg.vjoy_aliases))}
    html = open(CHAINMAP, encoding="utf-8").read()
    html = replace_const(html, "ROWS", rows)
    html = replace_const(html, "ISSUES", issue_rows)
    html = replace_const(html, "STATS", stats)
    open(CHAINMAP, "w", encoding="utf-8").write(html)

    print(f"planner: {len(routed)} routed controls, {sum(e[4] for e in essentials)}/{len(essentials)} "
          f"essentials bound, plan of {len(plan)}")
    print(f"chain map: {len(rows)} rows, {len(issue_rows)} issues, {stats}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
