"""Diff two Gremlin profiles and report which Elite bindings are now wrong.

This is the failure mode the tool is built around. Insert one button in
Gremlin and every vJoy number after it shifts by one. Elite still holds the
old numbers, so every bind below the insertion point now fires the wrong
thing - no warning, no error, and it all looks correct in the controls menu.

The useful question is not "which numbers changed" but "which of my bindings
changed meaning", which needs all three files.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional


@dataclass
class Move:
    physical: object
    old_target: object
    new_target: object


@dataclass
class Impact:
    binding: object
    target: object
    old_physical: Optional[object]
    new_physical: Optional[object]

    @property
    def kind(self) -> str:
        if self.old_physical is None:
            return "now live"
        if self.new_physical is None:
            return "now dead"
        return "changed hands"


@dataclass
class DiffResult:
    moved: list = field(default_factory=list)  # same physical, new vJoy target
    added: list = field(default_factory=list)  # mappings only in new
    removed: list = field(default_factory=list)  # mappings only in old
    impacts: list = field(default_factory=list)  # Elite bindings that changed meaning
    unchanged: int = 0

    @property
    def clean(self) -> bool:
        return not (self.moved or self.added or self.removed or self.impacts)


def diff_profiles(old, new, binds=None, config=None) -> DiffResult:
    result = DiffResult()

    old_by_physical = old.by_physical()
    new_by_physical = new.by_physical()

    def targets(mappings):
        return sorted(m.target.key() for m in mappings)

    for key, old_maps in sorted(old_by_physical.items()):
        new_maps = new_by_physical.get(key)
        if not new_maps:
            result.removed.extend(old_maps)
            continue
        if targets(new_maps) == targets(old_maps):
            result.unchanged += len(old_maps)
            continue
        # One physical input can drive several vJoy inputs, so compare the
        # sets and report each target that actually moved.
        old_targets = [m.target for m in old_maps]
        new_targets = [m.target for m in new_maps]
        for index in range(max(len(old_targets), len(new_targets))):
            before = old_targets[index] if index < len(old_targets) else None
            after = new_targets[index] if index < len(new_targets) else None
            if before is not None and after is not None:
                if before.key() != after.key():
                    result.moved.append(Move(old_maps[0].physical, before, after))
                else:
                    result.unchanged += 1
            elif before is not None:
                result.removed.append(old_maps[index])
            elif after is not None:
                result.added.append(new_maps[index])

    for key, new_maps in sorted(new_by_physical.items()):
        if key not in old_by_physical:
            result.added.extend(new_maps)

    if binds is not None:
        result.impacts = _impacts(old, new, binds, config)

    return result


def _driver(profile, input_type: str, input_id: int, mode: str = "Default"):
    """Which physical input populates this vJoy target, if any."""
    for mapping in profile.mappings:
        if (
            mapping.target.input_type == input_type
            and mapping.target.input_id == input_id
            and mapping.physical.mode == mode
        ):
            return mapping.physical
    for mapping in profile.mappings:  # any mode, as a fallback
        if (
            mapping.target.input_type == input_type
            and mapping.target.input_id == input_id
        ):
            return mapping.physical
    return None


def _impacts(old, new, binds, config) -> list:
    aliases = getattr(config, "vjoy_aliases", ("vjoy", "vjoy device"))
    impacts = []
    for binding in binds.vjoy_bindings(aliases):
        parsed = binding.parsed
        old_physical = _driver(old, parsed.input_type, parsed.input_id)
        new_physical = _driver(new, parsed.input_type, parsed.input_id)
        if old_physical == new_physical:
            continue
        impacts.append(
            Impact(binding, parsed, old_physical, new_physical)
        )
    return impacts


def format_report(result: DiffResult, config) -> str:
    lines = []
    describe = config.describe

    everyone = (
        [m.physical for m in result.moved]
        + [m.physical for m in result.removed]
        + [m.physical for m in result.added]
    )
    width = max([len(describe(p)) for p in everyone] + [20])

    if result.moved:
        lines.append(f"Moved ({len(result.moved)}) - physical input, new vJoy target:")
        for move in result.moved:
            lines.append(
                f"  {describe(move.physical):<{width}}  "
                f"{move.old_target.label():<12} ->  {move.new_target.label()}"
            )
        lines.append("")

    if result.removed:
        lines.append(f"Removed from profile ({len(result.removed)}):")
        for mapping in result.removed:
            lines.append(
                f"  {describe(mapping.physical):<{width}}  was {mapping.target.label()}"
            )
        lines.append("")

    if result.added:
        lines.append(f"Added to profile ({len(result.added)}):")
        for mapping in result.added:
            lines.append(
                f"  {describe(mapping.physical):<{width}}  now {mapping.target.label()}"
            )
        lines.append("")

    if result.impacts:
        lines.append(
            f"Elite bindings that changed meaning ({len(result.impacts)}) "
            "- THESE ARE NOW WRONG:"
        )
        for impact in result.impacts:
            old_text = describe(impact.old_physical) if impact.old_physical else "nothing"
            new_text = describe(impact.new_physical) if impact.new_physical else "nothing"
            lines.append(
                f"  {impact.binding.function:<28} {impact.binding.key:<14} "
                f"[{impact.kind}]"
            )
            lines.append(f"      was driven by {old_text}")
            lines.append(f"      now driven by {new_text}")
        lines.append("")

    if result.clean:
        lines.append("No vJoy numbering changed. Every Elite binding still means "
                     "what it meant.")
    else:
        lines.append(f"{result.unchanged} mapping(s) unchanged.")

    return "\n".join(lines)
