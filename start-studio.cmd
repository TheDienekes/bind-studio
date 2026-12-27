@echo off
rem Double-click to open BindStudio. No console window stays open: the app runs under
rem pythonw (the windowless interpreter). The technical console is: python -m bindstudio
setlocal
cd /d "%~dp0"
set "PYW="
where pythonw >nul 2>nul && set "PYW=pythonw"
if not defined PYW where pyw >nul 2>nul && set "PYW=pyw -3"
if defined PYW (
    start "" %PYW% -m bindstudio.studio
    exit /b 0
)
rem No windowless interpreter found: fall back to a visible one so errors can be read.
set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY where python >nul 2>nul && set "PY=python"
if not defined PY (
    echo   Python was not found. Install it from https://www.python.org/downloads/
    pause & exit /b 9009
)
title BindStudio
%PY% -m bindstudio.studio
if errorlevel 1 pause
endlocal
