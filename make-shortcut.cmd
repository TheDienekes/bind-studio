@echo off
rem Makes a proper "BindStudio" shortcut with the logo icon on your Desktop and in the
rem Start menu. A .cmd file cannot carry an icon; a shortcut (.lnk) can. It launches
rem the app under pythonw (no console window). Pin the Desktop one to the taskbar if
rem you like (right-click > Pin to taskbar).
setlocal
cd /d "%~dp0"
if not exist assets\icon.ico (
    echo Building the icon first...
    python tools\make_icon.py || (echo   needs Pillow:  pip install pillow   & pause & exit /b 1)
)
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$pyw = (Get-Command pythonw -ErrorAction SilentlyContinue).Source; if (-not $pyw) { $pyw = (Get-Command python).Source };" ^
  "$sh = New-Object -ComObject WScript.Shell;" ^
  "foreach ($dir in @([Environment]::GetFolderPath('Desktop'), (Join-Path $env:APPDATA 'Microsoft\Windows\Start Menu\Programs'))) {" ^
  "  $s = $sh.CreateShortcut((Join-Path $dir 'BindStudio.lnk'));" ^
  "  $s.TargetPath = $pyw; $s.Arguments = '-m bindstudio.studio'; $s.WorkingDirectory = '%~dp0';" ^
  "  $s.IconLocation = '%~dp0assets\icon.ico,0'; $s.Description = 'BindStudio - set up your controls'; $s.WindowStyle = 7; $s.Save();" ^
  "  Write-Host ('created ' + (Join-Path $dir 'BindStudio.lnk')) }"
echo.
echo Done. The old start-studio.cmd still works; the shortcuts are the pretty way in.
pause
endlocal
