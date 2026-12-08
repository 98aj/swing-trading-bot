# LIVE MORNING leg: place the planned orders at the open.
# Schedule in the NSE PRE-OPEN window, ~9:02 AM IST (03:32 UTC on a UTC box) so market
# orders join the opening auction. This is EARLIER than the paper open leg (9:20), which
# only reads the open after it prints.
#
# SAFETY: this script runs a DRY RUN by default (prints what it would send, sends nothing).
# To send real orders, add --live inside the command below AFTER you have validated the
# dry run for several sessions. Requires: valid Upstox token (expires daily ~03:30 IST)
# and the whitelisted static IP (see live/README.md).
Set-Location $PSScriptRoot
$env:PYTHONIOENCODING = "utf-8"
New-Item -ItemType Directory -Force "live\logs" | Out-Null
$log = "live\logs\$(Get-Date -Format yyyy-MM-dd).log"
"=== live open leg at $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') ===" | Out-File -Append -Encoding utf8 $log
# DRY RUN (default). Change to: ... -m live.run execute --live >> ...   to send real orders.
cmd /c "`".venv\Scripts\python.exe`" -m live.run execute >> `"$log`" 2>&1"
$code = $LASTEXITCODE
"=== exit code $code ===" | Out-File -Append -Encoding utf8 $log
exit $code
