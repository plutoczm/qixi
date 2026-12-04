# Daily supplier observation collection (EV5 B).
# Bounded by runtime/live-eval/collect_config.json caps and target; one run per day.
$ErrorActionPreference = 'Continue'
$root = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $root
$env:PYTHONUTF8 = '1'
$dir = Join-Path $root 'runtime\live-eval\dataset'
New-Item -ItemType Directory -Force -Path $dir | Out-Null
$log = Join-Path $dir 'daily_collect.log'
$ts = Get-Date -Format 'yyyy-MM-dd HH:mm:ss'
Add-Content -LiteralPath $log -Value "===== $ts daily collect start ====="
& 'D:\Anaconda3\envs\xunqi\python.exe' -X utf8 'scripts\live_eval_collect.py' 2>&1 | Out-File -LiteralPath $log -Encoding utf8 -Append
$code = $LASTEXITCODE
Add-Content -LiteralPath $log -Value "===== $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') exit=$code ====="
exit $code
