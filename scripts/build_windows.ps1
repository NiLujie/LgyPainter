[CmdletBinding()]
param(
    [switch]$SkipTests
)

$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $PSScriptRoot
$VenvDir = Join-Path $ProjectRoot ".venv-build-windows"
$Python = Join-Path $VenvDir "Scripts\python.exe"
$DistDir = Join-Path $ProjectRoot "dist"
$BuildDir = Join-Path $ProjectRoot "build"
$ReleaseDir = Join-Path $ProjectRoot "release\windows"
$IconPath = Join-Path $ProjectRoot "static\logo-goose-desktop.ico"

function New-BuildVirtualEnvironment {
    if (Get-Command py -ErrorAction SilentlyContinue) {
        & py -3 -m venv --system-site-packages $VenvDir
        return
    }
    if (Get-Command python -ErrorAction SilentlyContinue) {
        & python -m venv --system-site-packages $VenvDir
        return
    }
    throw "未找到 Python。请安装 64 位 Python 3.10 或更高版本并重新执行。"
}

Push-Location $ProjectRoot
try {
    if (-not (Test-Path $Python)) {
        New-BuildVirtualEnvironment
    }

    & $Python -m pip install --upgrade pip
    & $Python -m pip install -r requirements-build-windows.txt
    if ($LASTEXITCODE -ne 0) { throw "构建依赖安装失败。" }
    $AppVersion = (& $Python -c "from version import APP_VERSION; print(APP_VERSION)").Trim()
    if ($LASTEXITCODE -ne 0 -or -not $AppVersion) { throw "无法读取共享版本号。" }

    if (-not $SkipTests) {
        & $Python -m unittest discover -s tests -v
        if ($LASTEXITCODE -ne 0) { throw "自动化测试失败，已停止构建。" }
    }

    Remove-Item -Recurse -Force -ErrorAction SilentlyContinue $DistDir, $BuildDir
    New-Item -ItemType Directory -Force $ReleaseDir | Out-Null

    $PyInstallerArgs = @(
        "--noconfirm", "--clean", "--windowed", "--onedir",
        "--name", "LgyPainter",
        "--add-data", "static;static",
        "--add-data", "creative_skills;creative_skills",
        "--add-data", "config.desktop.example.yaml;.",
        "--collect-all", "webview",
        "--hidden-import", "webview.platforms.edgechromium",
        "--hidden-import", "tkinter",
        "--hidden-import", "tkinter.filedialog",
        "--distpath", $DistDir,
        "--workpath", $BuildDir,
        "desktop_launcher.py"
    )
    if (Test-Path $IconPath) {
        $PyInstallerArgs += @("--icon", $IconPath)
    }
    & $Python -m PyInstaller @PyInstallerArgs
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller 构建失败。" }

    $IsccPath = ""
    $Iscc = Get-Command ISCC.exe -ErrorAction SilentlyContinue
    if ($Iscc) {
        $IsccPath = $Iscc.Path
    }
    if (-not $IsccPath) {
        $KnownPath = "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe"
        if (Test-Path $KnownPath) { $IsccPath = $KnownPath }
    }
    if (-not $IsccPath) {
        $KnownPath = Join-Path $env:LOCALAPPDATA "Programs\Inno Setup 6\ISCC.exe"
        if (Test-Path $KnownPath) { $IsccPath = $KnownPath }
    }
    if (-not $IsccPath) {
        throw "未找到 Inno Setup 6 编译器 ISCC.exe。安装后重新执行此脚本。"
    }
    & $IsccPath "/DAppVersion=$AppVersion" (Join-Path $ProjectRoot "installer\LgyPainter.iss")
    if ($LASTEXITCODE -ne 0) { throw "Inno Setup 编译失败。" }

    $Installer = Join-Path $ReleaseDir "LgyPainter-Desktop-Setup-$AppVersion.exe"
    if (-not (Test-Path $Installer)) { throw "未在预期位置找到安装包：$Installer" }
    Write-Host "`n构建完成：$Installer" -ForegroundColor Green
}
finally {
    Pop-Location
}
