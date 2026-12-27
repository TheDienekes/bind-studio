@echo off
rem Double-click this to open the HOSAS mapping tool.
rem
rem Unlike double-clicking hosas.py, this window stays open if anything goes
rem wrong, so you can actually read the error instead of watching it flash past.

setlocal
cd /d "%~dp0"
title HOSAS mapping tool

rem Prefer the py launcher; fall back to python on PATH.
set "PYTHON="
where py >nul 2>nul && set "PYTHON=py"
if not defined PYTHON where python >nul 2>nul && set "PYTHON=python"

if not defined PYTHON (
    echo.
    echo   Python was not found on this PC.
    echo.
    echo   Install it from https://www.python.org/downloads/ and tick both
    echo   "Add python.exe to PATH" and "tcl/tk and IDLE" during setup.
    echo.
    pause
    exit /b 9009
)

echo Starting the HOSAS mapping tool...
"%PYTHON%" hosas.py gui %*
set "RC=%ERRORLEVEL%"

if not "%RC%"=="0" (
    echo.
    echo   The tool exited with code %RC%. The message above says why.
    echo.
    echo   For a full diagnosis, run:  "%PYTHON%" hosas.py env
    echo.
    pause
)

exit /b %RC%
