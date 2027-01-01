# installer/ — the one-package build

`build-installer.cmd` (run on Windows) → `dist\BindStudio-Setup-<version>.exe`. One download, one wizard, 1–2 UAC prompts:

| step | what | when |
|---|---|---|
| Bind Studio | PyInstaller onedir, no Python on the target PC | always |
| WebView2 runtime | window renderer | only if missing (old Win10) |
| vJoy 2.1.9.1 | virtual joystick driver, silent `/VERYSILENT /SUPPRESSMSGBOXES /NORESTART` | only if `vJoyInterface.dll` absent |
| HidHide 1.5.230 | device firewall, silent `/exenoui /qn /norestart` | only if its registry key absent |

First launch of an installed copy seeds `%LOCALAPPDATA%\BindStudio` (examples + shared VelocityOne layout); the dev tree is untouched. Inside the app: **Set up vJoy…** and **Hide sticks from game…** finish the driver config.

Redistributables are downloaded into `installer\redist\` by the build script (pinned URLs; not committed). Silent flags: vJoy `/VERYSILENT /SUPPRESSMSGBOXES /NORESTART` (Inno Setup), HidHide `/exenoui /qn /norestart` (winget manifest). Third-party notices: `THIRD-PARTY.txt` (installed next to the exe).

Not yet: code signing (Windows warns about an unsigned installer).

## Publishing a version

The app offers every published release to the people who have it (`bindstudio/updates.py`), so these have to be right:

1. Set the version in `bindstudio/app.py`, `installer/BindStudio.iss` and `installer/version.txt`. A test checks that they agree.
2. Build the installer, or take it from the "Installer" run on GitHub.
3. Make a release with the tag `v1.4.0` and attach `BindStudio-Setup-1.4.0.exe`. Don't rename the file, or nobody is offered it.
4. For a test version, use `1.4.0-beta.1` and tick "Set as a pre-release". Only people who switched on test versions get it.

To take a bad version back, delete the release or turn it into a draft: it is no longer offered. People who have it already need a newer version.

Updates started by the app run the installer with `/SILENT /UPDATE=1`. `tools/update-test.py` does a whole update on Windows.
