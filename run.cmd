@echo off
rem SPDX-License-Identifier: MIT
rem Start the relay by double-click. Keeps the window open on an error, so a
rem failure can be read instead of flashing past.
cd /d "%~dp0"
py -3 apex4-ds4.py %*
if errorlevel 1 (
    echo.
    echo The relay exited with an error. Run install.ps1 -Check to find out why.
    pause
)
