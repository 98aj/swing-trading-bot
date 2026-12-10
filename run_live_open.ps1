# LIVE MORNING run (pre-open, ~9:02 am IST = 03:32 UTC on a UTC box).
# Places whatever the evening AMO run could not: ETF orders (the gold/cash sleeve can't be
# an AMO) and anything that failed. Orders already sent are never sent twice.
# Needs a fresh Upstox token (they expire ~03:30 IST) — without one it refuses to send,
# which is harmless: the stock orders already went in as AMOs the evening before.
#
# SAFETY: DRY RUN (sends nothing) unless your .env contains the line  LIVE_TRADING=yes
Set-Location $PSScriptRoot
$env:PYTHONIOENCODING = "utf-8"
New-Item -ItemType Directory -Force "live\logs" | Out-Null
$log = "live\logs\$(Get-Date -Format yyyy-MM-dd).log"
"=== live morning (pre-open) at $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') ===" | Out-File -Append -Encoding utf8 $log
cmd /c "`".venv\Scripts\python.exe`" -m live.run execute >> `"$log`" 2>&1"
$code = $LASTEXITCODE
"=== exit code $code ===" | Out-File -Append -Encoding utf8 $log
exit $code
