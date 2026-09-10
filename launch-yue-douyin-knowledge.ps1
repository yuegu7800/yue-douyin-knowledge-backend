param([switch]$SkipObsidian, [switch]$ListVaults, [string]$VaultPath)

$ErrorActionPreference = "Stop"
$backendRoot = $PSScriptRoot
$pythonPath = Join-Path $backendRoot ".venv\Scripts\python.exe"
$appPath = Join-Path $backendRoot "web\app.py"
$pluginId = "yue-douyin-knowledge"
$pluginSource = Join-Path (Split-Path $backendRoot -Parent) $pluginId
$logDir = Join-Path $backendRoot "logs"
$stdoutLog = Join-Path $logDir "desktop-launcher.stdout.log"
$stderrLog = Join-Path $logDir "desktop-launcher.stderr.log"
$healthUrl = "http://127.0.0.1:5050/api/health"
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
    $form.Text = "月 · 选择 Obsidian 知识库"
    $form.StartPosition = "CenterScreen"
    $form.Size = New-Object System.Drawing.Size(650, 215)
    $form.FormBorderStyle = "FixedDialog"
    $form.MaximizeBox = $false
    $form.MinimizeBox = $false
    $form.TopMost = $true

    $label = New-Object System.Windows.Forms.Label
    $label.Text = "请选择本次要打开并使用插件的知识库："
    $label.AutoSize = $true
    $label.Location = New-Object System.Drawing.Point(22, 24)
    $form.Controls.Add($label)

    $selector = New-Object System.Windows.Forms.ComboBox
    $selector.DropDownStyle = "DropDownList"
    $selector.Location = New-Object System.Drawing.Point(24, 58)
    $selector.Size = New-Object System.Drawing.Size(590, 28)
    foreach ($vault in $Vaults) {
        [void]$selector.Items.Add([pscustomobject]@{
            Display = "$($vault.Name)  -  $($vault.Path)"
            Path = $vault.Path
        })
    }
    $selector.DisplayMember = "Display"
    if ($selector.Items.Count -gt 0) { $selector.SelectedIndex = 0 }
    $form.Controls.Add($selector)

    $openButton = New-Object System.Windows.Forms.Button
    $openButton.Text = "打开"
    $openButton.Location = New-Object System.Drawing.Point(426, 112)
    $openButton.Size = New-Object System.Drawing.Size(88, 32)
    $openButton.DialogResult = [System.Windows.Forms.DialogResult]::OK
    $form.AcceptButton = $openButton
    $form.Controls.Add($openButton)

    $cancelButton = New-Object System.Windows.Forms.Button
    $cancelButton.Text = "取消"
    $cancelButton.Location = New-Object System.Drawing.Point(526, 112)
    $cancelButton.Size = New-Object System.Drawing.Size(88, 32)
    $cancelButton.DialogResult = [System.Windows.Forms.DialogResult]::Cancel
    $form.CancelButton = $cancelButton
    $form.Controls.Add($cancelButton)

    if ($form.ShowDialog() -eq [System.Windows.Forms.DialogResult]::OK -and $selector.SelectedItem) {
        return [string]$selector.SelectedItem.Path
    }
    return $null
}

function Install-YuePlugin([string]$SelectedVault) {
    $obsidianDir = Join-Path $SelectedVault ".obsidian"
    $pluginTarget = Join-Path (Join-Path $obsidianDir "plugins") $pluginId
    foreach ($name in @("main.js", "manifest.json", "styles.css")) {
        if (-not (Test-Path -LiteralPath (Join-Path $pluginSource $name))) {
            throw "插件文件缺失：$name"
        }
    }
    New-Item -ItemType Directory -Path $pluginTarget -Force | Out-Null
    foreach ($name in @("main.js", "manifest.json", "styles.css")) {
        Copy-Item -LiteralPath (Join-Path $pluginSource $name) -Destination $pluginTarget -Force
    }

    $enabledPath = Join-Path $obsidianDir "community-plugins.json"
    $enabled = @()
    if (Test-Path -LiteralPath $enabledPath) {
        try { $enabled = @(Get-Content -Raw -Encoding UTF8 -LiteralPath $enabledPath | ConvertFrom-Json) } catch {}
    }
    if ($enabled -notcontains $pluginId) {
        $enabled += $pluginId
        $enabled | ConvertTo-Json | Set-Content -LiteralPath $enabledPath -Encoding UTF8
    }
}

function Get-BackendHealth {
    try { return Invoke-RestMethod -Uri $healthUrl -Method Get -TimeoutSec 2 } catch { return $null }
}

$vaults = @(Get-ObsidianVaults)
if ($ListVaults) {
    $vaults | Select-Object Name, Path, LastUsed | ConvertTo-Json
    exit 0
}
if (-not $SkipObsidian -and -not $VaultPath) {
    if ($vaults.Count -eq 0) { throw "未找到 Obsidian 知识库。请先在 Obsidian 中创建或打开一个知识库。" }
    $VaultPath = Select-ObsidianVault $vaults
    if (-not $VaultPath) { exit 0 }
}
if (-not (Test-Path -LiteralPath $pythonPath)) { throw "未找到后端 Python 环境：$pythonPath" }
if (-not (Test-Path -LiteralPath $appPath)) { throw "未找到后端程序：$appPath" }

$health = Get-BackendHealth
if ($health -and $health.service_id -ne "yue-douyin-knowledge-backend") {
    throw "端口 5050 已被其他旧服务占用。请先关闭旧服务后再打开本快捷方式。"
}
if (-not $health) {
    New-Item -ItemType Directory -Path $logDir -Force | Out-Null
    Start-Process -FilePath $pythonPath -ArgumentList @($appPath) -WorkingDirectory $backendRoot -WindowStyle Hidden -RedirectStandardOutput $stdoutLog -RedirectStandardError $stderrLog
    for ($attempt = 0; $attempt -lt 40; $attempt++) {
        Start-Sleep -Milliseconds 500
        $health = Get-BackendHealth
        if ($health -and $health.service_id -eq "yue-douyin-knowledge-backend") { break }
    }
    if (-not $health) { throw "后端未在 20 秒内启动，请查看日志：$stderrLog" }
}

if (-not $SkipObsidian) {
    Install-YuePlugin $VaultPath
    $encoded = [System.Uri]::EscapeDataString([System.IO.Path]::GetFullPath($VaultPath))
    Start-Process "obsidian://open?path=$encoded"
}
