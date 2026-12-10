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
    param($Config, [string]$Token, $Job, [bool]$Ok, [string]$ErrorText)
    $body = @{ agent_key = $Config.agent_key; attempt = [int]$Job.attempt; ok = $Ok; error = $ErrorText }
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
    # Ark will show this job as "结果未知" after its lease; the person decides whether to reprint.
    Write-AgentLog "任务 $($Job.id) 的结果没能回报给方舟，页面会提示结果未知"
}

function Invoke-LabelJob {
    param($Config, [string]$Token, $Job)
    $count = [int]$Job.label_count
    Write-AgentLog "开始打印任务 $($Job.id)，共 $count 张（第 $($Job.attempt) 次）"
    $errorText = $null
    try {
        $spoolId = Send-RawLabels -PrinterName $Config.printer_name -Payload ([string]$Job.payload_text) -DocName "Ark labels #$($Job.id)"
        $timeout = [Math]::Min(120, 20 + 2 * $count)
        $errorText = Wait-SpoolJob -PrinterName $Config.printer_name -JobId $spoolId -TimeoutSec $timeout
    } catch {
        $errorText = "发送到打印机失败：$($_.Exception.Message)"
    }
    if ($errorText) {
        Write-AgentLog "任务 $($Job.id) 失败：$errorText"
    } else {
        Write-AgentLog "任务 $($Job.id) 已出纸"
    }
    Send-JobResult -Config $Config -Token $Token -Job $Job -Ok (-not $errorText) -ErrorText $errorText
    return (-not $errorText)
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
Write-AgentLog "打印小程序 $script:AgentVersion 启动：仓库 $($config.warehouse_id)，打印机 $($config.printer_name)"

$backoff = 1
$cooldownUntil = [datetime]::MinValue
$lastProblem = ''
while ($true) {
    try {
        $readiness = Get-PrinterReadiness -PrinterName $config.printer_name
        if ($readiness.ready -and (Get-Date) -lt $cooldownUntil) { $readiness = @{ ready = $false; status = 'Stuck' } }
        $claim = Invoke-ArkApi -BaseUrl $config.base_url -Token $token -Method POST -Path '/api/qr-inventory/print-agent/claim' -Body @{
            agent_key      = $config.agent_key
            warehouse_id   = [int]$config.warehouse_id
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
