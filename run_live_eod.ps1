# LIVE EVENING leg: decide tomorrow's orders and snapshot them into a plan file.
# Schedule after ~4 pm IST (13:00 UTC), AFTER run_paper_daily.ps1 has run, because the
# plan reads the strategy's queued orders from paper_trading/state.json.
# This never sends anything; it only writes live/orders/<next-trading-day>.json.
Set-Location $PSScriptRoot
$env:PYTHONIOENCODING = "utf-8"
New-Item -ItemType Directory -Force "live\logs" | Out-Null
$log = "live\logs\$(Get-Date -Format yyyy-MM-dd).log"
"=== live plan at $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') ===" | Out-File -Append -Encoding utf8 $log
cmd /c "`".venv\Scripts\python.exe`" -m live.run plan >> `"$log`" 2>&1"
$code = $LASTEXITCODE
"=== exit code $code ===" | Out-File -Append -Encoding utf8 $log
exit $code
