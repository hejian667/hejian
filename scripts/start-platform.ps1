param(
    [switch]$NoBrowser
)

$ErrorActionPreference = "Stop"
$projectRoot = Split-Path -Parent $PSScriptRoot
$python = Join-Path $projectRoot ".venv\Scripts\python.exe"
$frontendIndex = Join-Path $projectRoot "frontend\dist\index.html"
$logDirectory = Join-Path $projectRoot ".runtime\desktop-launcher"

function Show-LauncherMessage {
    param(
        [string]$Message,
        [string]$Title = "禾见智慧农业预测平台"
    )

    if ($NoBrowser) {
        [Console]::Error.WriteLine($Message)
        return
    }

    Add-Type -AssemblyName System.Windows.Forms
    [void][System.Windows.Forms.MessageBox]::Show(
        $Message,
        $Title,
        [System.Windows.Forms.MessageBoxButtons]::OK,
        [System.Windows.Forms.MessageBoxIcon]::Information
    )
}

function Test-PlatformServer {
    param([int]$Port)

    $baseUrl = "http://127.0.0.1:$Port"
    try {
        $response = Invoke-WebRequest -Uri "$baseUrl/openapi.json" -TimeoutSec 3 -UseBasicParsing
        # Windows PowerShell 5.1 can misread UTF-8 JSON without a charset header.
        $openApi = [Text.Encoding]::UTF8.GetString($response.RawContentStream.ToArray()) | ConvertFrom-Json
        if ($openApi.info.title -ne "禾见智慧农业预测平台") {
            return $false
        }

        # 复用后端前确认它能服务当前页面的聊天与个人 API 接入。
        $assistantField = $openApi.paths.'/api/assistant/field'.get
        $assistantConnection = $openApi.paths.'/api/assistant/connection'
        if (-not $openApi.paths.'/api/assistant/status'.get -or
            -not $assistantField -or
            -not $openApi.paths.'/api/assistant/turns'.post -or
            -not $assistantConnection.get -or -not $assistantConnection.put -or -not $assistantConnection.delete -or
            -not $openApi.paths.'/api/assistant/connection/test'.post) {
            return $false
        }

        # 「带入当前地块」需要 auto，硬件不可用时由后端选用模拟采样。
        $sourceSchema = ($assistantField.parameters | Where-Object { $_.name -eq "source" }).schema
        $autoSource = (@($sourceSchema) + @($sourceSchema.anyOf)) | Where-Object {
            $_.const -eq "auto" -or $_.enum -contains "auto"
        }
        if (-not $autoSource) {
            return $false
        }

        # 避免新版页面复用不支持离线问答的旧后端。
        $answerMode = $openApi.components.schemas.TurnInput.properties.answer_mode
        if (-not $answerMode -or $answerMode.enum -notcontains "offline") {
            return $false
        }

        $plots = $openApi.paths.'/api/plots'
        if (-not $plots.get -or -not $plots.post -or -not $openApi.paths.'/api/plots/{plot_id}/stats'.get) {
            return $false
        }

        $health = Invoke-RestMethod -Uri "$baseUrl/api/health" -TimeoutSec 3 -UseBasicParsing
        if ($health.code -ne 0) {
            return $false
        }

        $page = Invoke-WebRequest -Uri $baseUrl -TimeoutSec 3 -UseBasicParsing
        return $page.Headers["Content-Type"] -like "text/html*"
    } catch {
        return $false
    }
}

function Test-PortAvailable {
    param([int]$Port)

    $listener = New-Object System.Net.Sockets.TcpListener(
        [System.Net.IPAddress]::Loopback,
        $Port
    )
    try {
        $listener.ExclusiveAddressUse = $true
        $listener.Start()
        return $true
    } catch {
        return $false
    } finally {
        $listener.Stop()
    }
}

if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
    Show-LauncherMessage "未找到项目 Python 环境，请先运行 scripts\setup-platform.ps1。"
    exit 1
}

if (-not (Test-Path -LiteralPath $frontendIndex -PathType Leaf)) {
    Show-LauncherMessage "未找到前端构建文件。请先运行 scripts\setup-platform.ps1。"
    exit 1
}

$ports = @(8000..8010) + 8870
$port = $null
$launchMutex = [Threading.Mutex]::new($false, "Local\HejianPlatformLauncher")
$launchLockHeld = $false
try {
    # A second launch waits for the first server to become ready.
    try {
        $launchLockHeld = $launchMutex.WaitOne([TimeSpan]::FromMinutes(2))
    } catch [Threading.AbandonedMutexException] {
        $launchLockHeld = $true
    }
    if (-not $launchLockHeld) {
        Show-LauncherMessage "平台仍在启动，请稍后再试。"
        exit 1
    }

    $freePort = $null
    foreach ($candidate in $ports) {
        if (Test-PortAvailable -Port $candidate) {
            if ($null -eq $freePort) {
                $freePort = $candidate
            }
        } elseif (Test-PlatformServer -Port $candidate) {
            $port = $candidate
            break
        }
    }

    $launchServer = $null -eq $port
    if ($launchServer) {
        $port = $freePort
        if ($null -eq $port) {
            Show-LauncherMessage "默认端口 8000 至 8010 和演示端口 8870 均无法使用。请释放端口后重新启动。"
            exit 1
        }
    }

    $localServicesScript = Join-Path $PSScriptRoot "start-local-services.ps1"
    if (Test-Path -LiteralPath $localServicesScript -PathType Leaf) {
        & $localServicesScript
    }

    if ($launchServer) {
        [void](New-Item -ItemType Directory -Path $logDirectory -Force)
        $stdout = Join-Path $logDirectory "server-$port-out.log"
        $stderr = Join-Path $logDirectory "server-$port-err.log"
        $server = Start-Process `
            -FilePath $python `
            -ArgumentList @(
                "-X", "utf8", "-m", "uvicorn", "backend.app.main:app",
                "--host", "127.0.0.1", "--port", "$port"
            ) `
            -WorkingDirectory $projectRoot `
            -WindowStyle Hidden `
            -RedirectStandardOutput $stdout `
            -RedirectStandardError $stderr `
            -PassThru

        $ready = $false
        for ($attempt = 0; $attempt -lt 90; $attempt++) {
            if ($server.HasExited) {
                break
            }
            if (Test-PlatformServer -Port $port) {
                $ready = $true
                break
            }
            Start-Sleep -Seconds 1
        }

        if (-not $ready) {
            $diagnostics = ""
            if (Test-Path -LiteralPath $stderr) {
                $diagnostics = (Get-Content -LiteralPath $stderr -Encoding UTF8 -Tail 10) -join "`r`n"
            }
            Show-LauncherMessage "后端启动失败。启动日志保存在 $logDirectory.`r`n$diagnostics"
            exit 1
        }
    }
} catch {
    Show-LauncherMessage "启动平台时发生错误。$($_.Exception.Message)"
    exit 1
} finally {
    if ($launchLockHeld) {
        $launchMutex.ReleaseMutex()
    }
    $launchMutex.Dispose()
}

$baseUrl = "http://127.0.0.1:$port"
if ($NoBrowser) {
    Write-Output $baseUrl
} else {
    try {
        Start-Process -FilePath $baseUrl
    } catch {
        Show-LauncherMessage "平台已启动，请在浏览器中打开 $baseUrl"
    }
}

exit 0
