# Daily paper-trading job: refresh Upstox data, process new trading days, update reports.
# Run any time after ~4 pm IST on a trading day. Missed days are caught up on the next run.
# Output: paper_trading\status.md (read this), journal.md, logs\YYYY-MM-DD.log
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
$env:PYTHONIOENCODING = "utf-8"
New-Item -ItemType Directory -Force "paper_trading\logs" | Out-Null
$log = "paper_trading\logs\$(Get-Date -Format yyyy-MM-dd).log"
"=== run at $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') ===" | Out-File -Append -Encoding utf8 $log
& ".\.venv\Scripts\python.exe" -m paper.trader daily 2>&1 | Out-File -Append -Encoding utf8 $log
exit $LASTEXITCODE
