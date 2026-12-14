$ErrorActionPreference = "Stop"

$projectRoot = Split-Path -Parent $PSScriptRoot
$dataDirectory = Join-Path $projectRoot ".runtime\influxdb"
$packageRoot = Join-Path $env:LOCALAPPDATA "Microsoft\WinGet\Packages"
$package = Get-ChildItem -LiteralPath $packageRoot -Directory -Filter "InfluxData.InfluxDB.OSS*" |
    Select-Object -First 1
$influxd = if ($package) {
    Join-Path $package.FullName "influxd.exe"
} else {
    $null
}

if (-not $influxd -or -not (Test-Path -LiteralPath $influxd -PathType Leaf)) {
    throw "未找到 InfluxDB OSS。请先安装 InfluxDB 2。"
}

$listener = Get-NetTCPConnection -State Listen -LocalPort 8086 -ErrorAction SilentlyContinue |
    Select-Object -First 1
if ($listener) {
    $process = Get-CimInstance Win32_Process -Filter "ProcessId=$($listener.OwningProcess)"
    if ($process.Name -ne "influxd.exe") {
        throw "8086 端口已被其他程序占用，未启动 InfluxDB。"
    }

    Write-Output "InfluxDB 已在 http://127.0.0.1:8086 运行。"
    exit 0
}

New-Item -ItemType Directory -Path $dataDirectory -Force | Out-Null
$stdout = Join-Path $dataDirectory "stdout.log"
$stderr = Join-Path $dataDirectory "stderr.log"
$arguments = '--bolt-path "{0}" --engine-path "{1}" --http-bind-address 127.0.0.1:8086' -f `
    (Join-Path $dataDirectory "influxd.bolt"), `
    (Join-Path $dataDirectory "engine")
$server = Start-Process `
    -FilePath $influxd `
    -ArgumentList $arguments `
    -WorkingDirectory $dataDirectory `
    -WindowStyle Hidden `
    -RedirectStandardOutput $stdout `
    -RedirectStandardError $stderr `
    -PassThru

$ready = $false
for ($attempt = 0; $attempt -lt 30; $attempt++) {
    if ($server.HasExited) {
        break
    }

    try {
        $health = Invoke-RestMethod -Uri "http://127.0.0.1:8086/health" -TimeoutSec 2
        if ($health.status -eq "pass") {
            $ready = $true
            break
        }
    } catch {
        Start-Sleep -Seconds 1
    }
}

if (-not $ready) {
    $details = if (Test-Path -LiteralPath $stderr) {
        (Get-Content -LiteralPath $stderr -Tail 12) -join "`r`n"
    } else {
        "未生成错误日志。"
    }
    throw "InfluxDB 未能启动。`r`n$details"
}

Write-Output "InfluxDB 已在 http://127.0.0.1:8086 启动。"
