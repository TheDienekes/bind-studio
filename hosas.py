#!/usr/bin/env python3
"""Launcher, so the tool runs without installing anything:

    python hosas.py show
    python hosas.py validate
    python hosas.py gui

Run with no arguments for the joined view; both files are asked for with a
file picker if you do not pass --gremlin / --binds.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from hosas.cli import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
