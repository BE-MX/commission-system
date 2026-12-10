chcp 65001 >nul
@echo off
rem Double-click to remove the Ark label print agent from this PC.
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0Uninstall.ps1"
pause
