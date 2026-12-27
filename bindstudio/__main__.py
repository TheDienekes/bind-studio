# Absolute import on purpose: PyInstaller runs this file as a top-level script (no package), where a relative import fails.
from bindstudio.app import main

raise SystemExit(main())
