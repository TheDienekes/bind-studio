"""BindStudio — the app.

The `hosas` package is the config core: it reads and writes the Gremlin
profile and the Elite binds and joins them. This package is the runtime: it
reads the physical sticks, feeds vJoy, and puts a native window on it.

    python -m bindstudio          # open the app

The engine deliberately reuses the Gremlin profile as its routing table, so
there is no new config format. Gremlin becomes optional, not obsolete: with
the engine toggled off, Gremlin can take the sticks back.
"""

__version__ = "0.1.0"
