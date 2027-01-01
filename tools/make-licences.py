"""Collect the licence texts of everything inside BindStudio.exe and the
installer into dist/LICENCES.txt. build-exe.cmd runs it after the build, with
the same Python, so the texts match the versions that were packed."""

import importlib.metadata
import os
import re
import sys

from PyInstaller.archive.readers import CArchiveReader

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DIST = os.path.join(ROOT, "dist")
#: the folder a package is imported by -> its name on PyPI, where they differ
NAMES = {"webview": "pywebview", "hid": "hidapi", "clr": "pythonnet", "win32ctypes": "pywin32-ctypes"}
#: its package carries no licence file, only the word MIT
NO_FILE = {"proxy-tools": "MIT licence, Copyright (c) Jonathan Tushman. https://github.com/jtushman/proxy_tools"}
OURS = {"bindstudio", "hosas"}


def packed() -> set:
    """The top-level modules inside the exe."""
    exe = CArchiveReader(os.path.join(DIST, "BindStudio", "BindStudio.exe"))
    names = set()
    for entry in exe.toc:
        if entry.upper().startswith("PYZ"):
            names |= {n.split(".")[0] for n in exe.open_embedded_archive(entry).toc}
    return names | {n.split(".")[0] for n in os.listdir(os.path.join(DIST, "BindStudio", "_internal"))}


def texts(dist) -> list:
    found = [f for f in dist.files or [] if re.search(r"(licen[sc]e|copying|notice)[^/]*$", str(f), re.I)]
    if dist.metadata["Name"] == "hidapi":             # offered under three licences, used under the BSD one
        found = [f for f in found if "bsd" in str(f).lower()]
    return [f.read_text(encoding="utf-8").strip() for f in found]


def main() -> int:
    parts, missing = [], []
    owners = importlib.metadata.packages_distributions()
    projects = set()
    for module in packed() - set(sys.stdlib_module_names) - OURS:
        projects |= {NAMES.get(module) or p for p in owners.get(module, [NAMES.get(module)]) if NAMES.get(module) or p}
    for name in sorted(projects, key=str.lower):
        dist = importlib.metadata.distribution(name)
        body = texts(dist) or [NO_FILE.get(re.sub(r"[-_.]+", "-", name).lower(), "")]
        if not body[0]:
            missing.append(name)
        parts.append((f"{dist.metadata['Name']} {dist.version}", body))
    with open(os.path.join(sys.base_prefix, "LICENSE.txt"), encoding="utf-8") as fh:
        parts.append((f"Python {sys.version.split()[0]}", [fh.read().strip()]))
    parts.append(("PyInstaller bootloader", ["GPL 2.0 or later, with an exception that allows programs built with it to be\n"
                                             "distributed under any licence. https://pyinstaller.org/en/stable/license.html"]))
    folder = os.path.join(ROOT, "installer", "licences")
    for entry in sorted(os.listdir(folder)):
        with open(os.path.join(folder, entry), encoding="utf-8") as fh:
            parts.append((os.path.splitext(entry)[0], [fh.read().strip()]))
    if missing:
        print("no licence text for:", ", ".join(missing))
        return 1
    with open(os.path.join(DIST, "LICENCES.txt"), "w", encoding="utf-8") as fh:
        for title, body in parts:
            fh.write("=" * 78 + f"\n{title}\n" + "=" * 78 + "\n\n" + "\n\n".join(body) + "\n\n")
    print("licence texts:", ", ".join(t for t, _ in parts))
    return 0


if __name__ == "__main__":
    sys.exit(main())
