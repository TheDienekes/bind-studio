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

1. Set the version in `bindstudio/app.py`, `installer/BindStudio.iss` and `installer/version.txt`, and write `docs/releases/<version>.md`. A test checks that they agree. A test version is called `1.4.0-beta.1`.
2. Merge it to main. GitHub tests it, builds the installer, lets an older version update itself to it, and puts a draft on the [Releases](https://github.com/TheDienekes/bind-studio/releases) page with the installer attached. Only the owner sees a draft.
3. Open the draft, read it and press **Publish release**. From then on the app offers it. Don't rename the installer or the tag, or nobody is offered it. Test versions only go to people who switched them on.

To take a bad version back, delete the release or turn it into a draft: it is no longer offered. People who have it already need a newer version.

Updates started by the app run the installer with `/SILENT /UPDATE=1`. `tools/update-test.py` does a whole update on Windows.
