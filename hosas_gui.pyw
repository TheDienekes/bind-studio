#!/usr/bin/env python3
"""Double-click target that opens the window with no console behind it.

Windows runs a .pyw with pythonw.exe, so there is no console to flash past.
That also means there is nowhere for a crash to print, so anything that goes
wrong before the window appears is shown in a message box instead.
"""

import os
import sys
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def _report(title, message):
    """Say what went wrong somewhere the user can actually see it."""
    try:
        import tkinter
        from tkinter import messagebox

        root = tkinter.Tk()
        root.withdraw()
        messagebox.showerror(title, message)
        root.destroy()
    except Exception:
        # No tkinter means no message box either. Fall back to a file next to
        # this script, and tell the user about it via the console if there is
        # one (there will not be, under pythonw - hence the file).
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            "hosas-error.txt")
        try:
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(f"{title}\n\n{message}\n")
        except OSError:
            pass
        print(f"{title}\n\n{message}")


def main():
    try:
        from hosas.gui import main as gui_main
    except Exception:
        _report(
            "HOSAS could not start",
            "Python could not load the tool.\n\n"
            + traceback.format_exc()
            + "\nMake sure this file is still inside the hosas_tool folder, "
            "next to the 'hosas' directory.",
        )
        return 1

    try:
        import tkinter  # noqa: F401
    except Exception as exc:
        _report(
            "HOSAS needs tkinter",
            "This Python was built without tkinter, so the window cannot "
            f"open.\n\n{type(exc).__name__}: {exc}\n\n"
            f"Python in use:\n{sys.executable}\n\n"
            "Reinstall Python from python.org with 'tcl/tk and IDLE' ticked, "
            "or use the command line instead:\n"
            "    python hosas.py show",
        )
        return 2

    try:
        return gui_main()
    except Exception:
        _report("HOSAS stopped unexpectedly", traceback.format_exc())
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
