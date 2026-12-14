param(
    [switch]$RebuildPython,
    [string]$Python = "python"
)

$ErrorActionPreference = "Stop"
$projectRoot = (Get-Item -LiteralPath (Join-Path $PSScriptRoot "..")).FullName
$venvDirectory = Join-Path $projectRoot ".venv"
$venvPython = Join-Path $venvDirectory "Scripts\python.exe"
$npm = Get-Command npm.cmd -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
if (-not $npm) {
    throw "未找到 npm.cmd。请安装 frontend/package.json 所列版本范围内的 Node.js。"
}

function Invoke-SetupStep {
    param([string]$Executable, [string[]]$Arguments, [string]$Failure)

    & $Executable @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw $Failure
    }
}

$checkPythonVersion = "import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)"
Push-Location -LiteralPath $projectRoot
try {
    if ($RebuildPython -or -not (Test-Path -LiteralPath $venvPython -PathType Leaf)) {
        $basePython = Get-Command $Python -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
        if (-not $basePython) {
            throw "未找到 Python 3.11 或更高版本。请安装受支持的 Python，或用 -Python 指定 python.exe。"
        }
        $basePythonPath = $basePython.Path
        Invoke-SetupStep $basePythonPath @("-c", $checkPythonVersion) "创建虚拟环境需要 Python 3.11 或更高版本。"

        if ($RebuildPython -and (Test-Path -LiteralPath $venvDirectory)) {
            $archiveDirectory = Join-Path $projectRoot ".runtime"
            [void](New-Item -ItemType Directory -Path $archiveDirectory -Force)
            foreach ($path in @($venvDirectory, $archiveDirectory)) {
                $directory = Get-Item -LiteralPath $path -Force
                if (-not $directory.PSIsContainer -or $directory.Parent.FullName -ne $projectRoot -or
                    ($directory.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
                    throw "无法在项目内备份虚拟环境。请检查目录 $path"
                }
            }
            $backup = Join-Path $archiveDirectory ("venv-backup-" + [guid]::NewGuid().ToString("N"))
            Move-Item -LiteralPath $venvDirectory -Destination $backup
            Write-Host "原 Python 环境已备份到 $backup"
        }

        Invoke-SetupStep $basePythonPath @("-m", "venv", $venvDirectory) "创建 Python 虚拟环境失败。"
    }

    Invoke-SetupStep $venvPython @("-c", $checkPythonVersion) "项目 Python 环境不可用（需 Python 3.11 或更高版本）。请用 -RebuildPython 重建。"
    Invoke-SetupStep $venvPython @("-m", "pip", "install", "--disable-pip-version-check", "-r", "backend\requirements.txt") `
        "安装后端依赖失败。请检查下载错误后重试。"
    Invoke-SetupStep $npm.Path @("ci", "--prefix", "frontend", "--engine-strict", "--no-audit", "--no-fund") `
        "安装前端依赖失败。请检查 Node.js 版本和下载错误后重试。"
    Invoke-SetupStep $npm.Path @("run", "build", "--prefix", "frontend") "构建前端失败。"
    Write-Host "项目已就绪。运行 .\scripts\start-platform.ps1 启动。"
} finally {
    Pop-Location
}
