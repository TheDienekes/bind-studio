"""Join the Gremlin profile and the Elite binds into the full chain.

    RIGHT stick physical button 18  ->  vJoy button 12  ->  PrimaryFire

Neither file can produce that line alone. Gremlin knows physical 18 goes to
virtual 12; Elite only knows Joy_12. The join happens on the vJoy input.

Two inverse views fall out of the same data and are the reason the tool
exists:

  wasted  physical inputs Gremlin maps but Elite binds to nothing
  dead    Elite binds pointing at a vJoy input Gremlin never populates
          (these look fine in the menu and do nothing when pressed)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from .model import POV_DIRECTIONS, EliteBinding, GremlinMapping, VJoyTarget


@dataclass
class Chain:
    """One row of the joined view."""

    mode: str
    mapping: Optional[GremlinMapping]
    target: VJoyTarget
    bindings: list = field(default_factory=list)
    direction: Optional[str] = None  # hats only
    half: Optional[str] = None  # axis used as a button: Pos / Neg

    @property
    def physical(self):
        return self.mapping.physical if self.mapping else None

    def facet(self):
        """What distinguishes this row from others on the same vJoy input."""
        return self.direction or (f"half:{self.half}" if self.half else None)

    def target_label(self) -> str:
        if self.direction:
            return f"{self.target.label()} {self.direction}"
        if self.half:
            return f"{self.target.label()} {self.half}"
        return self.target.label()

    def elite_key(self) -> str:
        return self.target.elite_key(self.direction, self.half) or ""

    def functions(self) -> list:
        return [b.describe() for b in self.bindings]

    def function_text(self) -> str:
        return ", ".join(self.functions()) if self.bindings else "-"


@dataclass
class JoinedModel:
    chains: list = field(default_factory=list)
    wasted: list = field(default_factory=list)  # list[Chain] with no bindings
    dead: list = field(default_factory=list)  # list[EliteBinding]
    partial_hats: list = field(default_factory=list)  # (Chain-ish, [directions])
    profile: object = None
    binds: object = None
    config: object = None

    def bound_chains(self) -> list:
        return [c for c in self.chains if c.bindings]


def _facet(parsed) -> Optional[str]:
    """Hat direction, or axis half, or None for the plain input."""
    if parsed.direction:
        return parsed.direction
    if parsed.half:
        return f"half:{parsed.half}"
    return None


def _bindings_by_target(binds, aliases, config=None) -> dict:
    """(vjoy device, type, id) -> {facet: [EliteBinding]}

    The facet matters: Joy_XAxis and Joy_XAxis_Pos both land on vJoy axis 1,
    but one is an analogue binding and the other is a button. Merging them
    loses the digital one. The device comes from Elite's DeviceIndex, mapped
    back to a vJoy id through the config (default: index + 1).
    """
    out: dict = {}
    if binds is None:
        return out
    for binding in binds.vjoy_bindings(aliases):
        parsed = binding.parsed
        idx = getattr(binding, "device_index", 0) or 0
        device = config.vjoy_for_elite_index(idx) if config is not None and hasattr(config, "vjoy_for_elite_index") else idx + 1
        key = (device, parsed.input_type, parsed.input_id)
        out.setdefault(key, {}).setdefault(_facet(parsed), []).append(binding)
    return out


def build(profile, binds, config) -> JoinedModel:
    aliases = getattr(config, "vjoy_aliases", ("vjoy", "vjoy device"))
    model = JoinedModel(profile=profile, binds=binds, config=config)

    elite_index = _bindings_by_target(binds, aliases, config)
    populated = set()

    for mapping in sorted(
        getattr(profile, "mappings", []),
        key=lambda m: (
            m.physical.mode,
            m.target.input_type,
            m.target.input_id,
        ),
    ):
        target = mapping.target
        tkey = (target.device_id, target.input_type, target.input_id)
        populated.add(tkey)
        per_direction = elite_index.get(tkey, {})

        if target.input_type == "hat":
            bound_directions = [
                d for d in POV_DIRECTIONS if per_direction.get(d)
            ]
            if not bound_directions:
                chain = Chain(mapping.physical.mode, mapping, target)
                model.chains.append(chain)
                model.wasted.append(chain)
                continue
            for direction in bound_directions:
                model.chains.append(
                    Chain(
                        mapping.physical.mode,
                        mapping,
                        target,
                        list(per_direction[direction]),
                        direction,
                    )
                )
            unbound = [d for d in POV_DIRECTIONS if d not in bound_directions]
            if unbound:
                model.partial_hats.append((mapping, unbound))
            continue

        # Axis and button. The plain binding gets its own row; each axis half
        # bound as a button gets a separate row, because it is a separate
        # thing that must survive a regenerate intact.
        plain = per_direction.get(None, [])
        chain = Chain(mapping.physical.mode, mapping, target, list(plain))
        model.chains.append(chain)
        if not plain and len(per_direction) == 0:
            model.wasted.append(chain)

        for facet, bindings in sorted(per_direction.items(), key=lambda p: str(p[0])):
            if facet is None or not str(facet).startswith("half:"):
                continue
            model.chains.append(
                Chain(
                    mapping.physical.mode,
                    mapping,
                    target,
                    list(bindings),
                    half=str(facet).split(":", 1)[1],
                )
            )

    # Dead binds: Elite points at a vJoy input nothing in Gremlin populates.
    for tkey, per_direction in sorted(elite_index.items()):
        if tkey in populated:
            continue
        for bindings in per_direction.values():
            model.dead.extend(bindings)

    return model


def rows(model: JoinedModel, include_unbound: bool = True) -> list:
    """Flatten to printable rows: mode, physical, vJoy, Elite key, functions."""
    cfg = model.config
    out = []
    for chain in model.chains:
        if not include_unbound and not chain.bindings:
            continue
        physical = chain.physical
        out.append(
            {
                "mode": chain.mode,
                "physical": cfg.describe(physical) if physical else "-",
                "device": cfg.role_for(physical.device_id) if physical else "-",
                "input_type": chain.target.input_type,
                "vjoy": chain.target_label(),
                "elite_key": chain.elite_key(),
                "function": chain.function_text(),
                "bound": bool(chain.bindings),
            }
        )
    return out
