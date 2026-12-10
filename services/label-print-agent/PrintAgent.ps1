# Ark label print agent: claims queued QR label jobs from Ark and prints them RAW on a local printer.
# Started hidden at Windows logon by the shortcut Install.ps1 creates. Logs: %LOCALAPPDATA%\ArkLabelPrintAgent\agent.log
# This file must stay UTF-8 with BOM.

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'Common.ps1')

$PollIntervalMs = 1000
$MaxBackoffSec = 30
$StuckCooldownSec = 15

# One agent per Windows session; a second copy (double start) exits quietly.
$mutex = New-Object System.Threading.Mutex($false, 'Local\ArkLabelPrintAgent')
if (-not $mutex.WaitOne(0)) { exit 0 }

function Send-JobResult {
    param($Config, [string]$Token, $Job, $Outcome)
    $body = @{ claim_token = [string]$Job.claim_token; delivery = $Outcome.delivery; error = $Outcome.error }
    for ($try = 1; $try -le 5; $try++) {
        try {
            Invoke-ArkApi -BaseUrl $Config.base_url -Token $Token -Method POST -Path "/api/qr-inventory/print-agent/jobs/$($Job.id)/result" -Body $body | Out-Null
            return
        } catch {
            $code = Get-ApiStatusCode $_
            if ($code -eq 404 -or $code -eq 409) {
                Write-AgentLog "任务 $($Job.id) 的结果不再需要回报（HTTP $code）"
                return
            }
            Write-AgentLog "回报任务 $($Job.id) 失败（第 $try 次）：$($_.Exception.Message)"
            Start-Sleep -Seconds (2 * $try)
        }
    }
    # Ark shows this job as "结果未知" once heartbeats stop; the person decides whether to reprint.
    Write-AgentLog "任务 $($Job.id) 的结果没能回报给方舟，页面会提示结果未知"
}

function Invoke-LabelJob {
    param($Config, [string]$Token, $Job)
    $count = [int]$Job.label_count
    Write-AgentLog "开始打印任务 $($Job.id)，共 $count 张"
    # Heartbeats keep Ark from calling a long batch "结果未知" and keep the PC shown as online.
    # The block runs inside Wait-SpoolDelivery and resolves variables through the caller chain, so it only
    # uses names that no helper defines (PowerShell names are case-insensitive: $job would shadow $Job).
    $heartbeatBase = $Config.base_url
    $heartbeatToken = $Token
    $heartbeatPath = "/api/qr-inventory/print-agent/jobs/$($Job.id)/heartbeat"
    $heartbeatBody = @{ claim_token = [string]$Job.claim_token }
    $heartbeat = {
        try {
            Invoke-ArkApi -BaseUrl $heartbeatBase -Token $heartbeatToken -Method POST -Path $heartbeatPath -Body $heartbeatBody | Out-Null
        } catch {
            Write-AgentLog "心跳失败（$heartbeatPath）：$($_.Exception.Message)"
        }
    }
    $timeout = [Math]::Min(120, 20 + 2 * $count)
    $outcome = Invoke-RawPrint -PrinterName $Config.printer_name -Payload ([string]$Job.payload_text) -DocName "Ark labels #$($Job.id)" -TimeoutSec $timeout -OnTick $heartbeat
    switch ($outcome.delivery) {
        'delivered' { Write-AgentLog "任务 $($Job.id) 已交给打印机" }
        'not_delivered' { Write-AgentLog "任务 $($Job.id) 没有打印：$($outcome.error)" }
        default { Write-AgentLog "任务 $($Job.id) 结果不确定：$($outcome.error)" }
    }
    Send-JobResult -Config $Config -Token $Token -Job $Job -Outcome $outcome
    return ($outcome.delivery -eq 'delivered')
}

Initialize-AgentNetwork
try {
    $config = Get-AgentConfig
    $token = Get-AgentToken
} catch {
    Write-AgentLog "无法启动：$($_.Exception.Message)"
    exit 1
}
if ($null -eq $config -or -not $token) {
    Write-AgentLog '尚未安装配置，请先运行 install.bat'
    exit 1
}
if (-not (Test-ArkBaseUrl $config.base_url.TrimEnd('/'))) {
    Write-AgentLog '方舟网址必须以 https:// 开头，请重新运行 install.bat'
    exit 1
}
Write-AgentLog "打印小程序 $script:AgentVersion 启动：$($config.agent_key)，打印机 $($config.printer_name)"

$backoff = 1
$cooldownUntil = [datetime]::MinValue
$lastProblem = ''
while ($true) {
    try {
        $readiness = Get-PrinterReadiness -PrinterName $config.printer_name
        if ($readiness.ready -and (Get-Date) -lt $cooldownUntil) { $readiness = @{ ready = $false; status = 'Stuck' } }
        $claim = Invoke-ArkApi -BaseUrl $config.base_url -Token $token -Method POST -Path '/api/qr-inventory/print-agent/claim' -Body @{
            printer_name   = $config.printer_name
            printer_ready  = [bool]$readiness.ready
            printer_status = $readiness.status
            agent_version  = $script:AgentVersion
        }
        $backoff = 1
        if ($readiness.status -ne $lastProblem) {
            Write-AgentLog "打印机状态：$($readiness.status)"
            $lastProblem = $readiness.status
        }
        if ($null -ne $claim -and $null -ne $claim.job) {
            $printed = Invoke-LabelJob -Config $config -Token $token -Job $claim.job
            # After a stuck job, stop claiming briefly so the rest of the queue is not failed one by one.
            if (-not $printed) { $cooldownUntil = (Get-Date).AddSeconds($StuckCooldownSec) }
            continue
        }
        Start-Sleep -Milliseconds $PollIntervalMs
    } catch {
        $code = Get-ApiStatusCode $_
        if ($code -eq 401) {
            Write-AgentLog '方舟拒绝了打印小程序凭证，请重新运行 install.bat 输入新凭证'
            Start-Sleep -Seconds $MaxBackoffSec
            continue
        }
        Write-AgentLog "连接方舟失败（$backoff 秒后重试）：$($_.Exception.Message)"
        Start-Sleep -Seconds $backoff
        $backoff = [Math]::Min($MaxBackoffSec, $backoff * 2)
    }
}
