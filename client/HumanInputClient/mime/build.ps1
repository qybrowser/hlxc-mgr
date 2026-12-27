<#
.SYNOPSIS
把 MIME-mouse 打包成 mime_engine.exe（onedir），放到 HumanInputClient\mime\ 下。

.DESCRIPTION
产物结构（onenir，不要把 models 打进包里：一是能换模型不用重打包，二是 onefile 每次
启动都要把上百 MB 解到临时目录，冷启动更慢）：

    mime\
      mime_engine.exe
      _internal\...
      models\event_ar_hm_mlp.pt
      models\firsthead_q2.pt
      models\duration_pool.npy

.PARAMETER MimeProject
MIME-mouse 源码目录，默认与本项目同级的 MIME-mouse 目录。

.PARAMETER Python
打包用的解释器，默认 MIME-mouse\.venv\Scripts\python.exe（必须有 torch）。

.PARAMETER Clean
先删掉旧的 dist/build 再打。
#>
param(
    [string]$MimeProject = "",
    [string]$Python = "",
    [switch]$Clean,
    [switch]$SkipCopy
)

$ErrorActionPreference = "Stop"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$client = Split-Path -Parent $here
if (-not $MimeProject) { $MimeProject = Join-Path $here "..\..\..\..\MIME-mouse" }
if (-not $Python) { $Python = Join-Path $MimeProject ".venv\Scripts\python.exe" }

if (-not (Test-Path $Python)) { throw "找不到打包用的 Python：$Python" }
if (-not (Test-Path (Join-Path $MimeProject "generate.py"))) { throw "MIME-mouse 目录不对：$MimeProject" }

$dist = Join-Path $here "dist"
$work = Join-Path $here "build"
if ($Clean) {
    Remove-Item -Recurse -Force $dist, $work -ErrorAction SilentlyContinue
}

Write-Host "== PyInstaller 打包（onedir）" -ForegroundColor Cyan
& $Python -m PyInstaller (Join-Path $here "mime_engine.py") `
    --name mime_engine `
    --onedir `
    --console `
    --noconfirm `
    --paths $MimeProject `
    --hidden-import generate `
    --hidden-import models.event_ar `
    --hidden-import models.firsthead `
    --hidden-import models.event_stream_polar `
    --hidden-import models.firsthead `
    --collect-submodules models `
    --exclude-module matplotlib `
    --exclude-module IPython `
    --exclude-module tkinter `
    --exclude-module pytest `
    --exclude-module PIL `
    --distpath $dist `
    --workpath $work `
    --specpath $work
if ($LASTEXITCODE -ne 0) { throw "PyInstaller 失败（退出码 $LASTEXITCODE）" }

$built = Join-Path $dist "mime_engine"
$source = Join-Path $built "mime_engine.exe"
if (-not (Test-Path $source)) { throw "没生成 $source" }

if (-not $SkipCopy) {
    Write-Host "== 复制到 $here（覆盖旧产物，保留 models）" -ForegroundColor Cyan
    Get-ChildItem $here -Force | Where-Object { $_.Name -notin @("mime_engine.py", "build.ps1", "dist", "build", "models", "README.md") } |
        Remove-Item -Recurse -Force -ErrorAction SilentlyContinue
    Copy-Item (Join-Path $built "*") $here -Recurse -Force
}

$models = Join-Path $here "models"
New-Item -ItemType Directory -Force -Path $models | Out-Null
foreach ($name in @("event_ar_hm_mlp.pt", "firsthead_q2.pt", "duration_pool.npy")) {
    $from = @(
        (Join-Path $MimeProject "training\$name"),
        (Join-Path $MimeProject "$name")
    ) | Where-Object { Test-Path $_ } | Select-Object -First 1
    if (-not $from) { throw "MIME-mouse 里找不到 $name" }
    $to = Join-Path $models $name
    if (-not (Test-Path $to) -or (Get-Item $from).Length -ne (Get-Item $to).Length) {
        Copy-Item $from $to -Force
    }
}

$size = (Get-ChildItem $here -Recurse -File | Measure-Object Length -Sum).Sum / 1MB
Write-Host ("== 完成：{0}（{1:N0} MB）" -f $here, $size) -ForegroundColor Green
Write-Host "自检： & '$here\mime_engine.exe' --health"
