"""Round-trip check against real files.

Parse both files, build the joined model, regenerate both files from it, parse
the regenerated files, and prove nothing was lost, gained, or duplicated
anywhere in the loop.
"""

from __future__ import annotations

import os
import tempfile

from . import config as config_mod
from . import generate as generate_mod
from . import gremlin as gremlin_mod
from . import join as join_mod
from .binds import parse_binds


class RoundTripError(Exception):
    pass


def _mapping_set(profile):
    return {
        (
            m.physical.device_id.lower(),
            m.physical.input_type,
            m.physical.input_id,
            m.physical.mode,
            m.target.device_id,
            m.target.input_type,
            m.target.input_id,
        )
        for m in profile.mappings
    }


def _binding_set(binds, aliases):
    return {
        (b.function, b.slot, b.key, bool(b.inverted))
        for b in binds.vjoy_bindings(aliases)
    }


def check_gremlin_round_trip(profile) -> list:
    notes = []
    before = _mapping_set(profile)
    if len(before) != len(profile.mappings):
        raise RoundTripError(
            f"the source profile has {len(profile.mappings)} mappings but only "
            f"{len(before)} are distinct - duplicates in the input"
        )

    devices = dict(profile.devices)
    root = gremlin_mod.build_profile_xml(
        profile.mappings, devices, modes=profile.modes, settings=profile.settings
    )
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "round-trip.xml")
        gremlin_mod.write_profile(path, root)
        again = gremlin_mod.parse_profile(path)

    after = _mapping_set(again)
    lost = before - after
    gained = after - before
    if lost:
        raise RoundTripError(f"{len(lost)} mapping(s) lost on rewrite: {sorted(lost)[:3]}")
    if gained:
        raise RoundTripError(f"{len(gained)} mapping(s) invented on rewrite")
    if len(again.mappings) != len(profile.mappings):
        raise RoundTripError(
            f"mapping count changed: {len(profile.mappings)} -> {len(again.mappings)}"
        )

    tags = [child.tag for child in root]
    if tags != gremlin_mod.TOP_LEVEL_ORDER:
        raise RoundTripError(f"top-level node order is {tags}")

    notes.append(f"Gremlin: {len(before)} mappings survived a write/read cycle")
    notes.append(f"Gremlin: top-level order is {', '.join(tags)}")
    return notes


def check_binds_round_trip(binds, model, cfg) -> list:
    notes = []
    aliases = cfg.vjoy_aliases
    before = _binding_set(binds, aliases)

    spec = generate_mod.spec_from_model(model)
    desired = generate_mod.to_bindings(spec, cfg)

    with tempfile.TemporaryDirectory() as tmp:
        out = os.path.join(tmp, "HOSAS.3.0.binds")
        from .binds import write_binds

        write_binds(binds, desired, out, preset_name="HOSAS")
        again = parse_binds(out)

    after = _binding_set(again, aliases)
    lost = before - after
    gained = after - before
    if lost:
        raise RoundTripError(
            f"{len(lost)} Elite binding(s) lost on rewrite: {sorted(lost)[:3]}"
        )
    if gained:
        raise RoundTripError(
            f"{len(gained)} Elite binding(s) invented on rewrite: {sorted(gained)[:3]}"
        )

    if again.preset_name != "HOSAS":
        raise RoundTripError(f"PresetName not written: {again.preset_name!r}")

    missing_elements = set(binds.functions) - set(again.functions)
    if missing_elements:
        raise RoundTripError(
            f"{len(missing_elements)} element(s) dropped from the binds file: "
            f"{sorted(missing_elements)[:5]} - Elite would discard the preset"
        )

    notes.append(f"Elite: {len(before)} vJoy bindings survived a write/read cycle")
    notes.append(
        f"Elite: all {len(set(binds.functions))} function elements preserved"
    )
    return notes


def check_mapping_round_trip(model, cfg) -> list:
    notes = []
    spec = generate_mod.spec_from_model(model)
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "mapping.toml")
        generate_mod.save(spec, path)
        again = generate_mod.load(path)

    def signature(s):
        return sorted(
            (
                e.device,
                e.input_type,
                e.input_id,
                e.vjoy,
                e.mode,
                tuple(
                    sorted(
                        (b.function, b.slot, b.direction or "", bool(b.inverted))
                        for b in e.binds
                    )
                ),
            )
            for e in s.entries
        )

    if signature(spec) != signature(again):
        raise RoundTripError("mapping.toml did not survive a write/read cycle")

    total_binds = sum(len(e.binds) for e in spec.entries)
    notes.append(
        f"mapping.toml: {len(spec.entries)} inputs, {total_binds} bindings, "
        "identical after reload"
    )
    return notes


def check_join_integrity(model) -> list:
    """No mapping lost or duplicated by the join itself."""
    profile = model.profile
    seen = {}
    for chain in model.chains:
        if chain.mapping is None:
            continue
        key = (chain.mapping.physical.key(), chain.target.key(), chain.facet())
        if key in seen:
            raise RoundTripError(f"joined model has a duplicate row for {key}")
        seen[key] = chain

    covered = {chain.mapping.physical.key() for chain in model.chains if chain.mapping}
    expected = {m.physical.key() for m in profile.mappings}
    missing = expected - covered
    if missing:
        raise RoundTripError(
            f"{len(missing)} Gremlin mapping(s) missing from the joined view"
        )

    aliases = model.config.vjoy_aliases
    if model.binds is not None:
        elite_total = len(model.binds.vjoy_bindings(aliases))
        joined_total = sum(len(c.bindings) for c in model.chains) + len(model.dead)
        if elite_total != joined_total:
            raise RoundTripError(
                f"join accounts for {joined_total} Elite bindings but the file "
                f"has {elite_total}"
            )

    return [
        f"join: all {len(expected)} Gremlin mappings present exactly once",
        f"join: every Elite vJoy binding accounted for "
        f"({len(model.dead)} dead, {sum(len(c.bindings) for c in model.chains)} live)",
    ]


def run(gremlin_path=None, binds_path=None, config_path=None) -> int:
    from .cli import resolve_binds, resolve_gremlin

    gremlin_path = resolve_gremlin(gremlin_path)
    binds_path = resolve_binds(binds_path, required=True)

    profile = gremlin_mod.parse_profile(gremlin_path)
    binds = parse_binds(binds_path)
    cfg = config_mod.discover(config_path, gremlin_path, binds_path)
    model = join_mod.build(profile, binds, cfg)

    checks = [
        ("join integrity", lambda: check_join_integrity(model)),
        ("Gremlin round trip", lambda: check_gremlin_round_trip(profile)),
        ("Elite round trip", lambda: check_binds_round_trip(binds, model, cfg)),
        ("mapping.toml round trip", lambda: check_mapping_round_trip(model, cfg)),
    ]

    failures = 0
    for name, check in checks:
        try:
            for note in check():
                print(f"  ok    {note}")
        except RoundTripError as exc:
            failures += 1
            print(f"  FAIL  {name}: {exc}")
        except Exception as exc:  # pragma: no cover - unexpected
            failures += 1
            print(f"  ERROR {name}: {type(exc).__name__}: {exc}")

    print()
    print("Round trip clean." if not failures else f"{failures} check(s) failed.")
    return 1 if failures else 0
