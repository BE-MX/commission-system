# Shared helpers for the Ark label print agent. Windows PowerShell 5.1 compatible (no ?? / ternary).
# This file must stay UTF-8 with BOM, otherwise Windows PowerShell 5.1 garbles the Chinese text.

$script:AgentVersion = '1.0.0'
$script:AppDir = Join-Path $env:LOCALAPPDATA 'ArkLabelPrintAgent'
$script:ConfigPath = Join-Path $script:AppDir 'config.json'
$script:TokenPath = Join-Path $script:AppDir 'token.dat'
$script:LogPath = Join-Path $script:AppDir 'agent.log'
$script:MaxLogBytes = 1MB
# TSPL Chinese fonts (TSS24.BF2) expect GB2312/GBK bytes.
$script:PrinterEncoding = [System.Text.Encoding]::GetEncoding(936)

function Write-AgentLog {
    param([string]$Message)
    if (-not (Test-Path $script:AppDir)) { New-Item -ItemType Directory -Path $script:AppDir -Force | Out-Null }
    if ((Test-Path $script:LogPath) -and (Get-Item $script:LogPath).Length -gt $script:MaxLogBytes) {
        Move-Item -Path $script:LogPath -Destination (Join-Path $script:AppDir 'agent.old.log') -Force
    }
    $line = '{0}  {1}' -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $Message
    Add-Content -Path $script:LogPath -Value $line -Encoding UTF8
}

function Get-AgentConfig {
    if (-not (Test-Path $script:ConfigPath)) { return $null }
    return Get-Content -Path $script:ConfigPath -Raw -Encoding UTF8 | ConvertFrom-Json
}

function Save-AgentConfig {
    param([Parameter(Mandatory)]$Config)
    if (-not (Test-Path $script:AppDir)) { New-Item -ItemType Directory -Path $script:AppDir -Force | Out-Null }
    $Config | ConvertTo-Json -Depth 4 | Set-Content -Path $script:ConfigPath -Encoding UTF8
}

# The token is encrypted with Windows DPAPI: only this Windows account on this PC can read it.
function Save-AgentToken {
    param([Parameter(Mandatory)][System.Security.SecureString]$Token)
    $Token | ConvertFrom-SecureString | Set-Content -Path $script:TokenPath -Encoding ASCII
}

function Get-AgentToken {
    if (-not (Test-Path $script:TokenPath)) { return $null }
    # Trim: Set-Content appends a line break that ConvertTo-SecureString rejects.
    # Fails when another Windows account saved the token (DPAPI is per account).
    $encrypted = (Get-Content -Path $script:TokenPath -Raw).Trim()
    try { $secure = $encrypted | ConvertTo-SecureString }
    catch { throw '凭证无法读取（可能是换了 Windows 账号），请用当前账号重新运行 install.bat' }
    return ConvertTo-PlainText $secure
}

function ConvertTo-PlainText {
    param([Parameter(Mandatory)][System.Security.SecureString]$Secure)
    $ptr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($Secure)
    try { return [Runtime.InteropServices.Marshal]::PtrToStringBSTR($ptr) }
    finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($ptr) }
}

