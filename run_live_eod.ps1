# LIVE EVENING run: size tomorrow's orders for your account, then place the stock orders
# as After-Market Orders (AMO) so they reach the exchange at the next pre-open.
# Schedule ~6:40 pm IST (13:10 UTC on a UTC box), after run_paper_daily.ps1. `plan` waits
# up to 20 minutes for the paper evening run to finish.
#
# SAFETY: DRY RUN (sends nothing) unless your .env contains the line  LIVE_TRADING=yes
Set-Location $PSScriptRoot
$env:PYTHONIOENCODING = "utf-8"
New-Item -ItemType Directory -Force "live\logs" | Out-Null
$log = "live\logs\$(Get-Date -Format yyyy-MM-dd).log"
"=== live evening (plan + AMO) at $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') ===" | Out-File -Append -Encoding utf8 $log
cmd /c "`".venv\Scripts\python.exe`" -m live.run plan >> `"$log`" 2>&1"
$code = $LASTEXITCODE
if ($code -eq 0) {
    cmd /c "`".venv\Scripts\python.exe`" -m live.run execute --amo >> `"$log`" 2>&1"
    $code = $LASTEXITCODE
}
"=== exit code $code ===" | Out-File -Append -Encoding utf8 $log
exit $code
