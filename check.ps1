# 一条命令跑完全部检查。
# 用法：
#   .\check.ps1              # 测试 + 覆盖率 + 真机冒烟
#   .\check.ps1 -SkipSmoke   # 只跑离线部分（没有 Firefly 实例时用）
#   check.cmd                # 同样的东西，绕过 Windows 执行策略
param([switch]$SkipSmoke)

$ErrorActionPreference = 'Continue'
$root = $PSScriptRoot
Set-Location $root
$env:PYTHONIOENCODING = 'utf-8'

function Fail($msg) {
    Write-Host "FAIL: $msg" -ForegroundColor Red
    exit 1
}

# 1) 全量测试
Write-Host "=== 1/3 单元测试 ===" -ForegroundColor Cyan
$testOut = & python -m unittest discover -s tests -t . 2>&1
if ($LASTEXITCODE -ne 0) {
    $testOut | ForEach-Object { Write-Host $_ }
    Fail "单元测试未通过"
}
Write-Host "测试通过（$($testOut | Select-String 'Ran \d+ tests' | ForEach-Object { $_.Line })）"

# 2) 覆盖率（标准库 trace，本机无网装不了 coverage）
Write-Host "=== 2/3 覆盖率（app/）===" -ForegroundColor Cyan
& python -m trace --count --summary --coverdir=.cov --module unittest discover -s tests -t . 2>&1 | Out-Null
if ($LASTEXITCODE -ne 0) { Fail "trace 执行失败" }

$hit = 0
$miss = 0
Get-ChildItem .cov\app.*.cover -ErrorAction SilentlyContinue | ForEach-Object {
    $lines = Get-Content $_.FullName
    $miss += ($lines | Select-String -SimpleMatch ">>>>>>").Count
    $hit += ($lines | Where-Object { $_ -match '^\s*\d+:' }).Count
}
$total = $hit + $miss
if ($total -eq 0) { Fail "没有采集到覆盖率数据" }
$pct = [math]::Round(100.0 * $hit / $total, 1)
Write-Host ("app 覆盖率: {0}%  ({1}/{2} 行)" -f $pct, $hit, $total)

# 3) 真机冒烟（可选）
if ($SkipSmoke) {
    Write-Host "=== 3/3 真机冒烟：已跳过（-SkipSmoke）===" -ForegroundColor Yellow
} else {
    Write-Host "=== 3/3 真机冒烟 ===" -ForegroundColor Cyan
    & python scripts\smoke_real.py 2>&1 | ForEach-Object { Write-Host $_ }
    if ($LASTEXITCODE -ne 0) { Fail "真机冒烟未通过（检查 .env 与 docker compose ps）" }
}

Write-Host "全部通过。" -ForegroundColor Green
exit 0
