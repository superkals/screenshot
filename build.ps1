# 打包独立可执行文件：dist\轻截屏.exe
$ErrorActionPreference = "Stop"
Set-Location -LiteralPath $PSScriptRoot
$root = (Get-Location).Path
$icon = Join-Path $root "assets\app.ico"
$iconPng = Join-Path $root "assets\app_256.png"

python -m PyInstaller `
    --noconfirm `
    --clean `
    --onefile `
    --windowed `
    --name "轻截屏" `
    --icon "$icon" `
    --add-data "$icon;assets" `
    --add-data "$iconPng;assets" `
    --exclude-module numpy `
    --exclude-module pandas `
    --exclude-module matplotlib `
    --exclude-module scipy `
    --exclude-module tensorflow `
    --distpath dist `
    --workpath build `
    --specpath build `
    main.py

if ($LASTEXITCODE -ne 0) {
    throw "PyInstaller 打包失败（退出码 $LASTEXITCODE）"
}

$exe = Join-Path $PSScriptRoot "dist\轻截屏.exe"
if (-not (Test-Path -LiteralPath $exe)) {
    throw "未找到打包产物：$exe"
}
Write-Host "打包完成：$exe"


