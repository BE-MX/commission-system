chcp 65001 >nul
@echo off
rem Double-click to install or update the Ark label print agent. No administrator rights needed.
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0Install.ps1"
pause
