# Shared helpers for the Ark label print agent. Windows PowerShell 5.1 compatible (no ?? / ternary).
# This file must stay UTF-8 with BOM, otherwise Windows PowerShell 5.1 garbles the Chinese text.

$script:AgentVersion = '1.1.0'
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

# Only HTTPS may carry the agent token; plain HTTP is allowed for this machine only (local testing).
function Test-ArkBaseUrl {
    param([Parameter(Mandatory)][string]$BaseUrl)
    return ($BaseUrl -match '^https://[^/\s]+$') -or ($BaseUrl -match '^http://(localhost|127\.0\.0\.1)(:\d+)?$')
}

# Returns the `data` field of the Ark envelope. Reads the body as UTF-8 explicitly because
# Windows PowerShell 5.1 decodes JSON without a charset header as ISO-8859-1.
# Redirects are refused so the token header is never replayed to another address.
function Invoke-ArkApi {
    param(
        [Parameter(Mandatory)][string]$BaseUrl,
        [Parameter(Mandatory)][string]$Token,
        [Parameter(Mandatory)][ValidateSet('GET', 'POST')][string]$Method,
        [Parameter(Mandatory)][string]$Path,
        $Body = $null
    )
    $base = $BaseUrl.TrimEnd('/')
    if (-not (Test-ArkBaseUrl $base)) { throw '方舟网址必须以 https:// 开头' }
    $request = @{
        Method             = $Method
        Uri                = $base + $Path
        Headers            = @{ 'X-Print-Agent-Token' = $Token }
        TimeoutSec         = 15
        UseBasicParsing    = $true
        MaximumRedirection = 0
    }
    if ($null -ne $Body) {
        $json = $Body | ConvertTo-Json -Compress -Depth 5
        $request.Body = [System.Text.Encoding]::UTF8.GetBytes($json)
        $request.ContentType = 'application/json; charset=utf-8'
    }
    $response = Invoke-WebRequest @request
    if ([int]$response.StatusCode -ge 300) { throw '方舟网址发生了跳转，请改用浏览器最终打开的 https 网址' }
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
    // Failures carry the spool job id (0 = nothing reached the queue) so the caller can clean up.
    public static int Send(string printer, string docName, byte[] data)
    {
        IntPtr handle;
        if (!OpenPrinter(printer, out handle, IntPtr.Zero))
            throw new ArkPrintException("OpenPrinter failed: " + printer, Marshal.GetLastWin32Error(), 0);
        int job = 0;
        try
        {
            job = StartDocPrinter(handle, 1, new DocInfo { DocName = docName, DataType = "RAW" });
            if (job <= 0)
                job = StartDocPrinter(handle, 1, new DocInfo { DocName = docName, DataType = "XPS_PASS" });
            if (job <= 0)
                throw new ArkPrintException("StartDocPrinter failed", Marshal.GetLastWin32Error(), 0);
            bool pageOk = StartPagePrinter(handle);
            int written = 0;
            bool writeOk = pageOk && WritePrinter(handle, data, data.Length, out written);
            int error = Marshal.GetLastWin32Error();
            bool endPageOk = !pageOk || EndPagePrinter(handle);
            bool endDocOk = EndDocPrinter(handle);
            if (!pageOk || !writeOk || written != data.Length || !endPageOk || !endDocOk)
                throw new ArkPrintException("Spooling failed (written " + written + "/" + data.Length + ")", error, job);
            return job;
        }
        finally
        {
            ClosePrinter(handle);
        }
    }
}

public class ArkPrintException : Exception
{
    public int JobId { get; private set; }
    public int ErrorCode { get; private set; }
    public ArkPrintException(string message, int errorCode, int jobId)
        : base(message + " (Win32 " + errorCode + ")")
    {
        ErrorCode = errorCode;
        JobId = jobId;
    }
}
'@
}

function Send-RawLabels {
    param([Parameter(Mandatory)][string]$PrinterName, [Parameter(Mandatory)][string]$Payload, [string]$DocName = 'Ark labels')
    $text = $Payload
    if (-not $text.EndsWith("`r`n")) { $text = $text.TrimEnd("`r", "`n") + "`r`n" }
    $bytes = $script:PrinterEncoding.GetBytes($text)
    return [ArkRawPrinter]::Send($PrinterName, $DocName, $bytes)
}

function Get-ArkPrintException {
    param($ErrorRecord)
    $ex = $ErrorRecord.Exception
    while ($null -ne $ex -and -not ($ex -is [ArkPrintException])) { $ex = $ex.InnerException }
    return $ex
}

# Win32_PrintJob/PrinterStatus are coarse; a stuck spool job is the final truth (see Wait-SpoolDelivery).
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

function New-Delivery {
    param([string]$Delivery, [string]$ErrorText = $null)
    return @{ delivery = $Delivery; error = $ErrorText }
}

