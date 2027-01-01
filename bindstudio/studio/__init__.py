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


def main(check: str = "", bring_from: str = "", update: bool = False) -> int:
    """``check``: ``BindStudio.exe --check-start file [folder]`` opens the same
    window out of sight, waits for the page, writes what happened to ``file``
    and closes. With ``folder`` it first brings everything over from there and
    lets the app restart itself; the restarted app writes the file.
    ``update``: ``--check-update file`` looks for a new version and presses
    Update, for tools/update-test.py."""
    try:
        import webview
    except ImportError:
        print("pywebview is not installed:  pip install pywebview hidapi")
        return 2
    from bindstudio.studio import single
    if (not check or update) and not single.claim():
        return 0
    if not _has_webview2():
        return 1
    from bindstudio.app import ROOT, Api

    started = _watch_start(os.path.join(ROOT, "start-problem.txt"))
    api = Api()
    api._started = started
    if check:
        api._overlay.settings["on"] = False
    window = webview.create_window(
        "Bind Studio", UI_PATH, js_api=api, width=1280, height=860, min_size=(820, 600),
        **({"x": -6000, "y": 0, "focus": False} if check or os.environ.get("BINDSTUDIO_OFFSCREEN") else {}),
    )
    api._window = window
    window.events.closed += lambda: _closed(window, api)
    # The icon goes through start(), which sets it on the window's own thread.
    # Never touch window.native from an event: those run on another thread, and
    # setting a property there holds Python's lock while it waits for a window
    # that is waiting for the same lock. That froze the app at random.
    webview.start(*([_check, (window, api, check, bring_from, update)] if check else []), icon=icon_path())
    return 0


def _has_webview2() -> bool:
    """The page needs Microsoft's WebView2. Without it pywebview falls back to
    Internet Explorer, which shows an empty window; say what is missing instead."""
    import sys
    if sys.platform != "win32":
        return True
    from webview.platforms import winforms
    if winforms.is_chromium:
        return True
    import ctypes
    ctypes.windll.user32.MessageBoxW(None, "Bind Studio needs Microsoft's WebView2, which is not on this PC.\n\n"
                                     "Run the Bind Studio installer again, it adds what is missing.", "Bind Studio", 0x10)
    return False


def _watch_start(path: str):
    """If the window is not up after 25 seconds, write down what every thread
    was doing, so that a freeze can be found afterwards. Returns the function
    that ends the watch."""
    import faulthandler
    try:
        log = open(path, "w", encoding="utf-8")
        faulthandler.dump_traceback_later(25, file=log)
    except (OSError, ValueError, RuntimeError):
        return lambda: None

    def started() -> None:
        faulthandler.cancel_dump_traceback_later()
        if not log.closed:
            quiet = log.tell() == 0 and os.path.getsize(path) == 0
            log.close()
            if quiet:
                os.remove(path)
    return started


def _closed(window, api) -> None:
    """The main window closes the console with it: it has no engine alone."""
    import webview
    api.shutdown()
    for other in list(webview.windows):
        if other is not window:
            other.destroy()


def _check(window, api, out: str, bring_from: str, update: bool = False) -> None:
    import json
    import time
    began = time.time()
    report = {"ok": False}
    try:
        report["loaded"] = window.events.loaded.wait(15)
        while time.time() - began < 20 and not window.evaluate_js("!!(window.A && A.S) || (typeof A !== 'undefined' && !!A.S)"):
            time.sleep(.1)
        report["seconds"] = round(time.time() - began, 1)
        state = api.state()
        report.update(roles=state["roles"], layout=(state["profile_info"] or {}).get("name"), layouts=len(state["profiles"]),
                      setup_shown=window.evaluate_js("!document.getElementById('setup').classList.contains('hidden')"))
        report["ok"] = bool(report["loaded"]) and report["seconds"] < 20
        if update:
            window.evaluate_js("showMode('app'); call('update_check'); 1")
            until = time.time() + 60
            while time.time() < until and not window.evaluate_js("!!document.querySelector('#upd .primary')"):
                time.sleep(.5)
            report["card"] = window.evaluate_js("document.getElementById('upd').textContent")
            with open(out, "w", encoding="utf-8") as fh:      # a good update ends this process
                json.dump(report, fh, indent=1)
            window.evaluate_js("document.querySelector('#upd .primary').click(); 1")
            time.sleep(2)
            while api._updates.view()["state"] != "idle":
                time.sleep(.5)
            report.update(ok=False, error=api._updates.view()["error"])
        if bring_from:
            api._pick_folder = lambda *_a, **_k: bring_from
            api._restart_args = ["--check-start", out]
            window.evaluate_js("bringOver(); 1")
            time.sleep(15)                    # the restart ends this process long before
            report.update(ok=False, error="it did not restart")
    except Exception as exc:
        report["error"] = f"{type(exc).__name__}: {exc}"
    with open(out, "w", encoding="utf-8") as fh:
        json.dump(report, fh, indent=1)
    window.destroy()


if __name__ == "__main__":
    raise SystemExit(main())
