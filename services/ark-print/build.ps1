param([string]$BuildDir = '', [switch]$CompileOnly)
$ErrorActionPreference = 'Stop'
$root = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '../..'))
if (-not $BuildDir) { $BuildDir = Join-Path $root 'tmp/ark-print-build' }
$BuildDir = [IO.Path]::GetFullPath($BuildDir)
New-Item -ItemType Directory -Force -Path $BuildDir | Out-Null
$fx = Join-Path $env:WINDIR 'Microsoft.NET/Framework64/v4.0.30319'
$compiler = Join-Path $fx 'csc.exe'
function Invoke-Checked([string]$File,[string[]]$Options) {
    & $File @Options
    if ($LASTEXITCODE -ne 0) { throw "Failed: $File ($LASTEXITCODE)" }
}
Push-Location $BuildDir
try {
    Invoke-Checked 'python' @((Join-Path $PSScriptRoot 'assets.py'))
    $common = @('/nologo','/target:winexe','/platform:x64','/codepage:65001','/optimize+','/utf8output','/warnaserror','/nowarn:0649','/win32icon:Ark.ico',
        '/r:System.Windows.Forms.dll','/r:Microsoft.CSharp.dll','/r:System.dll','/r:System.Core.dll','/r:System.Drawing.dll','/r:System.Net.Http.dll','/r:System.ServiceProcess.dll',
        '/r:System.Security.dll','/r:System.Web.Extensions.dll','/r:System.Xaml.dll',('/lib:' + $fx + '\WPF'),
        '/r:WindowsBase.dll','/r:PresentationCore.dll','/r:PresentationFramework.dll')
    $sources = @(Get-ChildItem -LiteralPath $PSScriptRoot -Filter '*.cs' | Where-Object Name -NotLike 'Console*.cs' | ForEach-Object FullName)
    $ui = @(Get-ChildItem -LiteralPath $PSScriptRoot -Filter 'Console*.cs' | ForEach-Object FullName)
    $ui += ('/resource:' + (Join-Path $PSScriptRoot 'Console.xaml') + ',ArkPrint.Console.xaml')
    Invoke-Checked $compiler ($common + @('/out:ArkPrint.exe',('/win32manifest:' + (Join-Path $PSScriptRoot 'app.manifest'))) + $sources + $ui)
    Invoke-Checked $compiler ($common + @('/define:SERVICE','/out:ArkPrint.Service.exe') + $sources)
    Invoke-Checked $compiler ($common + @('/define:SELFTEST','/target:exe','/main:ArkPrint.SelfTest','/out:Check.exe') + $sources + $ui)
    Invoke-Checked (Join-Path $BuildDir 'Check.exe') @()
    Invoke-Checked (Join-Path $BuildDir 'Check.exe') @('visible-start')
    Invoke-Checked (Join-Path $BuildDir 'Check.exe') @('hidden-exit')
    Invoke-Checked (Join-Path $BuildDir 'Check.exe') @('login-definition')
    if ($CompileOnly) { return }
    $toolDir = Join-Path $root 'tmp/ark-print-tools'
    $wix = Join-Path $toolDir 'wix.exe'
    if (-not (Test-Path -LiteralPath $wix)) {
        Invoke-Checked 'dotnet' @('tool','install','wix','--tool-path',$toolDir,'--version','4.0.6')
    }
    $extensions = @()
    foreach ($id in @('WixToolset.UI.wixext','WixToolset.Util.wixext')) {
        if (-not (Test-Path -LiteralPath ".wix/extensions/$id/4.0.6/wixext4/$id.dll")) {
            Invoke-Checked $wix @('extension','add',"$id/4.0.6")
        }
        $extensions += @('-ext',$id)
    }
    Invoke-Checked $wix (@('build',(Join-Path $PSScriptRoot 'Package.wxs'),'-arch','x64','-culture','zh-CN','-o','ArkPrint-1.2.3-x64.msi') + $extensions)
    Invoke-Checked 'python' @((Join-Path $PSScriptRoot 'verify_package.py'))
    Get-FileHash -Algorithm SHA256 -LiteralPath 'ArkPrint-1.2.3-x64.msi'
} finally { Pop-Location }
