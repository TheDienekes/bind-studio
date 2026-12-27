"""Checks on the Elite bindings folder itself, rather than one file.

The folder-level failure worth catching: two files in the Bindings folder
sharing the same internal PresetName stops Elite saving control changes
entirely, and shows no error while doing it.
"""

from __future__ import annotations

import os
from collections import defaultdict

from .binds import scan_bindings_dir, split_filename
from .model import ERROR, INFO, WARNING, Issue


def check_bindings_dir(directory: str) -> list:
    issues = []
    if not directory or not os.path.isdir(directory):
        return [
            Issue(
                WARNING,
                "NO_BINDINGS_DIR",
                f"bindings folder not found: {directory or '(not given)'}",
                r"Expected %LOCALAPPDATA%\Frontier Developments\Elite Dangerous"
                r"\Options\Bindings",
            )
        ]

    entries = scan_bindings_dir(directory)
    if not entries:
        return [Issue(INFO, "EMPTY_BINDINGS_DIR", f"no .binds files in {directory}")]

    by_preset = defaultdict(list)
    for path, binds, error in entries:
        name = os.path.basename(path)
        if error:
            issues.append(
                Issue(
                    ERROR,
                    "UNPARSEABLE",
                    f"{name} could not be parsed",
                    error,
                )
            )
            continue

        stem, major, minor = split_filename(path)
        if binds.preset_name:
            by_preset[binds.preset_name].append((name, stem))
            if binds.preset_name != stem:
                issues.append(
                    Issue(
                        ERROR,
                        "PRESET_MISMATCH",
                        f"{name}: PresetName '{binds.preset_name}' does not match "
                        f"filename stem '{stem}'",
                        "Elite will not load this preset.",
                    )
                )
        else:
            issues.append(
                Issue(
                    WARNING,
                    "NO_PRESET_NAME",
                    f"{name} has no PresetName attribute",
                )
            )
        if major is None:
            issues.append(
                Issue(
                    WARNING,
                    "NO_VERSION_SUFFIX",
                    f"{name} has no .N.N version suffix",
                    "Elite expects names like HOSAS.3.0.binds; without it the "
                    "file may be ignored.",
                )
            )

    for preset, files in sorted(by_preset.items()):
        if len(files) > 1:
            names = ", ".join(sorted(n for n, _ in files))
            issues.append(
                Issue(
                    ERROR,
                    "DUPLICATE_PRESET",
                    f"{len(files)} files share PresetName '{preset}': {names}",
                    "Two files with the same internal PresetName stop Elite "
                    "saving control changes entirely, with no error shown. "
                    "Delete or rename all but one.",
                )
            )

    custom = [
        os.path.basename(p)
        for p, b, e in entries
        if os.path.basename(p).lower().startswith("custom.")
    ]
    if custom:
        issues.append(
            Issue(
                INFO,
                "CUSTOM_PRESET",
                f"Elite's own scratch preset is present: {', '.join(custom)}",
                "Elite overwrites this whenever controls change in-game. Work "
                "from a named preset if you want your edits to survive.",
            )
        )

    return sorted(issues, key=lambda i: i.sort_key())
