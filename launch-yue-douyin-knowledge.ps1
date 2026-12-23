param(
    [switch]$SkipObsidian,
    [switch]$SkipOpen,
    [switch]$ListVaults,
    [switch]$InstallOnly,
    [switch]$NoDialog,
    [string]$VaultPath,
    [ValidateSet("capture", "library")][string]$View = "capture"
)

$ErrorActionPreference = "Stop"

trap {
    $message = $_.Exception.Message
    if ($NoDialog) { [Console]::Error.WriteLine($message); exit 1 }
    try {
        Add-Type -AssemblyName System.Windows.Forms
        [System.Windows.Forms.MessageBox]::Show(
            $message,
            "探知 · Source Scout 启动失败",
            [System.Windows.Forms.MessageBoxButtons]::OK,
            [System.Windows.Forms.MessageBoxIcon]::Error
        ) | Out-Null
    } catch {}
    [Console]::Error.WriteLine($message)
    exit 1
}

$backendRoot = $PSScriptRoot
$pythonPath = Join-Path $backendRoot ".venv\Scripts\python.exe"
$appPath = Join-Path $backendRoot "web\app.py"
$installer = Join-Path $backendRoot "script\vault_install.py"
$logDir = Join-Path $backendRoot "logs"
$stdoutLog = Join-Path $logDir "desktop-launcher.stdout.log"
$stderrLog = Join-Path $logDir "desktop-launcher.stderr.log"
$backendPort = 5051
$serviceBaseUrl = "http://127.0.0.1:$backendPort"
$healthUrl = "$serviceBaseUrl/api/health"
$obsidianConfig = Join-Path $env:APPDATA "obsidian\obsidian.json"

function Get-ObsidianVaults {
    $found = @{}
    if (Test-Path -LiteralPath $obsidianConfig) {
        try {
            $config = Get-Content -Raw -Encoding UTF8 -LiteralPath $obsidianConfig | ConvertFrom-Json
            foreach ($property in $config.vaults.PSObject.Properties) {
                $path = [string]$property.Value.path
                if ($path -and (Test-Path -LiteralPath $path)) {
                    $fullPath = [System.IO.Path]::GetFullPath($path)
                    $found[$fullPath] = [pscustomobject]@{
                        Name = Split-Path -Leaf $fullPath
                        Path = $fullPath
                        VaultId = $property.Name
                        LastUsed = [long]($property.Value.ts)
                    }
                }
            }
        } catch {}
    }
    $defaultRoot = "D:\ObsidianVault"
    if (Test-Path -LiteralPath $defaultRoot) {
        foreach ($directory in Get-ChildItem -LiteralPath $defaultRoot -Directory) {
            if (Test-Path -LiteralPath (Join-Path $directory.FullName ".obsidian")) {
                $fullPath = [System.IO.Path]::GetFullPath($directory.FullName)
                if (-not $found.ContainsKey($fullPath)) {
                    $found[$fullPath] = [pscustomobject]@{
                        Name = $directory.Name
                        Path = $fullPath
                        VaultId = $null
                        LastUsed = 0
                    }
                }
            }
        }
    }
    return @($found.Values | Sort-Object LastUsed -Descending)
}

