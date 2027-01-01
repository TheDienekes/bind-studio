@echo off
rem Build BindStudio.exe so HidHide can whitelist it (HidHide only accepts .exe process images;
rem a .py file is not a process, and Store Python's python3.11.exe lives under WindowsApps
rem where HidHide cannot reference it).
rem Output: dist\BindStudio\BindStudio.exe - run it from there; it finds hosas.toml,
rem profiles\ and bindstudio\layouts\ in this folder (two levels up from the exe).
setlocal
cd /d "%~dp0"
call build-overlay.cmd || (echo overlay build failed & pause & exit /b 1)
set PY=python
where py >nul 2>&1 && set PY=py -3
%PY% -m pip install --upgrade pyinstaller pywebview hidapi || (echo pip failed & pause & exit /b 1)
rem seed\ = what a fresh install copies into %%LOCALAPPDATA%%\BindStudio on first run (no personal files)
set ICON=
if exist assets\icon.ico set ICON=--icon assets\icon.ico
if not exist assets\icon.ico echo (no assets\icon.ico yet - run: python tools\make_icon.py  for the launcher icon)
%PY% -m PyInstaller --noconfirm --clean --windowed --name BindStudio %ICON% ^
  --collect-all webview --collect-all hid --hidden-import hid ^
  --exclude-module PyInstaller --exclude-module setuptools --exclude-module pkg_resources --exclude-module cryptography ^
  --exclude-module bcrypt --exclude-module jinja2 --exclude-module pyreadline3 --exclude-module readline --exclude-module win32com ^
  --exclude-module pythoncom --exclude-module pywintypes --exclude-module pywin --exclude-module importlib_metadata --exclude-module packaging ^
  --exclude-module unittest --exclude-module pefile --exclude-module altgraph ^
  --add-data "bindstudio\ui;bindstudio\ui" ^
  --add-data "bindstudio\studio\index.html;bindstudio\studio" ^
  --add-data "bindstudio\studio\viewer3d.js;bindstudio\studio" ^
  --add-data "bindstudio\studio\photo.js;bindstudio\studio" ^
  --add-data "bindstudio\known.json;bindstudio" ^
  --add-data "bindstudio\studio\fonts;bindstudio\studio\fonts" ^
  --add-data "overlay\bin\BindStudioOverlay.exe;." ^
  --add-data "overlay\bin\fonts;fonts" ^
  --version-file installer\version.txt ^
  --add-data "examples\HOSAS-EliteDangerous.xml;seed\examples" ^
  --add-data "examples\HOSAS.3.0.binds;seed\examples" ^
  --add-data "examples\devices.json;seed\examples" ^
  --add-data "examples\FlightStick-Dual.binds;seed\examples" ^
  --add-data "bindstudio\layouts\velocityone.json;seed\bindstudio\layouts" ^
  --add-data "assets\icon.ico;assets" ^
  bindstudio\__main__.py
if errorlevel 1 (echo build failed & pause & exit /b 1)
%PY% tools\make-licences.py || (echo licence texts failed & pause & exit /b 1)
echo.
echo Built: %~dp0dist\BindStudio\BindStudio.exe   (opens Studio; BindStudio.exe --console for the console)
echo HidHide: in the app press "Hide sticks from game..." (whitelists this exe, hides the sticks, cloak on).
if /i not "%~1"=="nopause" pause
endlocal
