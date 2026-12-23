# build.ps1 - 一键打包 OsuAudioCheck（单文件 exe + Windows 安装包，内置 FFmpeg/ffprobe）
param(
    [string]$FfmpegDir = ".",
    [string]$Python = "",
    [string]$Version = "0.0.2",
    [string]$InnoSetup = "",
    [switch]$SkipInstaller
)

$ErrorActionPreference = "Stop"
$root = $PSScriptRoot

# 1) 定位 python（优先 .venv 内的 python）
if (-not $Python) {
    $venvPy = Join-Path $root ".venv\Scripts\python.exe"
    if (Test-Path $venvPy) { $Python = $venvPy }
}
if (-not $Python) { $Python = "py" }

# 2) 确保依赖与 PyInstaller 可用
& $Python -m pip install --quiet -r (Join-Path $root "requirements.txt")
if ($LASTEXITCODE -ne 0) { throw "安装 Python 依赖失败" }
& $Python -m pip install --quiet pyinstaller
if ($LASTEXITCODE -ne 0) { throw "安装 PyInstaller 失败" }

# 3) 准备 bin 目录：把 ffmpeg.exe / ffprobe.exe 复制到项目根的 bin\
$binDir = Join-Path $root "bin"
New-Item -ItemType Directory -Path $binDir -Force | Out-Null
foreach ($tool in @("ffmpeg", "ffprobe")) {
    $src = Join-Path $FfmpegDir ($tool + ".exe")
    if (-not (Test-Path $src)) {
        throw "找不到 $src（请用 -FfmpegDir 指定 ffmpeg/ffprobe 所在的目录）"
    }
    Copy-Item $src (Join-Path $binDir ($tool + ".exe")) -Force
}

# 4) 打包单文件 exe
Push-Location $root
try {
    & $Python -m PyInstaller --noconfirm --clean --windowed --onefile --name OsuAudioCheck --icon assets\app.ico app.py
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller 打包失败（退出码 $LASTEXITCODE）" }
} finally {
    Pop-Location
}

# 5) 把 assets 与 bin 复制到输出目录（exe 同目录的 assets/ 和 bin/，
#    供 _set_window_icon() 与 find_tool() 使用）
$outDir = Join-Path $root "dist"
New-Item -ItemType Directory -Path $outDir -Force | Out-Null
Copy-Item -Path (Join-Path $root "assets") -Destination $outDir -Recurse -Force
Copy-Item -Path (Join-Path $root "bin") -Destination $outDir -Recurse -Force

# 6) 编译 Windows 安装包（需要 Inno Setup 6；安装命令：winget install --id JRSoftware.InnoSetup -e）
if (-not $SkipInstaller) {
    $iscc = $InnoSetup
    if (-not $iscc) {
        $candidates = @(Join-Path $env:LOCALAPPDATA "Programs\Inno Setup 6\ISCC.exe")
        if (${env:ProgramFiles(x86)}) {
            $candidates += Join-Path ${env:ProgramFiles(x86)} "Inno Setup 6\ISCC.exe"
        }
        $candidates += Join-Path $env:ProgramFiles "Inno Setup 6\ISCC.exe"
        foreach ($c in $candidates) {
            if ($c -and (Test-Path $c)) { $iscc = $c; break }
        }
    }
    if (-not $iscc) {
        $cmd = Get-Command ISCC.exe -ErrorAction SilentlyContinue
        if ($cmd) { $iscc = $cmd.Source }
    }
    if (-not $iscc -or -not (Test-Path $iscc)) {
        Write-Host "未找到 Inno Setup 6（ISCC.exe），无法生成安装包。" -ForegroundColor Yellow
        Write-Host "请先安装：winget install --id JRSoftware.InnoSetup -e"
        Write-Host "若 ISCC.exe 不在默认位置，请用 -InnoSetup `"C:\...\ISCC.exe`" 指定，或加 -SkipInstaller 只打包 exe。"
        exit 1
    }
    & $iscc "/DMyAppVersion=$Version" (Join-Path $root "installer\OsuAudioCheck.iss")
    if ($LASTEXITCODE -ne 0) { throw "Inno Setup 编译失败（退出码 $LASTEXITCODE）" }
}

Write-Host ""
Write-Host "打包完成。输出目录：dist"
Write-Host "免安装版 exe：dist\OsuAudioCheck.exe"
Write-Host "内置 FFmpeg/ffprobe：dist\bin\ffmpeg.exe、dist\bin\ffprobe.exe"
Write-Host "资源文件：dist\assets（app.ico、app.png）"
if (-not $SkipInstaller) {
    Write-Host "Windows 安装包：dist\OsuAudioCheck-Setup-$Version.exe"
}