function Select-ObsidianVault([array]$Vaults) {
    Add-Type -AssemblyName System.Windows.Forms
    Add-Type -AssemblyName System.Drawing
    $form = New-Object System.Windows.Forms.Form
    $form.Text = "探知 · Source Scout"
    $form.StartPosition = "CenterScreen"
    $form.ClientSize = New-Object System.Drawing.Size(630, 231)
    $form.AutoScaleDimensions = New-Object System.Drawing.SizeF(96,96)
    $form.AutoScaleMode = [System.Windows.Forms.AutoScaleMode]::Dpi
    $form.FormBorderStyle = "FixedDialog"
    $form.MaximizeBox = $false
    $form.MinimizeBox = $false
    $form.TopMost = $true
    $form.BackColor = [System.Drawing.Color]::White
    $form.Font = New-Object System.Drawing.Font("Microsoft YaHei UI", 10)
    $ink = [System.Drawing.Color]::FromArgb(22,108,96)

    $label = New-Object System.Windows.Forms.Label
    $label.Text = "在哪个库里打开探知？"
    $label.Font = New-Object System.Drawing.Font("Microsoft YaHei UI", 14, [System.Drawing.FontStyle]::Bold)
    $label.ForeColor = $ink
    $label.AutoSize = $true
    $label.Location = New-Object System.Drawing.Point(21, 20)
    $form.Controls.Add($label)

    $selector = New-Object System.Windows.Forms.ComboBox
    $selector.DropDownStyle = "DropDownList"
    $selector.Location = New-Object System.Drawing.Point(25, 65)
    $selector.Size = New-Object System.Drawing.Size(580, 30)
    $selector.AccessibleName = "选择 Obsidian 库"
    foreach ($vault in $Vaults) {
        [void]$selector.Items.Add([pscustomobject]@{
            Display = "$($vault.Name)    ·    $($vault.Path)"
            Path = $vault.Path
        })
    }
    $selector.DisplayMember = "Display"
    if ($selector.Items.Count -gt 0) { $selector.SelectedIndex = 0 }
    $form.Controls.Add($selector)

    $detail = New-Object System.Windows.Forms.Label
    $detail.Location = New-Object System.Drawing.Point(22, 105)
    $detail.Size = New-Object System.Drawing.Size(589, 48)
    $detail.ForeColor = [System.Drawing.Color]::FromArgb(71,85,83)
    $detail.Text = "只在所选库中安装或启用「探知」。开始收集会启动本地提取服务，回看笔记可离线使用。"
    $form.Controls.Add($detail)

    $cancel = New-Object System.Windows.Forms.Button
    $cancel.Text = "取消"
    $cancel.Location = New-Object System.Drawing.Point(25, 166)
    $cancel.Size = New-Object System.Drawing.Size(86, 39)
    $cancel.DialogResult = [System.Windows.Forms.DialogResult]::Cancel
    $form.CancelButton = $cancel
    $form.Controls.Add($cancel)

    $read = New-Object System.Windows.Forms.Button
    $read.Text = "回看笔记"
    $read.Location = New-Object System.Drawing.Point(339, 166)
    $read.Size = New-Object System.Drawing.Size(126, 39)
    $read.DialogResult = [System.Windows.Forms.DialogResult]::Yes
    $form.Controls.Add($read)

    $open = New-Object System.Windows.Forms.Button
    $open.Text = "开始收集"
    $open.Location = New-Object System.Drawing.Point(479, 166)
    $open.Size = New-Object System.Drawing.Size(126, 39)
    $open.BackColor = $ink
    $open.ForeColor = [System.Drawing.Color]::White
    $open.FlatStyle = [System.Windows.Forms.FlatStyle]::Flat
    $open.DialogResult = [System.Windows.Forms.DialogResult]::OK
    $form.AcceptButton = $open
    $form.Controls.Add($open)

    try {
        $answer = $form.ShowDialog()
        if ($answer -eq [System.Windows.Forms.DialogResult]::OK -or $answer -eq [System.Windows.Forms.DialogResult]::Yes) {
            return [pscustomobject]@{
                Path = $selector.SelectedItem.Path
                View = $(if ($answer -eq [System.Windows.Forms.DialogResult]::Yes) { "library" } else { "capture" })
            }
        }
        return $null
    } finally {
        $form.Dispose()
    }
}

function Get-YueOpenUri([array]$Vaults, [string]$Path, [string]$PluginVersion, [string]$Page) {
    # Obsidian routes custom protocols by vault ID. Names need not be unique.
    $match = $Vaults | Where-Object { $_.Path -eq $Path } | Select-Object -First 1
    if ($match -and $match.VaultId) {
        $key = [System.Uri]::EscapeDataString($match.VaultId)
        if ([version]$PluginVersion -ge [version]"1.1.0") {
            return "obsidian://yue-douyin-knowledge?vault=$key&view=$Page"
        }
        return "obsidian://open?vault=$key"
    }
    # A newly discovered folder may not have been registered by Obsidian yet.
    return "obsidian://open?path=$([System.Uri]::EscapeDataString($Path))"
}

