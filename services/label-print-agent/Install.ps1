# Interactive setup for the Ark label print agent. Run through install.bat; no administrator rights needed.
# Nothing is saved until the test label printed, so quitting halfway leaves an existing setup untouched.
# Re-running it updates the settings and restarts the agent. This file must stay UTF-8 with BOM.

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'Common.ps1')
Initialize-AgentNetwork
if (-not (Test-Path $script:AppDir)) { New-Item -ItemType Directory -Path $script:AppDir -Force | Out-Null }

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

$existing = $null
try { $existing = Get-AgentConfig } catch { $existing = $null }
Write-Host '方舟标签打印小程序 安装' -ForegroundColor Cyan
Write-Host '装好后，在方舟扫码页点「打印」，这台电脑连接的标签打印机会直接出纸，不再弹出打印预览。'

# 1. Ark address + token. The token itself decides which warehouse this printer serves.
Write-Step '第 1 步：连接方舟'
Write-Host '方舟网址：在这台电脑上用浏览器打开方舟时，地址栏里第一个 / 之前的部分，例如 https://xxx.com'
$arkProfile = $null
while ($null -eq $arkProfile) {
    $default = ''
    if ($existing) { $default = $existing.base_url }
    $prompt = '方舟网址'
    if ($default) { $prompt = "方舟网址（直接回车沿用 $default）" }
    $baseUrl = (Read-Host $prompt).Trim()
    if (-not $baseUrl) { $baseUrl = $default }
    if (-not ($baseUrl -match '^https?://[^/\s]+')) { Write-Bad '网址要以 https:// 开头'; continue }
    $baseUrl = $Matches[0]
    if (-not (Test-ArkBaseUrl $baseUrl)) { Write-Bad '为了保护凭证，方舟网址必须以 https:// 开头'; continue }

    # A saved token is only reused for the same Ark address it was set up with.
    $hasSaved = $existing -and $existing.token_protected -and ($existing.base_url -eq $baseUrl)
    $tokenPrompt = '打印小程序凭证（向方舟管理员索取，输入时不显示）'
    if ($hasSaved) { $tokenPrompt = '打印小程序凭证（直接回车沿用已保存的凭证）' }
    $secure = Read-Host $tokenPrompt -AsSecureString
    $plain = ConvertTo-PlainText $secure
    $protectedToken = $null
    if ($plain) { $protectedToken = Protect-AgentToken $secure }
    elseif ($hasSaved) {
        try { $plain = Get-AgentToken $existing } catch { Write-Bad $_.Exception.Message; continue }
        $protectedToken = [string]$existing.token_protected
    }
    if (-not $plain) { Write-Bad '凭证不能为空'; continue }

    try {
        $arkProfile = Invoke-ArkApi -BaseUrl $baseUrl -Token $plain -Method GET -Path '/api/qr-inventory/print-agent/me'
        Write-Ok "已连上方舟。这个凭证属于「$($arkProfile.agent_key)」，给「$($arkProfile.warehouse.name)」打印"
    } catch {
        $code = Get-ApiStatusCode $_
        if ($code -eq 401) { Write-Bad '凭证不对，请核对后重新输入' }
        elseif ($code -eq 404) { Write-Bad '这个网址上找不到方舟的打印接口，请核对网址' }
        elseif ($code -eq 409) { Write-Bad '凭证登记的仓库已停用，请联系方舟管理员' }
        else { Write-Bad "连不上方舟：$($_.Exception.Message)" }
        $arkProfile = $null
    }
}

# 2. Printer: pick the Deli printer automatically when there is exactly one.
Write-Step '第 2 步：选择标签打印机'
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

