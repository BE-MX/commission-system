# Shared helpers for the Ark label print agent. Windows PowerShell 5.1 compatible (no ?? / ternary).
# This file must stay UTF-8 with BOM, otherwise Windows PowerShell 5.1 garbles the Chinese text.

$script:AgentVersion = '1.1.0'
$script:AppDir = Join-Path $env:LOCALAPPDATA 'ArkLabelPrintAgent'
$script:ConfigPath = Join-Path $script:AppDir 'config.json'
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

# Address, identity and the DPAPI-encrypted token live in one file written atomically (temp file +
# rename), so an interrupted install can never pair a new token with an old address.
# DPAPI: only this Windows account on this PC can decrypt the token.
function Save-AgentConfig {
    param([Parameter(Mandatory)][string]$BaseUrl, [Parameter(Mandatory)][string]$AgentKey,
          [Parameter(Mandatory)][string]$PrinterName, [Parameter(Mandatory)][string]$ProtectedToken)
    if (-not (Test-Path $script:AppDir)) { New-Item -ItemType Directory -Path $script:AppDir -Force | Out-Null }
    $config = [pscustomobject]@{
        base_url = $BaseUrl; agent_key = $AgentKey; printer_name = $PrinterName; token_protected = $ProtectedToken
    }
    $temp = "$script:ConfigPath.tmp"
    $config | ConvertTo-Json -Depth 4 | Set-Content -Path $temp -Encoding UTF8
    Move-Item -Path $temp -Destination $script:ConfigPath -Force
}

function Protect-AgentToken {
    param([Parameter(Mandatory)][System.Security.SecureString]$Token)
    return ($Token | ConvertFrom-SecureString)
}

function Get-AgentToken {
    param($Config)
    if ($null -eq $Config -or -not $Config.token_protected) { return $null }
    try { $secure = ([string]$Config.token_protected).Trim() | ConvertTo-SecureString }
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
    # Every line ends in CRLF, including batches stored before payloads switched to CRLF.
    $text = ($Payload -replace "`r`n", "`n" -replace "`r", "`n").TrimEnd("`n") -replace "`n", "`r`n"
    $text += "`r`n"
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
    try {
        $printer = Get-CimInstance -ClassName Win32_Printer -Filter "Name='$escaped'" -ErrorAction Stop
    } catch {
        Write-AgentLog "查询打印机状态失败：$($_.Exception.Message)"
        return @{ ready = $false; status = 'QueryFailed' }
    }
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

# Cancels a job that cannot finish. Once bytes reached the queue, Windows cannot prove how many labels
# came out, so the result is always "unknown": the person checks the printer before any reprint.
function Stop-StuckJob {
    param([string]$PrinterName, [int]$JobId, [string]$Reason)
    $removed = $false
    try {
        Remove-PrintJob -PrinterName $PrinterName -ID $JobId -ErrorAction Stop
        $deadline = (Get-Date).AddSeconds(8)
        while (-not $removed -and (Get-Date) -lt $deadline) {
            if ($null -eq (Get-QueueJob $PrinterName $JobId)) { $removed = $true } else { Start-Sleep -Milliseconds 400 }
        }
    } catch {
        Write-AgentLog "删除打印队列任务 $JobId 失败：$($_.Exception.Message)"
    }
    if ($removed) { return (New-Delivery 'unknown' "$Reason；已停止这批打印，请看一眼打印机有没有出纸") }
    return (New-Delivery 'unknown' "$Reason；没能从打印队列删除，打印机恢复后可能还会打出，请在 Windows 打印队列里删除后再处理")
}

# Waits until the job leaves the Windows queue normally (handed to the printer) or gets stuck.
# Windows only proves hand-off to the printer, not that paper came out.
function Wait-SpoolDelivery {
    param([Parameter(Mandatory)][string]$PrinterName, [Parameter(Mandatory)][int]$JobId, [int]$TimeoutSec = 30)
    $deadline = (Get-Date).AddSeconds($TimeoutSec)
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
        # Several flags can be set at once; problem flags win over completion flags.
        $status = [string]$queueJob.JobStatus
        if ($status -match 'Deleting|Deleted') { $deleting = $true; Start-Sleep -Milliseconds 400; continue }
        if ($status -match 'PaperOut') { return (Stop-StuckJob $PrinterName $JobId '打印机缺纸') }
        if ($status -match 'Offline') { return (Stop-StuckJob $PrinterName $JobId '打印机未连接，请检查电源和 USB 线') }
        if ($status -match 'Error|Blocked|UserIntervention|Restart') { return (Stop-StuckJob $PrinterName $JobId "打印机报错（$status）") }
        if ($status -match 'Printed|Complete') { return (New-Delivery 'delivered') }
        Start-Sleep -Milliseconds 400
    }
    return (Stop-StuckJob $PrinterName $JobId '打印机一直没有出纸，请检查电源、USB 线和标签纸')
}

