param(
    [switch]$NoMessage
)

$ErrorActionPreference = "Stop"
$projectRoot = (Get-Item -LiteralPath (Join-Path $PSScriptRoot "..")).FullName
$dataDirectory = Join-Path $projectRoot ".runtime\influxdb"
$pidFile = Join-Path $dataDirectory "influxd.pid"
$processControlSource = Join-Path $PSScriptRoot "influxdb-process-control.cs"
if (-not ("Hejian.InfluxDbProcessControl" -as [type])) {
    Add-Type -Path $processControlSource
}

if (-not (Test-Path -LiteralPath $pidFile -PathType Leaf)) {
    if (-not $NoMessage) {
        Write-Output "InfluxDB was not started by the Hejian launcher."
    }
    return
}

$influxProcessIdentifier = 0
if (-not [int]::TryParse(
        (Get-Content -LiteralPath $pidFile -Raw).Trim(),
        [ref]$influxProcessIdentifier
    )) {
    throw "The InfluxDB process marker is invalid. Remove $pidFile after checking the running process."
}

$process = Get-CimInstance Win32_Process -Filter "ProcessId=$influxProcessIdentifier" -ErrorAction SilentlyContinue
if (-not $process) {
    [IO.File]::Delete($pidFile)
    if (-not $NoMessage) {
        Write-Output "InfluxDB was already stopped."
    }
    return
}

$expectedBoltPath = Join-Path $dataDirectory "influxd.bolt"
$expectedEnginePath = Join-Path $dataDirectory "engine"
$escapedBoltPath = [regex]::Escape($expectedBoltPath)
$escapedEnginePath = [regex]::Escape($expectedEnginePath)
$commandLine = [string]$process.CommandLine
$isExpectedInfluxProcess = $process.Name -eq "influxd.exe" -and
    $commandLine -match "(?i)--bolt-path\s+`"?$escapedBoltPath`"?(?:\s|$)" -and
    $commandLine -match "(?i)--engine-path\s+`"?$escapedEnginePath`"?(?:\s|$)" -and
    $commandLine -match "(?i)--http-bind-address\s+`"?127\.0\.0\.1:8086`"?(?:\s|$)"

if (-not $isExpectedInfluxProcess) {
    [IO.File]::Delete($pidFile)
    throw "The recorded process no longer matches the Hejian InfluxDB instance. It was left running."
}

if (-not [Hejian.InfluxDbProcessControl]::RequestStop($influxProcessIdentifier)) {
    if (-not (Get-CimInstance Win32_Process `
                -Filter "ProcessId=$influxProcessIdentifier" -ErrorAction SilentlyContinue)) {
        [IO.File]::Delete($pidFile)
        return
    }
    throw "Could not send a graceful shutdown request to InfluxDB process $influxProcessIdentifier. It was left running."
}

for ($attempt = 0; $attempt -lt 30; $attempt++) {
    if (-not (Get-CimInstance Win32_Process `
                -Filter "ProcessId=$influxProcessIdentifier" -ErrorAction SilentlyContinue)) {
        break
    }
    Start-Sleep -Seconds 1
}

if (Get-CimInstance Win32_Process -Filter "ProcessId=$influxProcessIdentifier" -ErrorAction SilentlyContinue) {
    throw "InfluxDB process $influxProcessIdentifier did not stop. The process marker was retained."
}

[IO.File]::Delete($pidFile)
if (-not $NoMessage) {
    Write-Output "Hejian InfluxDB stopped. Its data remains in $dataDirectory."
}
