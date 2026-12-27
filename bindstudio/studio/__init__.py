"""BindStudio Studio - the guided app, a clean build.

Same engine, same ``Api`` as the console (``python -m bindstudio``); a
different window and a different front-end: seven setup screens, a Home with
three cards, and a Details accordion for the technical view. The console is
untouched - both can run from the same install.

    python -m bindstudio.studio
"""

from __future__ import annotations

import os

HERE = os.path.dirname(os.path.abspath(__file__))
UI_PATH = os.path.join(HERE, "index.html")


def icon_path():
    """assets/icon.ico from tools/make_icon.py (dev tree), or next to a frozen exe."""
    import sys
    for base in (os.path.dirname(os.path.dirname(HERE)),
                 os.path.dirname(os.path.abspath(sys.executable)),
                 getattr(sys, "_MEIPASS", "")):
        p = os.path.join(base, "assets", "icon.ico")
        if base and os.path.isfile(p):
            return p
    return None


def apply_icon(window) -> None:
    """Title-bar / taskbar icon. pywebview has no API for it, but on Windows the
    window is a WinForms Form reachable as window.native; setting its Icon works.
    Best effort - a missing icon or a different backend changes nothing."""
    path = icon_path()
    if not path:
        return
    try:
        import clr  # noqa: F401  (pythonnet - pywebview's Windows backend brings it)
        from System.Drawing import Icon  # type: ignore
        form = getattr(window, "native", None)
        if form is not None:
            form.Icon = Icon(path)
    except Exception:
        pass


def main() -> int:
    try:
        import webview
    except ImportError:
        print("pywebview is not installed:  pip install pywebview hidapi")
        return 2
    from bindstudio.app import Api

    api = Api()
    window = webview.create_window(
        "Bind Studio", UI_PATH, js_api=api, width=1280, height=860, min_size=(820, 600),
    )
    api._window = window
    window.events.closed += api.shutdown
    window.events.shown += lambda: apply_icon(window)
    webview.start()
    return 0
