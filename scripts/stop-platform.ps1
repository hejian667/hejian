param(
    [switch]$NoMessage
)

$ErrorActionPreference = "Stop"
$projectRoot = (Get-Item -LiteralPath (Join-Path $PSScriptRoot "..")).FullName
$python = [IO.Path]::GetFullPath((Join-Path $projectRoot ".venv\Scripts\python.exe"))
$ports = @(8000..8010) + 8870

function Show-StopMessage {
    param([string]$Message)

    if ($NoMessage) {
        Write-Output $Message
        return
    }

    Add-Type -AssemblyName System.Windows.Forms
    [void][System.Windows.Forms.MessageBox]::Show(
        $Message,
        "禾见智慧农业预测平台",
        [System.Windows.Forms.MessageBoxButtons]::OK,
        [System.Windows.Forms.MessageBoxIcon]::Information
    )
}

$launchMutex = [Threading.Mutex]::new($false, "Local\HejianPlatformLauncher")
$launchLockHeld = $false
$stopped = [System.Collections.Generic.List[int]]::new()
$skipped = [System.Collections.Generic.List[int]]::new()

try {
    try {
        $launchLockHeld = $launchMutex.WaitOne([TimeSpan]::FromMinutes(2))
    } catch [Threading.AbandonedMutexException] {
        $launchLockHeld = $true
    }

    if (-not $launchLockHeld) {
        Show-StopMessage "平台仍在启动，请稍后再试。"
        exit 1
    }

    $listeners = Get-NetTCPConnection -State Listen -ErrorAction SilentlyContinue |
        Where-Object { $_.LocalPort -in $ports } |
        Select-Object OwningProcess, LocalPort -Unique

    foreach ($listener in $listeners) {
        $processId = $listener.OwningProcess
        $process = Get-CimInstance -ClassName Win32_Process `
            -Filter "ProcessId = $processId" -ErrorAction SilentlyContinue
        if (-not $process) {
            continue
        }

        $commandLine = [string]$process.CommandLine
        $pythonArgument = '(?i)^"' + [regex]::Escape($python) + '"(?:\s|$)'
        $portArgument = '(?i)(?:^|\s)--port(?:=|\s+)["'']?' +
            [regex]::Escape([string]$listener.LocalPort) + '(?:["'']?(?:\s|$))'
        $isProjectPython = $commandLine -match $pythonArgument
        $isPlatformServer = $commandLine -match '(?i)(?:^|\s)-m\s+uvicorn\s+backend\.app\.main:app(?:\s|$)'
        $isListeningOnExpectedPort = $commandLine -match $portArgument

        if (-not $isProjectPython -and $isPlatformServer -and $isListeningOnExpectedPort) {
            $parent = Get-CimInstance -ClassName Win32_Process `
                -Filter "ProcessId = $($process.ParentProcessId)" -ErrorAction SilentlyContinue
            if ($parent) {
                $parentCommandLine = [string]$parent.CommandLine
                $parentUsesProjectPython = $parentCommandLine -match $pythonArgument
                $parentIsPlatformServer = $parentCommandLine -match '(?i)(?:^|\s)-m\s+uvicorn\s+backend\.app\.main:app(?:\s|$)'
                $parentUsesExpectedPort = $parentCommandLine -match $portArgument
                if ($parentUsesProjectPython -and $parentIsPlatformServer -and $parentUsesExpectedPort) {
                    # The listening worker can report the base Python executable even when
                    # the project virtual environment launched its matching parent process.
                    Stop-Process -Id ([int]$parent.ProcessId) -Force -ErrorAction Stop
                    $stopped.Add([int]$parent.ProcessId)
                    Stop-Process -Id ([int]$processId) -Force -ErrorAction SilentlyContinue
                    $stopped.Add([int]$processId)
                    continue
                }
            }
        }

        if (-not ($isProjectPython -and $isPlatformServer -and $isListeningOnExpectedPort)) {
            $skipped.Add([int]$processId)
            continue
        }

        Stop-Process -Id ([int]$processId) -Force -ErrorAction Stop
        $stopped.Add([int]$processId)
    }

    if ($stopped.Count -gt 0) {
        Show-StopMessage "禾见平台已关闭。"
    } elseif ($skipped.Count -gt 0) {
        Show-StopMessage "指定端口正在运行其他程序，未关闭这些程序。"
    } else {
        Show-StopMessage "禾见平台当前没有运行。"
    }
} catch {
    Show-StopMessage "关闭平台时发生错误。$($_.Exception.Message)"
    exit 1
} finally {
    if ($launchLockHeld) {
        $launchMutex.ReleaseMutex()
    }
    $launchMutex.Dispose()
}

exit 0
