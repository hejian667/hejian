param(
    [Parameter(Mandatory = $true)]
    [string]$BrokerAddress,

    [Parameter(Mandatory = $true)]
    [string]$LanRange
)

$ErrorActionPreference = "Stop"
$principal = [Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw "Run this script from an elevated PowerShell session."
}

$projectRoot = Split-Path -Parent $PSScriptRoot
$brokerService = Get-CimInstance Win32_Service -Filter "Name='mosquitto'"
if (-not $brokerService) {
    throw "The Mosquitto Windows service is not installed."
}

$brokerExecutable = if ($brokerService.PathName -match '^"([^"]+)"') {
    $Matches[1]
} else {
    ($brokerService.PathName -split '\s+', 2)[0]
}
$brokerDirectory = Split-Path -Parent $brokerExecutable
$brokerDataDirectory = Join-Path $brokerDirectory "local-data"
$passwordFile = Join-Path $brokerDataDirectory "password_file"
if (-not (Test-Path -LiteralPath $passwordFile -PathType Leaf)) {
    throw "The Mosquitto password file is missing."
}

$mqttRuleName = "Hejian Mosquitto LAN 1883"
if (-not (Get-NetFirewallRule -DisplayName $mqttRuleName -ErrorAction SilentlyContinue)) {
    New-NetFirewallRule `
        -DisplayName $mqttRuleName `
        -Direction Inbound `
        -Action Allow `
        -Protocol TCP `
        -LocalPort 1883 `
        -LocalAddress $BrokerAddress `
        -RemoteAddress $LanRange `
        -Profile Private | Out-Null
}

$ntpRuleName = "Hejian Windows Time LAN 123"
if (-not (Get-NetFirewallRule -DisplayName $ntpRuleName -ErrorAction SilentlyContinue)) {
    New-NetFirewallRule `
        -DisplayName $ntpRuleName `
        -Direction Inbound `
        -Action Allow `
        -Protocol UDP `
        -LocalPort 123 `
        -LocalAddress $BrokerAddress `
        -RemoteAddress $LanRange `
        -Profile Private | Out-Null
}

$icacls = Join-Path $env:WINDIR "System32\icacls.exe"
& $icacls $passwordFile /grant "NT AUTHORITY\SYSTEM:(R)" | Out-Null
if ($LASTEXITCODE -ne 0) {
    throw "Could not grant the Mosquitto service access to its password file."
}

$temporaryPidFile = Join-Path $projectRoot ".runtime\mosquitto\manual.pid"
if (Test-Path -LiteralPath $temporaryPidFile) {
    $temporaryPid = [int](Get-Content -LiteralPath $temporaryPidFile -Raw)
    $temporaryProcess = Get-CimInstance Win32_Process -Filter "ProcessId=$temporaryPid" -ErrorAction SilentlyContinue
    if ($temporaryProcess -and $temporaryProcess.Name -eq "mosquitto.exe" -and
        $temporaryProcess.CommandLine -match "mosquitto-now\.conf") {
        Stop-Process -Id $temporaryPid -Force
        Start-Sleep -Seconds 1
    }
    [IO.File]::Delete($temporaryPidFile)
}

$ntpProviderPath = "HKLM:\SYSTEM\CurrentControlSet\Services\W32Time\TimeProviders\NtpServer"
$timeConfigPath = "HKLM:\SYSTEM\CurrentControlSet\Services\W32Time\Config"
New-ItemProperty -Path $ntpProviderPath -Name Enabled -Value 1 -PropertyType DWord -Force | Out-Null
New-ItemProperty -Path $timeConfigPath -Name AnnounceFlags -Value 5 -PropertyType DWord -Force | Out-Null
Set-Service -Name w32time -StartupType Automatic
& w32tm.exe /config /update | Out-Null
if ((Get-Service -Name w32time).Status -eq "Running") {
    Restart-Service -Name w32time -Force
} else {
    Start-Service -Name w32time
}

$brokerStatus = Get-Service -Name mosquitto
if ($brokerStatus.Status -eq "Running") {
    Restart-Service -Name mosquitto -Force
} else {
    Start-Service -Name mosquitto
}

$brokerReady = $false
for ($attempt = 0; $attempt -lt 10; $attempt++) {
    $listeners = Get-NetTCPConnection -State Listen -LocalPort 1883 -ErrorAction SilentlyContinue
    if ($listeners.LocalAddress -contains $BrokerAddress -and $listeners.LocalAddress -contains "127.0.0.1") {
        $brokerReady = $true
        break
    }
    Start-Sleep -Seconds 1
}
if (-not $brokerReady) {
    throw "Mosquitto did not start on loopback and the configured LAN address."
}

$timeResponse = & w32tm.exe /stripchart /computer:$BrokerAddress /samples:1 /dataonly 2>&1
if (($timeResponse -join "`n") -match "0x800705B4") {
    throw "Windows Time did not answer an NTP request on the LAN address."
}

Write-Output "Mosquitto and Windows Time are available to the private LAN."
