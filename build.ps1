# build.ps1 - 一键打包 OsuAudioCheck（单目录，内置 FFmpeg/ffprobe）
param(
    [string]$FfmpegDir = ".",
    [string]$Python = ""
)

$ErrorActionPreference = "Continue"
$root = $PSScriptRoot

# 1) 定位 python（优先 .venv 内的 python）
if (-not $Python) {
    $venvPy = Join-Path $root ".venv\Scripts\python.exe"
    if (Test-Path $venvPy) { $Python = $venvPy }
}
if (-not $Python) { $Python = "py" }

# 2) 确保 PyInstaller 可用
& $Python -m pip install --quiet pyinstaller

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

# 4) 打包（单目录 onedir）
Push-Location $root
try {
    & $Python -m PyInstaller --noconfirm --clean --windowed --name OsuAudioCheck --icon assets\app.ico app.py
} finally {
    Pop-Location
}

# 5) 把 assets 与 bin 复制到输出目录（exe 同目录的 assets/ 和 bin/，
#    供 _set_window_icon() 与 find_tool() 使用）
$outDir = Join-Path $root "dist\OsuAudioCheck"
New-Item -ItemType Directory -Path $outDir -Force | Out-Null
Copy-Item -Path (Join-Path $root "assets") -Destination $outDir -Recurse -Force
Copy-Item -Path (Join-Path $root "bin") -Destination $outDir -Recurse -Force

Write-Host ""
Write-Host "打包完成。输出目录：dist\OsuAudioCheck"
Write-Host "exe：dist\OsuAudioCheck\OsuAudioCheck.exe"
Write-Host "内置 FFmpeg/ffprobe：dist\OsuAudioCheck\bin\ffmpeg.exe、dist\OsuAudioCheck\bin\ffprobe.exe"
Write-Host "资源文件：dist\OsuAudioCheck\assets（app.ico、app.png）"