# 3. Test label, sent exactly the way business labels are sent.
Write-Step '第 3 步：打印一张测试标签'
$readiness = Get-PrinterReadiness -PrinterName $printerName
if (-not $readiness.ready) { Write-Bad "打印机现在不可用（$($readiness.status)），请检查电源、USB 线和标签纸" }
$printedOk = $false
while (-not $printedOk) {
    $outcome = Invoke-RawPrint -PrinterName $printerName -Payload (Get-TestLabelPayload) -DocName 'Ark label test' -TimeoutSec 30
    if ($outcome.delivery -ne 'delivered') { Write-Bad $outcome.error }
    $answer = (Read-Host '打印机出了一张带二维码和「方舟打印测试」字样的标签吗？出了输入 Y，没出输入 N 重试，输入 Q 退出').Trim().ToUpper()
    if ($answer -eq 'Y') { $printedOk = $true }
    elseif ($answer -eq 'Q') {
        Write-Host ''
        Write-Host '没有出纸或打出来是乱码时：打印机关机，按住走纸键再开机，会打出一张自检页。把自检页拍照发给方舟管理员。' -ForegroundColor Yellow
        Write-Host '本次没有保存任何设置。' -ForegroundColor Yellow
        exit 1
    }
}
Write-Ok '测试标签打印正常'

# 4. Save, install to a fixed folder, start at logon.
Write-Step '第 4 步：保存并设置开机自动运行'
# Scripts are replaced first (with backups); the single config file is written atomically last,
# so any failure leaves either the complete old setup or the complete new one.
$scripts = @('Common.ps1', 'PrintAgent.ps1' | ForEach-Object { Join-Path $script:AppDir $_ })
$backups = @{}
foreach ($path in $scripts) {
    if (Test-Path $path) { $backups[$path] = "$path.bak"; Copy-Item -Path $path -Destination "$path.bak" -Force }
}
$shortcutPath = Join-Path ([Environment]::GetFolderPath('Startup')) '方舟标签打印.lnk'
$agentScript = Join-Path $script:AppDir 'PrintAgent.ps1'
$arguments = "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$agentScript`""
Stop-RunningAgent
try {
    foreach ($file in 'Common.ps1', 'PrintAgent.ps1') {
        Copy-Item -Path (Join-Path $PSScriptRoot $file) -Destination (Join-Path $script:AppDir $file) -Force
    }
    Save-AgentConfig -BaseUrl $baseUrl -AgentKey $arkProfile.agent_key -PrinterName $printerName -ProtectedToken $protectedToken
} catch {
    Write-Bad "保存失败：$($_.Exception.Message)，已恢复原来的设置"
    foreach ($path in $scripts) {
        if ($backups.ContainsKey($path)) { Copy-Item -Path $backups[$path] -Destination $path -Force -ErrorAction SilentlyContinue }
        elseif (-not $existing) { Remove-Item -Path $path -Force -ErrorAction SilentlyContinue }
    }
    if ($existing) { Start-Process -FilePath (Join-Path $PSHOME 'powershell.exe') -ArgumentList $arguments -WindowStyle Hidden }
    exit 1
} finally {
    foreach ($path in $backups.Keys) { Remove-Item -Path $backups[$path] -Force -ErrorAction SilentlyContinue }
}
try {
    $shell = New-Object -ComObject WScript.Shell
    $shortcut = $shell.CreateShortcut($shortcutPath)
    $shortcut.TargetPath = Join-Path $PSHOME 'powershell.exe'
    $shortcut.Arguments = $arguments
    $shortcut.WorkingDirectory = $script:AppDir
    $shortcut.WindowStyle = 7
    $shortcut.Save()
} catch {
    Write-Bad "没能设置开机自动运行：$($_.Exception.Message)。小程序这次已经运行，但电脑重启后不会自动运行，请稍后再运行一次 install.bat"
}
Start-Process -FilePath (Join-Path $PSHOME 'powershell.exe') -ArgumentList $arguments -WindowStyle Hidden
Write-Ok '已开始在后台运行，以后开机会自动运行'

Write-Host ''
Write-Host '安装完成。打开方舟扫码页，顶部会显示「打印机就绪」。现在可以删除这个安装文件夹。' -ForegroundColor Green
Write-Host "运行记录在 $script:LogPath"
