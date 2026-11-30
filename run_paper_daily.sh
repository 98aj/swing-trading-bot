#!/usr/bin/env bash
# Daily paper-trading job (Linux/macOS): refresh Upstox data, process new trading days,
# update reports. Run once per trading day after ~4 pm IST; missed days are caught up.
# Output: paper_trading/status.md (read this), journal.md, logs/YYYY-MM-DD.log
set -euo pipefail
cd "$(dirname "$0")"
export PYTHONIOENCODING=utf-8
mkdir -p paper_trading/logs
log="paper_trading/logs/$(date +%F).log"
echo "=== run at $(date '+%F %T %Z') ===" >> "$log"
.venv/bin/python -m paper.trader daily >> "$log" 2>&1
