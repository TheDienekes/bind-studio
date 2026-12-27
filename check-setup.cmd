@echo off
rem Double-click this if the window will not open. It reports which Python is
rem being used, whether tkinter is present, and whether a window can actually
rem be created - then waits so you can read the answer.

setlocal
cd /d "%~dp0"
title HOSAS setup check

set "PYTHON="
where py >nul 2>nul && set "PYTHON=py"
if not defined PYTHON where python >nul 2>nul && set "PYTHON=python"

if not defined PYTHON (
    echo.
    echo   Python was not found on this PC.
    echo   Install it from https://www.python.org/downloads/ and tick both
    echo   "Add python.exe to PATH" and "tcl/tk and IDLE" during setup.
    echo.
    pause
    exit /b 9009
)

"%PYTHON%" hosas.py env
echo.
pause