function Get-QueueJob {
    param([string]$PrinterName, [int]$JobId)
    # -ErrorAction Stop: a failing queue query must not look like "the job already left the queue".
    $jobs = @(Get-PrintJob -PrinterName $PrinterName -ErrorAction Stop)
    return ($jobs | Where-Object { $_.Id -eq $JobId } | Select-Object -First 1)
}

# Cancels a job that cannot finish. Reports not_delivered only when the job verifiably left the
# queue before any label started printing; anything less certain is unknown.
function Stop-StuckJob {
    param([string]$PrinterName, [int]$JobId, [string]$Reason, [bool]$MayHavePrinted)
    try {
        Remove-PrintJob -PrinterName $PrinterName -ID $JobId -ErrorAction Stop
        $deadline = (Get-Date).AddSeconds(8)
        while ((Get-Date) -lt $deadline) {
            if ($null -eq (Get-QueueJob $PrinterName $JobId)) {
                if ($MayHavePrinted) { return (New-Delivery 'unknown' "$Reason；可能已打出一部分，请核对实物") }
                return (New-Delivery 'not_delivered' $Reason)
            }
            Start-Sleep -Milliseconds 400
        }
    } catch {
        Write-AgentLog "删除打印队列任务 $JobId 失败：$($_.Exception.Message)"
    }
    return (New-Delivery 'unknown' "$Reason；没能从打印队列删除，打印机恢复后可能还会打出，请在 Windows 打印队列里删除后再重打")
}

# Waits until Windows has handed the whole job to the printer and returns what can be proven:
# delivered (left the queue normally), not_delivered (cancelled before printing), or unknown.
# Windows only proves hand-off to the printer, not that paper came out. $OnTick runs every ~5 s.
function Wait-SpoolDelivery {
    param([Parameter(Mandatory)][string]$PrinterName, [Parameter(Mandatory)][int]$JobId, [int]$TimeoutSec = 30, [scriptblock]$OnTick = $null)
    $deadline = (Get-Date).AddSeconds($TimeoutSec)
    $nextTick = (Get-Date).AddSeconds(5)
    $mayHavePrinted = $false
    $deleting = $false
    $queryFailures = 0
    while ((Get-Date) -lt $deadline) {
        try {
            $queueJob = Get-QueueJob $PrinterName $JobId
            $queryFailures = 0
        } catch {
            $queryFailures++
            if ($queryFailures -ge 3) { return (New-Delivery 'unknown' "读不到 Windows 打印队列（$($_.Exception.Message)），请看一眼打印机") }
            Start-Sleep -Milliseconds 800
            continue
        }
        if ($null -eq $queueJob) {
            if ($deleting) { return (New-Delivery 'unknown' '打印任务在队列里被删除了，可能只打出一部分，请核对实物') }
            return (New-Delivery 'delivered')
        }
        $status = [string]$queueJob.JobStatus
        if ($status -match 'Printed|Complete') { return (New-Delivery 'delivered') }
        if ($status -match 'Deleting|Deleted') { $deleting = $true }
        if ($status -match 'Printing' -or [int]$queueJob.PagesPrinted -gt 0) { $mayHavePrinted = $true }
        if ($status -match 'PaperOut') { return (Stop-StuckJob $PrinterName $JobId '打印机缺纸' $mayHavePrinted) }
        if ($status -match 'Offline') { return (Stop-StuckJob $PrinterName $JobId '打印机未连接，请检查电源和 USB 线' $mayHavePrinted) }
        if ($status -match 'Error|Blocked|UserIntervention') { return (Stop-StuckJob $PrinterName $JobId "打印机报错（$status）" $mayHavePrinted) }
        if ($null -ne $OnTick -and (Get-Date) -ge $nextTick) {
            & $OnTick
            $nextTick = (Get-Date).AddSeconds(5)
        }
        Start-Sleep -Milliseconds 400
    }
    return (Stop-StuckJob $PrinterName $JobId '打印机一直没有出纸，请检查电源、USB 线和标签纸' $mayHavePrinted)
}

# Sends a payload and follows it until Windows proves the outcome. Used by the agent and the installer.
function Invoke-RawPrint {
    param([string]$PrinterName, [string]$Payload, [string]$DocName, [int]$TimeoutSec, [scriptblock]$OnTick = $null)
    try {
        $spoolId = Send-RawLabels -PrinterName $PrinterName -Payload $Payload -DocName $DocName
    } catch {
        $printError = Get-ArkPrintException $_
        if ($null -eq $printError -or $printError.JobId -le 0) {
            return (New-Delivery 'not_delivered' "发送到打印机失败：$($_.Exception.Message)")
        }
        return (Stop-StuckJob $PrinterName $printError.JobId "发送到打印机中途出错：$($printError.Message)" $true)
    }
    return (Wait-SpoolDelivery -PrinterName $PrinterName -JobId $spoolId -TimeoutSec $TimeoutSec -OnTick $OnTick)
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

