@echo off
rem One-package build: BindStudio-Setup-<version>.exe in dist\
rem   1. build-exe.cmd            -> dist\BindStudio\BindStudio.exe (PyInstaller onedir)
rem   2. fetch driver redists      -> installer\redist\  (skipped when already there)
rem   3. Inno Setup (ISCC.exe)     -> dist\BindStudio-Setup-<version>.exe
rem Needs: Python 3.11+ with pip, Inno Setup 6 (https://jrsoftware.org/isdl.php), curl (in Windows 10+).
setlocal
cd /d "%~dp0"
for /f "tokens=3 delims= " %%V in ('findstr /b "APP_VERSION" bindstudio\app.py') do set VERSION=%%~V
if not "%~1"=="" set VERSION=%~1

call build-exe.cmd nopause || (echo exe build failed & pause & exit /b 1)

set R=installer\redist
if not exist "%R%" mkdir "%R%"
rem pinned upstream releases - bump deliberately, then re-test the silent flags in BindStudio.iss
if not exist "%R%\vJoySetup.exe"                 curl -L -o "%R%\vJoySetup.exe"                 https://github.com/jshafer817/vJoy/releases/download/v2.1.9.1/vJoySetup.exe
if not exist "%R%\HidHide_Setup.exe"             curl -L -o "%R%\HidHide_Setup.exe"             https://github.com/nefarius/HidHide/releases/download/v1.5.230.0/HidHide_1.5.230_x64.exe
if not exist "%R%\MicrosoftEdgeWebview2Setup.exe" curl -L -o "%R%\MicrosoftEdgeWebview2Setup.exe" https://go.microsoft.com/fwlink/p/?LinkId=2124703
for %%F in ("%R%\vJoySetup.exe" "%R%\HidHide_Setup.exe" "%R%\MicrosoftEdgeWebview2Setup.exe") do (
  if not exist %%F (echo missing %%F & pause & exit /b 1)
)

set ISCC=
for %%P in ("%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe" "%ProgramFiles%\Inno Setup 6\ISCC.exe" "%LocalAppData%\Programs\Inno Setup 6\ISCC.exe") do (
  if not defined ISCC if exist %%P set ISCC=%%~P
)
if not defined ISCC (echo Inno Setup 6 not found - install it from https://jrsoftware.org/isdl.php & pause & exit /b 1)

"%ISCC%" /DAppVersion=%VERSION% installer\BindStudio.iss || (echo installer build failed & pause & exit /b 1)
echo.
echo Built: %~dp0dist\BindStudio-Setup-%VERSION%.exe
echo Test it on a clean Windows VM (no Python, no vJoy, no HidHide) before shipping.
pause
endlocal
