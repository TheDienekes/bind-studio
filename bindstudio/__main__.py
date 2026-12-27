# Absolute import on purpose: PyInstaller runs this file as a top-level script (no package), where a relative import fails.
import sys

if "--hidhide-allow" in sys.argv or "--hidhide-forget" in sys.argv:      # the installer and the uninstaller, already as administrator
    from bindstudio.hidhide import for_installer
    raise SystemExit(for_installer("--hidhide-allow" in sys.argv))

from bindstudio.app import main  # noqa: E402

raise SystemExit(main())
