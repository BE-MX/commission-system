# Interactive setup for the Ark label print agent. Run through install.bat; no administrator rights needed.
# Re-running it updates the settings and restarts the agent. This file must stay UTF-8 with BOM.

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'Common.ps1')
Initialize-AgentNetwork

function Write-Step { param([string]$Text) Write-Host ''; Write-Host "== $Text ==" -ForegroundColor Cyan }
function Write-Ok { param([string]$Text) Write-Host "  √ $Text" -ForegroundColor Green }
function Write-Bad { param([string]$Text) Write-Host "  × $Text" -ForegroundColor Red }

function Read-Choice {
    param([string]$Prompt, [int]$Count)
    while ($true) {
        $answer = Read-Host $Prompt
        $number = 0
        if ([int]::TryParse($answer, [ref]$number) -and $number -ge 1 -and $number -le $Count) { return $number - 1 }
        Write-Bad "请输入 1 到 $Count 之间的数字"
    }
}

function Stop-RunningAgent {
    Get-CimInstance Win32_Process -Filter "Name='powershell.exe'" -ErrorAction SilentlyContinue |
        Where-Object { $_.CommandLine -like '*ArkLabelPrintAgent*PrintAgent.ps1*' } |
        ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
}

$existing = Get-AgentConfig
Write-Host '方舟标签打印小程序 安装' -ForegroundColor Cyan
Write-Host '装好后，在方舟扫码页点「打印」，这台电脑连接的标签打印机会直接出纸，不再弹出打印预览。'

# 1. Ark address + token, verified together by listing warehouses.
Write-Step '第 1 步：连接方舟'
Write-Host '方舟网址：就是在这台电脑上用浏览器打开方舟时，地址栏里 /# 或第一个 / 之前的部分，例如 https://xxx.com'
$warehouses = $null
while ($null -eq $warehouses) {
    $default = ''
    if ($existing) { $default = $existing.base_url }
    $prompt = '方舟网址'
    if ($default) { $prompt = "方舟网址（直接回车沿用 $default）" }
    $baseUrl = (Read-Host $prompt).Trim()
    if (-not $baseUrl) { $baseUrl = $default }
    if (-not ($baseUrl -match '^https?://[^/\s]+')) { Write-Bad '网址要以 http:// 或 https:// 开头'; continue }
    $baseUrl = $Matches[0]

    $tokenPrompt = '打印小程序凭证（向方舟管理员索取，输入时不显示）'
    if (Test-Path $script:TokenPath) { $tokenPrompt = '打印小程序凭证（直接回车沿用已保存的凭证）' }
    $secure = Read-Host $tokenPrompt -AsSecureString
    $plain = ConvertTo-PlainText $secure
    if (-not $plain -and (Test-Path $script:TokenPath)) { $plain = Get-AgentToken; $secure = $null }
    if (-not $plain) { Write-Bad '凭证不能为空'; continue }

    try {
        $warehouses = @(Invoke-ArkApi -BaseUrl $baseUrl -Token $plain -Method GET -Path '/api/qr-inventory/print-agent/warehouses')
        if ($secure) { Save-AgentToken $secure }
        Write-Ok '已连上方舟，凭证有效'
    } catch {
        $code = Get-ApiStatusCode $_
        if ($code -eq 401) { Write-Bad '凭证不对，请核对后重新输入' }
        elseif ($code -eq 404) { Write-Bad '这个网址上找不到方舟的打印接口，请核对网址' }
        else { Write-Bad "连不上方舟：$($_.Exception.Message)" }
        $warehouses = $null
    }
}
if ($warehouses.Count -eq 0) { Write-Bad '方舟里还没有启用的仓库，请先在方舟里建仓库'; exit 1 }

# 2. Warehouse.
Write-Step '第 2 步：这台打印机给哪个仓库用'
if ($warehouses.Count -eq 1) {
    $warehouse = $warehouses[0]
} else {
    for ($i = 0; $i -lt $warehouses.Count; $i++) { Write-Host ("  {0}. {1}" -f ($i + 1), $warehouses[$i].name) }
    $warehouse = $warehouses[(Read-Choice '输入序号' $warehouses.Count)]
}
Write-Ok "仓库：$($warehouse.name)"