function Initialize-AgentNetwork {
    # Windows PowerShell 5.1 still defaults to TLS 1.0 on some machines.
    [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
}

function Get-ApiStatusCode {
    param($ErrorRecord)
    $response = $ErrorRecord.Exception.Response
    if ($null -eq $response) { return 0 }
    try { return [int]$response.StatusCode } catch { return 0 }
}

# Returns the `data` field of the Ark envelope. Reads the body as UTF-8 explicitly because
# Windows PowerShell 5.1 decodes JSON without a charset header as ISO-8859-1.
function Invoke-ArkApi {
    param(
        [Parameter(Mandatory)][string]$BaseUrl,
        [Parameter(Mandatory)][string]$Token,
        [Parameter(Mandatory)][ValidateSet('GET', 'POST')][string]$Method,
        [Parameter(Mandatory)][string]$Path,
        $Body = $null
    )
    $uri = $BaseUrl.TrimEnd('/') + $Path
    $request = @{
        Method          = $Method
        Uri             = $uri
        Headers         = @{ 'X-Print-Agent-Token' = $Token }
        TimeoutSec      = 15
        UseBasicParsing = $true
    }
    if ($null -ne $Body) {
        $json = $Body | ConvertTo-Json -Compress -Depth 5
        $request.Body = [System.Text.Encoding]::UTF8.GetBytes($json)
        $request.ContentType = 'application/json; charset=utf-8'
    }
    $response = Invoke-WebRequest @request
    $text = [System.Text.Encoding]::UTF8.GetString($response.RawContentStream.ToArray())
    return ($text | ConvertFrom-Json).data
}

if (-not ('ArkRawPrinter' -as [type])) {
    Add-Type -TypeDefinition @'
using System;
using System.ComponentModel;
using System.Runtime.InteropServices;

public static class ArkRawPrinter
{
    [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
    public class DocInfo
    {
        [MarshalAs(UnmanagedType.LPWStr)] public string DocName;
        [MarshalAs(UnmanagedType.LPWStr)] public string OutputFile;
        [MarshalAs(UnmanagedType.LPWStr)] public string DataType;
    }

    [DllImport("winspool.drv", EntryPoint = "OpenPrinterW", SetLastError = true, CharSet = CharSet.Unicode)]
    static extern bool OpenPrinter(string name, out IntPtr handle, IntPtr defaults);
    [DllImport("winspool.drv", SetLastError = true)]
    static extern bool ClosePrinter(IntPtr handle);
    [DllImport("winspool.drv", EntryPoint = "StartDocPrinterW", SetLastError = true, CharSet = CharSet.Unicode)]
    static extern int StartDocPrinter(IntPtr handle, int level, [In, MarshalAs(UnmanagedType.LPStruct)] DocInfo info);
    [DllImport("winspool.drv", SetLastError = true)]
    static extern bool EndDocPrinter(IntPtr handle);
    [DllImport("winspool.drv", SetLastError = true)]
    static extern bool StartPagePrinter(IntPtr handle);
    [DllImport("winspool.drv", SetLastError = true)]
    static extern bool EndPagePrinter(IntPtr handle);
    [DllImport("winspool.drv", SetLastError = true)]
    static extern bool WritePrinter(IntPtr handle, byte[] bytes, int count, out int written);

    // Sends bytes untouched to the printer queue and returns the Windows spool job id.
    // RAW works for classic (v3) drivers; XPS_PASS is the pass-through type for v4 drivers.
    public static int Send(string printer, string docName, byte[] data)
    {
        IntPtr handle;
        if (!OpenPrinter(printer, out handle, IntPtr.Zero))
            throw new Win32Exception(Marshal.GetLastWin32Error(), "OpenPrinter failed: " + printer);
        try
        {
            int job = StartDocPrinter(handle, 1, new DocInfo { DocName = docName, DataType = "RAW" });
            if (job <= 0)
                job = StartDocPrinter(handle, 1, new DocInfo { DocName = docName, DataType = "XPS_PASS" });
            if (job <= 0)
                throw new Win32Exception(Marshal.GetLastWin32Error(), "StartDocPrinter failed");
            try
            {
                if (!StartPagePrinter(handle))
                    throw new Win32Exception(Marshal.GetLastWin32Error(), "StartPagePrinter failed");
                int written;
                bool ok = WritePrinter(handle, data, data.Length, out written);
                int error = Marshal.GetLastWin32Error();
                EndPagePrinter(handle);
                if (!ok || written != data.Length)
                    throw new Win32Exception(error, "WritePrinter failed");
            }
            finally
            {
                EndDocPrinter(handle);
            }
            return job;
        }
        finally
        {
            ClosePrinter(handle);
        }
    }
}
'@
}

function Send-RawLabels {
    param([Parameter(Mandatory)][string]$PrinterName, [Parameter(Mandatory)][string]$Payload, [string]$DocName = 'Ark labels')
    $text = $Payload
    if (-not $text.EndsWith("`n")) { $text += "`r`n" }
    $bytes = $script:PrinterEncoding.GetBytes($text)
    return [ArkRawPrinter]::Send($PrinterName, $DocName, $bytes)
}

# Win32_PrintJob/PrinterStatus are coarse; a stuck spool job is the final truth (see Wait-SpoolJob).
function Get-PrinterReadiness {
    param([Parameter(Mandatory)][string]$PrinterName)
    $escaped = $PrinterName.Replace('\', '\\').Replace("'", "\'")
    $printer = Get-CimInstance -ClassName Win32_Printer -Filter "Name='$escaped'" -ErrorAction SilentlyContinue
    if ($null -eq $printer) { return @{ ready = $false; status = 'NotFound' } }
    if ($printer.WorkOffline) { return @{ ready = $false; status = 'Offline' } }
    $errors = @{ 4 = 'NoPaper'; 6 = 'NoToner'; 7 = 'DoorOpen'; 8 = 'Jammed'; 9 = 'Offline'; 10 = 'ServiceRequested' }
    $state = [int]$printer.DetectedErrorState
    if ($errors.ContainsKey($state)) { return @{ ready = $false; status = $errors[$state] } }
    return @{ ready = $true; status = 'Normal' }
}

# Waits until Windows has handed the job to the printer. Returns $null on success or a
# Chinese reason the warehouse can act on. A job that never leaves the queue is removed so
# it cannot print by surprise later (the person re-queues it from the scanner page).
function Wait-SpoolJob {
    param([Parameter(Mandatory)][string]$PrinterName, [Parameter(Mandatory)][int]$JobId, [int]$TimeoutSec = 30)
    $deadline = (Get-Date).AddSeconds($TimeoutSec)
    while ((Get-Date) -lt $deadline) {
        $job = Get-PrintJob -PrinterName $PrinterName -ID $JobId -ErrorAction SilentlyContinue
        if ($null -eq $job) { return $null }
        $status = [string]$job.JobStatus
        if ($status -match 'Printed|Complete') { return $null }
        if ($status -match 'PaperOut') { return (Remove-StuckJob $PrinterName $JobId '打印机缺纸，请装好标签纸后重打') }
        if ($status -match 'Offline') { return (Remove-StuckJob $PrinterName $JobId '打印机未连接，请检查电源和 USB 线后重打') }
        if ($status -match 'Error|Blocked|UserIntervention') { return (Remove-StuckJob $PrinterName $JobId "打印机报错（$status），请检查打印机后重打") }
        Start-Sleep -Milliseconds 400
    }
    return (Remove-StuckJob $PrinterName $JobId '打印机一直没有出纸，请检查电源、USB 线和标签纸后重打')
}

function Remove-StuckJob {
    param([string]$PrinterName, [int]$JobId, [string]$Reason)
    Remove-PrintJob -PrinterName $PrinterName -ID $JobId -ErrorAction SilentlyContinue
    return $Reason
}

function Get-TestLabelPayload {
    return @(
        'SIZE 50 mm, 30 mm',
        'GAP 2 mm, 0 mm',
        'DIRECTION 1',
        'CLS',
        'QRCODE 20,24,M,4,A,0,"ARK-PRINT-TEST"',
        'TEXT 155,28,"TSS24.BF2",0,1,1,"方舟打印测试"',
        'TEXT 155,68,"TSS24.BF2",0,1,1,"标签打印正常"',
        'TEXT 155,112,"2",0,1,1,"ARK-PRINT-TEST"',
        'PRINT 1,1'
    ) -join "`r`n"
}
