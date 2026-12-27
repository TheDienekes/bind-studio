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

Not yet: code signing (SmartScreen will warn on an unsigned setup — an OV cert ≈ $100–200/yr, or Azure Trusted Signing), auto-update, a first-run wizard for a PC that has never seen these sticks (Devices › Scan › Add as role works, but the example routing still carries the author's device GUIDs → needs a "start from a fresh routing" path).
