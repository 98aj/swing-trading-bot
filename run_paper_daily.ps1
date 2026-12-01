# Daily paper-trading job: refresh Upstox data, process new trading days, update reports.
# Run any time after ~4 pm IST on a trading day. Missed days are caught up on the next run.
# Output: paper_trading\status.md (read this), journal.md, logs\YYYY-MM-DD.log
# Safe under Task Scheduler / Windows PowerShell 5.1: Python's output (incl. warnings on
# stderr) is redirected by cmd.exe, so a warning can't abort the run.
Set-Location $PSScriptRoot
$env:PYTHONIOENCODING = "utf-8"
New-Item -ItemType Directory -Force "paper_trading\logs" | Out-Null
$log = "paper_trading\logs\$(Get-Date -Format yyyy-MM-dd).log"
"=== run at $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') ===" | Out-File -Append -Encoding utf8 $log
cmd /c "`".venv\Scripts\python.exe`" -m paper.trader daily >> `"$log`" 2>&1"
$code = $LASTEXITCODE
"=== exit code $code ===" | Out-File -Append -Encoding utf8 $log
exit $code
