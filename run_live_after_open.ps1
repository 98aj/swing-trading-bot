# LIVE AFTER-OPEN run (~9:30 am IST = 04:00 UTC on a UTC box).
# 1) retries any buy that was rejected earlier because the cash from that day's sells had
#    not arrived yet (sells fill at the open, ~9:15), and
# 2) reads back what actually filled, into live\fills\<date>.json.
# Orders already sent are never sent twice.
#
# SAFETY: DRY RUN (sends nothing) unless your .env contains the line  LIVE_TRADING=yes
Set-Location $PSScriptRoot
$env:PYTHONIOENCODING = "utf-8"
New-Item -ItemType Directory -Force "live\logs" | Out-Null
$log = "live\logs\$(Get-Date -Format yyyy-MM-dd).log"
"=== live after-open (retry + reconcile) at $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') ===" | Out-File -Append -Encoding utf8 $log
cmd /c "`".venv\Scripts\python.exe`" -m live.run execute >> `"$log`" 2>&1"
cmd /c "`".venv\Scripts\python.exe`" -m live.run reconcile >> `"$log`" 2>&1"
$code = $LASTEXITCODE
"=== exit code $code ===" | Out-File -Append -Encoding utf8 $log
exit $code