# Sends a payload and follows it until Windows proves the outcome. Used by the agent and the installer.
# not_delivered only when nothing reached the print queue; anything later is delivered or unknown.
function Invoke-RawPrint {
    param([string]$PrinterName, [string]$Payload, [string]$DocName, [int]$TimeoutSec)
    try {
        $spoolId = Send-RawLabels -PrinterName $PrinterName -Payload $Payload -DocName $DocName
    } catch {
        $printError = Get-ArkPrintException $_
        if ($null -eq $printError) {
            return (New-Delivery 'unknown' "发送到打印机时出现意外错误：$($_.Exception.Message)，请看一眼打印机")
        }
        if ($printError.JobId -le 0) {
            return (New-Delivery 'not_delivered' "发送到打印机失败：$($printError.Message)")
        }
        return (Stop-StuckJob $PrinterName $printError.JobId "发送到打印机中途出错：$($printError.Message)")
    }
    return (Wait-SpoolDelivery -PrinterName $PrinterName -JobId $spoolId -TimeoutSec $TimeoutSec)
}

# Heartbeats run on their own runspace so a print call blocked inside Windows (WritePrinter,
# EndDocPrinter, cancel) still tells Ark the batch is alive and must not be reprinted yet.
function Start-JobHeartbeat {
    param([string]$Uri, [string]$Token, [string]$ClaimToken)
    $state = [hashtable]::Synchronized(@{ Stop = $false; LastError = $null; Sent = 0 })
    $ps = [PowerShell]::Create()
    [void]$ps.AddScript({
        param($Uri, $Token, $ClaimToken, $State)
        $body = [System.Text.Encoding]::UTF8.GetBytes((@{ claim_token = $ClaimToken } | ConvertTo-Json -Compress))
        while (-not $State.Stop) {
            try {
                Invoke-WebRequest -Method POST -Uri $Uri -Headers @{ 'X-Print-Agent-Token' = $Token } -Body $body `
                    -ContentType 'application/json; charset=utf-8' -TimeoutSec 10 -UseBasicParsing -MaximumRedirection 0 | Out-Null
                $State.Sent++
                $State.LastError = $null
            } catch {
                $State.LastError = $_.Exception.Message
            }
            for ($i = 0; $i -lt 25 -and -not $State.Stop; $i++) { Start-Sleep -Milliseconds 200 }
        }
    }).AddArgument($Uri).AddArgument($Token).AddArgument($ClaimToken).AddArgument($state)
    $handle = $ps.BeginInvoke()
    return @{ PowerShell = $ps; Handle = $handle; State = $state }
}

function Stop-JobHeartbeat {
    param($Heartbeat)
    if ($null -eq $Heartbeat) { return }
    $Heartbeat.State.Stop = $true
    try { [void]$Heartbeat.PowerShell.EndInvoke($Heartbeat.Handle) } catch { Write-AgentLog "心跳线程结束异常：$($_.Exception.Message)" }
    $Heartbeat.PowerShell.Dispose()
    if ($Heartbeat.State.LastError) { Write-AgentLog "心跳最近一次失败：$($Heartbeat.State.LastError)" }
}

# Ark batches left in the Windows queue (a previous attempt that lost contact, or an agent that died
# mid-print) must never print later by surprise. The agent prints one batch at a time, so whenever it
# is idle every "Ark labels #*" document in the queue is stale. Returns $false if any removal failed.
function Clear-LeftoverJobs {
    param([string]$PrinterName, [string]$Only = 'Ark labels #*')
    try {
        $leftovers = @(Get-PrintJob -PrinterName $PrinterName -ErrorAction Stop | Where-Object { [string]$_.DocumentName -like $Only })
    } catch {
        Write-AgentLog "检查打印队列残留失败：$($_.Exception.Message)"
        return $false
    }
    $clean = $true
    foreach ($leftover in $leftovers) {
        try {
            Remove-PrintJob -PrinterName $PrinterName -ID $leftover.Id -ErrorAction Stop
            Write-AgentLog "已清理残留在打印队列里的「$($leftover.DocumentName)」"
        } catch {
            $clean = $false
            Write-AgentLog "清理残留打印任务「$($leftover.DocumentName)」失败：$($_.Exception.Message)"
        }
    }
    return $clean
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

