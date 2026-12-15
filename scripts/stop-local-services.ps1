param(
    [switch]$NoMessage
)

$ErrorActionPreference = "Continue"
$projectRoot = (Get-Item -LiteralPath (Join-Path $PSScriptRoot "..")).FullName
$stateDirectory = Join-Path $projectRoot ".runtime\local-services"
$mosquittoStartedMarker = Join-Path $stateDirectory "mosquitto.started"
$messages = [System.Collections.Generic.List[string]]::new()
$failures = [System.Collections.Generic.List[string]]::new()

try {
    $influxPidFile = Join-Path $projectRoot ".runtime\influxdb\influxd.pid"
    if (Test-Path -LiteralPath $influxPidFile -PathType Leaf) {
        $influxMessages = @(& (Join-Path $PSScriptRoot "stop-local-influxdb.ps1"))
        foreach ($message in $influxMessages) {
            $messages.Add([string]$message)
        }
    }
    if (Test-Path -LiteralPath $influxPidFile -PathType Leaf) {
        $failures.Add("InfluxDB is still running")
    }
} catch {
    $failures.Add($_.Exception.Message)
}

if (Test-Path -LiteralPath $mosquittoStartedMarker -PathType Leaf) {
    try {
        $service = Get-Service -Name "mosquitto" -ErrorAction Stop
        if ($service.Status -ne "Stopped") {
            & (Join-Path $PSScriptRoot "start-local-services.ps1") -ServiceAction Stop
        }
        Remove-Item -LiteralPath $mosquittoStartedMarker -Force
        $messages.Add("Mosquitto was stopped.")
    } catch {
        $failures.Add($_.Exception.Message)
    }
}

if (-not $NoMessage) {
    foreach ($message in $messages) {
        Write-Output $message
    }
}
if ($failures.Count -gt 0) {
    throw ("Local service shutdown was incomplete. " + ($failures -join " "))
}
