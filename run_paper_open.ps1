# Paper-trading MORNING leg: execute the orders queued last evening at today's open.
# Schedule in the NSE pre-open/open window, ~9:20 AM IST. On a UTC box that is 03:50 UTC.
# The evening leg is run_paper_daily.ps1 (after ~4 pm IST / 13:00 UTC).
# Missed runs are caught up automatically; if this never runs, the evening leg fills at
# the open itself, so paper results never depend on both scripts firing.
# Output: paper_trading\status.md, journal.md, logs\YYYY-MM-DD.log
Set-Location $PSScriptRoot
$env:PYTHONIOENCODING = "utf-8"
New-Item -ItemType Directory -Force "paper_trading\logs" | Out-Null
$log = "paper_trading\logs\$(Get-Date -Format yyyy-MM-dd).log"
"=== open leg at $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') ===" | Out-File -Append -Encoding utf8 $log
cmd /c "`".venv\Scripts\python.exe`" -m paper.trader open >> `"$log`" 2>&1"
$code = $LASTEXITCODE
"=== exit code $code ===" | Out-File -Append -Encoding utf8 $log
exit $code
