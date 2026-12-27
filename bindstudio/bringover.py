"""Bring everything over from another copy of Bind Studio on this PC (say, the
source folder you used before you installed it): layouts, what your
controllers were taught, and the settings. The old copy is only read. What this
copy had before is kept in ``before-bring-over``."""

import os
import shutil
import time

#: What a data folder holds, relative to it.
ITEMS = ("hosas.toml", "profiles", os.path.join("bindstudio", "layouts"), os.path.join("bindstudio", "devices", "registry.json"),
         os.path.join("bindstudio", "devices", "maps"), "examples")


def find_data(folder: str) -> str:
    """The data folder in or above what the user picked, or ``""``."""
    probe = os.path.abspath(folder)
    for _ in range(4):
        if os.path.isdir(os.path.join(probe, "profiles")) and os.path.isdir(os.path.join(probe, "bindstudio", "layouts")):
            return probe
        probe = os.path.dirname(probe)
    return ""


def bring_over(source: str, dest: str) -> int:
    """Copy the data of ``source`` into ``dest``. Returns the number of layouts."""
    src = find_data(source)
    if not src:
        raise ValueError("There is no Bind Studio data in that folder. Pick the folder that holds \"profiles\" and \"bindstudio\".")
    if os.path.normcase(os.path.realpath(src)) == os.path.normcase(os.path.realpath(dest)):
        raise ValueError("That is the copy you are using now.")
    backup = os.path.join(dest, "before-bring-over", time.strftime("%Y%m%d-%H%M%S"))
    for item in ITEMS:
        a, b = os.path.join(src, item), os.path.join(dest, item)
        if not os.path.exists(a):
            continue
        if os.path.exists(b):
            os.makedirs(os.path.dirname(os.path.join(backup, item)), exist_ok=True)
            (shutil.copytree if os.path.isdir(b) else shutil.copy2)(b, os.path.join(backup, item))
        if os.path.isdir(a):
            shutil.copytree(a, b, dirs_exist_ok=True)
        else:
            os.makedirs(os.path.dirname(b), exist_ok=True)
            shutil.copy2(a, b)
    profiles = os.path.join(src, "profiles")
    return sum(os.path.isfile(os.path.join(profiles, d, "profile.json")) for d in os.listdir(profiles))