# 3. Printer: pick the Deli printer automatically when there is exactly one.
Write-Step '第 3 步：选择标签打印机'
$printers = @(Get-CimInstance -ClassName Win32_Printer | Select-Object -ExpandProperty Name)
if ($printers.Count -eq 0) { Write-Bad '这台电脑还没有安装任何打印机，请先装好得力打印机的驱动'; exit 1 }
$deli = @($printers | Where-Object { $_ -match 'deli|得力|888' })
if ($deli.Count -eq 1) {
    $printerName = $deli[0]
} else {
    for ($i = 0; $i -lt $printers.Count; $i++) { Write-Host ("  {0}. {1}" -f ($i + 1), $printers[$i]) }
    $printerName = $printers[(Read-Choice '输入标签打印机的序号' $printers.Count)]
}
Write-Ok "打印机：$printerName"

# 4. Test label.
Write-Step '第 4 步：打印一张测试标签'
$readiness = Get-PrinterReadiness -PrinterName $printerName
if (-not $readiness.ready) { Write-Bad "打印机现在不可用（$($readiness.status)），请检查电源、USB 线和标签纸" }
$printedOk = $false
while (-not $printedOk) {
    try {
        $jobId = Send-RawLabels -PrinterName $printerName -Payload (Get-TestLabelPayload) -DocName 'Ark label test'
        $problem = Wait-SpoolJob -PrinterName $printerName -JobId $jobId -TimeoutSec 30
        if ($problem) { Write-Bad $problem }
    } catch {
        Write-Bad "发送到打印机失败：$($_.Exception.Message)"
    }
    $answer = (Read-Host '打印机出了一张带二维码和「方舟打印测试」字样的标签吗？出了输入 Y，没出输入 N 重试，输入 Q 退出').Trim().ToUpper()
    if ($answer -eq 'Y') { $printedOk = $true }
    elseif ($answer -eq 'Q') {
        Write-Host ''
        Write-Host '没有出纸或打出来是乱码时：打印机关机，按住走纸键再开机，会打出一张自检页。把自检页拍照发给方舟管理员。' -ForegroundColor Yellow
        exit 1
    }
}
Write-Ok '测试标签打印正常'

# 5. Save, install to a fixed folder, start at logon.
Write-Step '第 5 步：保存并设置开机自动运行'
$agentKey = ($env:COMPUTERNAME -replace '[^A-Za-z0-9_.-]', '-')
if (-not $agentKey) { $agentKey = 'WAREHOUSE-PC' }
if ($existing -and $existing.agent_key) { $agentKey = $existing.agent_key }
Save-AgentConfig ([pscustomobject]@{
    base_url     = $baseUrl
    agent_key    = $agentKey
    warehouse_id = [int]$warehouse.id
    printer_name = $printerName
})

Stop-RunningAgent
foreach ($file in 'Common.ps1', 'PrintAgent.ps1') {
    Copy-Item -Path (Join-Path $PSScriptRoot $file) -Destination (Join-Path $script:AppDir $file) -Force
}
$agentScript = Join-Path $script:AppDir 'PrintAgent.ps1'
$arguments = "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$agentScript`""
$startup = [Environment]::GetFolderPath('Startup')
$shell = New-Object -ComObject WScript.Shell
$shortcut = $shell.CreateShortcut((Join-Path $startup '方舟标签打印.lnk'))
$shortcut.TargetPath = Join-Path $PSHOME 'powershell.exe'
$shortcut.Arguments = $arguments
$shortcut.WorkingDirectory = $script:AppDir
$shortcut.WindowStyle = 7
$shortcut.Save()
Start-Process -FilePath (Join-Path $PSHOME 'powershell.exe') -ArgumentList $arguments -WindowStyle Hidden
Write-Ok '已开始在后台运行，以后开机会自动运行'

Write-Host ''
Write-Host '安装完成。打开方舟扫码页，顶部会显示「打印机就绪」。现在可以删除这个安装文件夹。' -ForegroundColor Green
Write-Host "运行记录在 $script:LogPath"
