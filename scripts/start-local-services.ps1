param(
    [string]$ServiceAction = ""
)

$ErrorActionPreference = "Stop"
$projectRoot = (Get-Item -LiteralPath (Join-Path $PSScriptRoot "..")).FullName
$serviceName = "mosquitto"
$stateDirectory = Join-Path $projectRoot ".runtime\local-services"
$mosquittoStartedMarker = Join-Path $stateDirectory "mosquitto.started"

function Invoke-MosquittoServiceAction {
    param([ValidateSet("Start", "Stop")][string]$Action)

    $service = Get-Service -Name $serviceName -ErrorAction Stop
    $targetStatus = if ($Action -eq "Start") {
        [System.ServiceProcess.ServiceControllerStatus]::Running
    } else {
        [System.ServiceProcess.ServiceControllerStatus]::Stopped
    }
    if ($service.Status -eq $targetStatus) {
        return
    }

    $identity = [Security.Principal.WindowsIdentity]::GetCurrent()
    $principal = [Security.Principal.WindowsPrincipal]::new($identity)
    $isAdministrator = $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
    if (-not $isAdministrator) {
        $powershellPath = (Get-Process -Id $PID).Path
        $quotedScriptPath = '"' + $PSCommandPath + '"'
        try {
            $elevated = Start-Process `
                -FilePath $powershellPath `
                -ArgumentList @(
                    "-NoProfile",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-File",
                    $quotedScriptPath,
                    "-ServiceAction",
                    $Action
                ) `
                -Verb RunAs `
                -Wait `
                -PassThru
        } catch {
            throw "Windows elevation was canceled or failed while trying to $($Action.ToLowerInvariant()) the Mosquitto service."
        }
        if ($elevated.ExitCode -ne 0) {
            throw "The elevated Mosquitto service action failed with exit code $($elevated.ExitCode)."
        }
    } else {
        if ($Action -eq "Start") {
            Start-Service -Name $serviceName
        } else {
            Stop-Service -Name $serviceName
        }
    }

    $service = Get-Service -Name $serviceName -ErrorAction Stop
    $service.WaitForStatus($targetStatus, [TimeSpan]::FromSeconds(30))
}

if ($ServiceAction) {
    if ($ServiceAction -notin @("Start", "Stop")) {
        throw "Unsupported Mosquitto service action."
    }
    $identity = [Security.Principal.WindowsIdentity]::GetCurrent()
    $principal = [Security.Principal.WindowsPrincipal]::new($identity)
    if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
        throw "Mosquitto service control requires an elevated PowerShell session."
    }
    Invoke-MosquittoServiceAction -Action $ServiceAction
    return
}

function Get-DotEnvValue {
    param(
        [string]$FilePath,
        [string]$Name
    )

    if (-not (Test-Path -LiteralPath $FilePath -PathType Leaf)) {
        return ""
    }
    $pattern = '^\s*' + [regex]::Escape($Name) + '\s*=\s*(.*?)\s*$'
    foreach ($line in Get-Content -LiteralPath $FilePath) {
        if ($line -match $pattern -and $Matches[1] -notmatch '^\s*#') {
            return $Matches[1].Trim().Trim('"').Trim("'")
        }
    }
    return ""
}

function Test-LoopbackHost {
    param([string]$HostName)

    if ($HostName -eq "localhost") {
        return $true
    }
    $addresses = [System.Net.IPAddress]::Any
    if ([System.Net.IPAddress]::TryParse($HostName, [ref]$addresses)) {
        return [System.Net.IPAddress]::IsLoopback($addresses)
    }
    return $false
}

function Test-ThisComputerHost {
    param([string]$HostName)

    if (Test-LoopbackHost -HostName $HostName) {
        return $true
    }
    try {
        $brokerAddresses = [System.Net.Dns]::GetHostAddresses($HostName) |
            Where-Object { $_.AddressFamily -eq [System.Net.Sockets.AddressFamily]::InterNetwork }
        $computerAddresses = @(
            [System.Net.Dns]::GetHostAddresses([System.Net.Dns]::GetHostName()) |
                Where-Object { $_.AddressFamily -eq [System.Net.Sockets.AddressFamily]::InterNetwork }
            Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue |
                Where-Object {
                    $_.AddressState -eq "Preferred" -and $_.IPAddress -notlike "169.254.*"
                } |
                ForEach-Object { [System.Net.IPAddress]::Parse($_.IPAddress) }
        )
        foreach ($brokerAddress in $brokerAddresses) {
            foreach ($computerAddress in $computerAddresses) {
                if ($brokerAddress.Equals($computerAddress)) {
                    return $true
                }
            }
        }
    } catch {
        return $false
    }
    return $false
}

$envPath = Join-Path $projectRoot ".env.local"
$influxUrl = Get-DotEnvValue -FilePath $envPath -Name "AGRI_INFLUX_URL"
$mqttHost = Get-DotEnvValue -FilePath $envPath -Name "AGRI_MQTT_HOST"
$mqttPortValue = Get-DotEnvValue -FilePath $envPath -Name "AGRI_MQTT_PORT"
$mqttTls = Get-DotEnvValue -FilePath $envPath -Name "AGRI_MQTT_TLS"
$startInflux = $false
$startMosquitto = $false

if ($influxUrl) {
    $parsedInfluxUrl = $null
    if (-not [Uri]::TryCreate($influxUrl, [UriKind]::Absolute, [ref]$parsedInfluxUrl)) {
        throw "AGRI_INFLUX_URL in .env.local is not a valid URL."
    }
    $startInflux = $parsedInfluxUrl.Scheme -eq "http" -and
        $parsedInfluxUrl.Port -eq 8086 -and (Test-LoopbackHost -HostName $parsedInfluxUrl.Host)
}

if ($mqttHost -and (Test-ThisComputerHost -HostName $mqttHost)) {
    $mqttPort = 1883
    if ($mqttPortValue -and -not [int]::TryParse($mqttPortValue, [ref]$mqttPort)) {
        throw "AGRI_MQTT_PORT in .env.local is not a valid port."
    }
    if ($mqttPort -ne 1883 -or $mqttTls -match '^(?i:true|1|yes)$') {
        throw "A local Mosquitto service requires AGRI_MQTT_PORT=1883 and AGRI_MQTT_TLS=false."
    }
    $startMosquitto = $true
}

if (-not ($startInflux -or $startMosquitto)) {
    return
}

$startedInflux = $false
$startedMosquitto = $false
$influxPidFile = Join-Path $projectRoot ".runtime\influxdb\influxd.pid"
try {
    if ($startInflux) {
        $previousInfluxListener = Get-NetTCPConnection `
            -State Listen -LocalPort 8086 -ErrorAction SilentlyContinue |
            Select-Object -First 1
        & (Join-Path $PSScriptRoot "start-local-influxdb.ps1")
        if (Test-Path -LiteralPath $influxPidFile -PathType Leaf) {
            $managedInfluxProcessIdentifier = 0
            if ([int]::TryParse(
                    (Get-Content -LiteralPath $influxPidFile -Raw).Trim(),
                    [ref]$managedInfluxProcessIdentifier
                )) {
                $currentInfluxListener = Get-NetTCPConnection `
                    -State Listen -LocalPort 8086 -ErrorAction SilentlyContinue |
                    Where-Object { $_.OwningProcess -eq $managedInfluxProcessIdentifier } |
                    Select-Object -First 1
                $startedInflux = $null -eq $previousInfluxListener -and
                    $null -ne $currentInfluxListener
            }
        }
    }

    if ($startMosquitto) {
        $service = Get-Service -Name $serviceName -ErrorAction Stop
        if ($service.Status -ne "Running") {
            Invoke-MosquittoServiceAction -Action "Start"
            [void](New-Item -ItemType Directory -Path $stateDirectory -Force)
            [IO.File]::WriteAllText(
                $mosquittoStartedMarker,
                [DateTime]::UtcNow.ToString("o"),
                [Text.UTF8Encoding]::new($false)
            )
            $startedMosquitto = $true
            Write-Output "Mosquitto started by the Hejian launcher."
        }

        $listenerAddresses = Get-NetTCPConnection -State Listen -LocalPort 1883 -ErrorAction SilentlyContinue |
            Select-Object -ExpandProperty LocalAddress -Unique
        if ($listenerAddresses -notcontains "127.0.0.1") {
            throw "Mosquitto did not open its required 127.0.0.1:1883 listener."
        }
        $brokerAddresses = [System.Net.Dns]::GetHostAddresses($mqttHost) |
            Where-Object { $_.AddressFamily -eq [System.Net.Sockets.AddressFamily]::InterNetwork }
        if (-not ($brokerAddresses | Where-Object { $listenerAddresses -contains $_.IPAddressToString })) {
            if (-not (Test-LoopbackHost -HostName $mqttHost)) {
                throw "Mosquitto did not open a listener for AGRI_MQTT_HOST."
            }
        }
    }
} catch {
    if ($startedMosquitto) {
        try {
            Invoke-MosquittoServiceAction -Action "Stop"
            Remove-Item -LiteralPath $mosquittoStartedMarker -Force -ErrorAction SilentlyContinue
        } catch {
            Write-Warning "Mosquitto cleanup failed: $($_.Exception.Message)"
        }
    }
    if ($startedInflux) {
        try {
            & (Join-Path $PSScriptRoot "stop-local-influxdb.ps1") -NoMessage
        } catch {
            Write-Warning "InfluxDB cleanup failed: $($_.Exception.Message)"
        }
    }
    throw
}
