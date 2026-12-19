# Removes the Ark label print agent: stops it, removes the logon shortcut, deletes its settings.
# This file must stay UTF-8 with BOM.

$ErrorActionPreference = 'Stop'
$appDir = Join-Path $env:LOCALAPPDATA 'ArkLabelPrintAgent'
Get-CimInstance Win32_Process -Filter "Name='powershell.exe'" -ErrorAction SilentlyContinue |
    Where-Object { $_.CommandLine -like '*ArkLabelPrintAgent*PrintAgent.ps1*' } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
$shortcut = Join-Path ([Environment]::GetFolderPath('Startup')) '方舟标签打印.lnk'
if (Test-Path $shortcut) { Remove-Item $shortcut -Force }
if (Test-Path $appDir) { Remove-Item $appDir -Recurse -Force }
Write-Host '已卸载方舟标签打印小程序。' -ForegroundColor Green
