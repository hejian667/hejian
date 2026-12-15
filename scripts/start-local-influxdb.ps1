$ErrorActionPreference = "Stop"

$projectRoot = Split-Path -Parent $PSScriptRoot
$dataDirectory = Join-Path $projectRoot ".runtime\influxdb"
$pidFile = Join-Path $dataDirectory "influxd.pid"
$processControlSource = Join-Path $PSScriptRoot "influxdb-process-control.cs"
if (-not ("Hejian.InfluxDbProcessControl" -as [type])) {
    Add-Type -Path $processControlSource
}
$packageRoot = Join-Path $env:LOCALAPPDATA "Microsoft\WinGet\Packages"
$package = if (Test-Path -LiteralPath $packageRoot -PathType Container) {
    Get-ChildItem -LiteralPath $packageRoot -Directory -Filter "InfluxData.InfluxDB.OSS*" |
        Select-Object -First 1
} else {
    $null
}
$influxd = if ($package) {
    Join-Path $package.FullName "influxd.exe"
} else {
    $null
}

if (-not $influxd -or -not (Test-Path -LiteralPath $influxd -PathType Leaf)) {
    throw "未找到 InfluxDB OSS。请先安装 InfluxDB 2。"
}

$listeners = @(
    Get-NetTCPConnection -State Listen -LocalPort 8086 -ErrorAction SilentlyContinue
)
if ($listeners.Count -gt 0) {
    $processIdentifiers = @($listeners | Select-Object -ExpandProperty OwningProcess -Unique)
    $processes = @(
        foreach ($processIdentifier in $processIdentifiers) {
            Get-CimInstance Win32_Process `
                -Filter "ProcessId=$processIdentifier" -ErrorAction SilentlyContinue
        }
    )
    if ($processes.Count -ne 1 -or $processes[0].Name -ne "influxd.exe") {
        throw "8086 端口已被其他程序占用，未启动 InfluxDB。"
    }
    if ($listeners.LocalAddress -notcontains "127.0.0.1" -or
        @($listeners | Where-Object { $_.LocalAddress -ne "127.0.0.1" }).Count -gt 0) {
        throw "8086 上的 InfluxDB 未监听 127.0.0.1，未接管现有进程。"
    }

    Write-Output "InfluxDB 已在 http://127.0.0.1:8086 运行。"
    return
}

New-Item -ItemType Directory -Path $dataDirectory -Force | Out-Null
$stdout = Join-Path $dataDirectory "stdout.log"
$stderr = Join-Path $dataDirectory "stderr.log"
$arguments = '--bolt-path "{0}" --engine-path "{1}" --http-bind-address 127.0.0.1:8086' -f `
    (Join-Path $dataDirectory "influxd.bolt"), `
    (Join-Path $dataDirectory "engine")
$influxProcessIdentifier = [Hejian.InfluxDbProcessControl]::Start(
    $influxd,
    $arguments,
    $dataDirectory,
    $stdout,
    $stderr
)

$ready = $false
for ($attempt = 0; $attempt -lt 30; $attempt++) {
    $process = Get-CimInstance Win32_Process `
        -Filter "ProcessId=$influxProcessIdentifier" -ErrorAction SilentlyContinue
    if (-not $process) {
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
    $process = Get-CimInstance Win32_Process `
        -Filter "ProcessId=$influxProcessIdentifier" -ErrorAction SilentlyContinue
    if ($process) {
        [void][Hejian.InfluxDbProcessControl]::RequestStop($influxProcessIdentifier)
        for ($attempt = 0; $attempt -lt 15; $attempt++) {
            if (-not (Get-CimInstance Win32_Process `
                        -Filter "ProcessId=$influxProcessIdentifier" -ErrorAction SilentlyContinue)) {
                break
            }
            Start-Sleep -Seconds 1
        }
    }
    $details = if (Test-Path -LiteralPath $stderr) {
        (Get-Content -LiteralPath $stderr -Tail 12) -join "`r`n"
    } else {
        "未生成错误日志。"
    }
    throw "InfluxDB 未能启动。`r`n$details"
}

[IO.File]::WriteAllText($pidFile, [string]$influxProcessIdentifier, [Text.UTF8Encoding]::new($false))
Write-Output "InfluxDB 已在 http://127.0.0.1:8086 启动，进程号 $influxProcessIdentifier。"