function Install-YuePlugin([string]$SelectedVault) {
    if (-not (Test-Path -LiteralPath $installer -PathType Leaf)) { throw "找不到插件安装程序：$installer" }
    $result = & $pythonPath -X utf8 $installer $SelectedVault
    if ($LASTEXITCODE -ne 0) { throw ($result -join "`n") }
    return ($result | ConvertFrom-Json)
}

function Get-BackendHealth {
    try { return Invoke-RestMethod -Uri $healthUrl -Method Get -TimeoutSec 3 } catch { return $null }
}

function Start-YueService {
    $health = Get-BackendHealth
    if ($health) {
        if ($health.service_id -ne "yue-douyin-knowledge-backend" -or -not $health.success) {
            throw "端口 $backendPort 已被其他服务占用，未改动该进程。"
        }
        return
    }
    New-Item -ItemType Directory -Path $logDir -Force | Out-Null
    $env:PORT = [string]$backendPort
    $env:PYTHONUTF8 = "1"
    $env:FLASK_DEBUG = "0"
    $process = Start-Process -FilePath $pythonPath -ArgumentList @("-X", "utf8", ('"' + $appPath + '"')) -WorkingDirectory $backendRoot -WindowStyle Hidden -PassThru -RedirectStandardOutput $stdoutLog -RedirectStandardError $stderrLog
    $deadline = [DateTime]::UtcNow.AddSeconds(40)
    while ([DateTime]::UtcNow -lt $deadline) {
        Start-Sleep -Milliseconds 400
        $health = Get-BackendHealth
        if ($health -and $health.success -and $health.service_id -eq "yue-douyin-knowledge-backend") { return }
        if ($health) { throw "端口 $backendPort 已被其他服务占用，未改动该进程。" }
        if ($process.HasExited) { throw "服务启动失败，请检查端口 $backendPort 和日志：$stderrLog" }
    }
    throw "后端未在 40 秒内启动，请查看日志：$stderrLog"
}

[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
$vaults = @(Get-ObsidianVaults)
if ($ListVaults) {
    ConvertTo-Json -InputObject @($vaults | Select-Object Name, Path, LastUsed)
    exit 0
}
if ($InstallOnly -and $SkipObsidian) { throw "不能同时指定 InstallOnly 和 SkipObsidian。" }
if (-not $SkipObsidian -and -not $VaultPath) {
    if ($NoDialog) { throw "非交互模式需要指定 VaultPath。" }
    if ($vaults.Count -eq 0) { throw "未找到 Obsidian 知识库，请先在 Obsidian 中创建或打开一个知识库。" }
    $choice = Select-ObsidianVault $vaults
    if (-not $choice) { exit 0 }
    $VaultPath = $choice.Path
    $View = $choice.View
}
if (-not (Test-Path -LiteralPath $pythonPath)) { throw "未找到后端 Python 环境：$pythonPath" }
if (-not $SkipObsidian) {
    $VaultPath = (Get-Item -LiteralPath $VaultPath).FullName
    $installed = Install-YuePlugin $VaultPath
    Write-Output ("Yue " + $installed.version + " | " + ($installed.changed -join ", "))
    if ($installed.customService) { Write-Output "已保留自定义服务地址。启动器仅管理 $serviceBaseUrl" }
}
if (-not $InstallOnly -and ($SkipObsidian -or $View -ne "library")) {
    if (-not (Test-Path -LiteralPath $appPath)) { throw "未找到后端程序：$appPath" }
    Start-YueService
    Write-Output "已连接 $serviceBaseUrl"
}
if (-not $SkipObsidian -and -not $SkipOpen -and -not $InstallOnly) {
    $uri = Get-YueOpenUri $vaults $VaultPath $installed.version $View
    Start-Process -FilePath $uri
}
