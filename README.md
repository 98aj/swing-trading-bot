# swing-trading-bot

A weekly **momentum swing-trading bot for Indian stocks (NSE)**, with a full backtest and a paper-trading engine.
It uses Upstox market data. **It never places real orders**: paper trading only simulates fills.

> Not investment advice. Backtests are not guarantees: expect losing years and deep drawdowns.

---

## Strategy: v3.1

| | |
|---|---|
| **Universe** | Nifty 200 stocks, with at least ₹10 cr median daily turnover |
| **Signal** | (6-month + 12-month return, skipping the last month) ÷ 6-month volatility |
| **Entry filter** | Price above its 100-day and 200-day moving averages |
| **Portfolio** | Top 8 stocks, equal weight (6 stocks for ₹50k) |
| **Exits** | Rank drops below 16, close below 200-DMA, or trailing stop (4 × ATR from the peak, **checked daily**) |
| **Market filter** | No new buys when fewer than 40% of Nifty 200 stocks are above their 200-DMA; idle cash goes to GOLDBEES when gold is in an uptrend |
| **Timing** | Signals on the week's last close; orders fill at the next trading day's open |

### Backtest (2011 → Nov 2026, after all costs and Indian capital-gains tax)

| Version | Return per year | Worst fall | ₹1L became |
|---|---|---|---|
| Today's Nifty 200 list (has survivorship bias) | 21–23% | −31% | ~₹25L |
| **Honest: past lists each year, delisted stocks included** | **~20%** | **−36% (v3.1)** | ~₹19L |
| Nifty 200 index | 10% | −38% | ₹4.6L |

**Realistic expectation: 16–21% a year, with falls of 35–40% possible along the way.**
Details: [`reports/survivorship.md`](reports/survivorship.md) and [`reports/improve.md`](reports/improve.md).

---

## Project layout

```
backtest/data.py          Upstox data download + daily incremental update, NSE holidays
backtest/engine.py        Strategy rules, costs, tax, day-by-day Simulator (shared by backtest and paper)
backtest/run.py           Full backtest report  -> reports/report.md
backtest/bhav.py          NSE bhavcopy archive (incl. delisted stocks) for the survivorship-free test
backtest/survivorship.py  Survivorship check + capital-size illustration
backtest/improve*.py      Strategy-variant experiments
paper/trader.py           Paper trading: init / daily / status
run_paper_daily.ps1       Daily job for Windows
run_paper_daily.sh        Daily job for Linux/macOS
paper_trading/            The paper account: state.json, status.md, journal.md, trades.csv, equity.csv
```

---

## How the bot runs

It is a **run-once-and-exit job, not a server**. Run it once per trading day after about 4 pm IST. Each run takes about a minute:
1. It downloads the day's candles from Upstox.
2. It processes every trading day since the last run (missed days are caught up automatically).
3. It records simulated fills, checks stops, and on the week's last trading day ranks stocks and queues next-open orders.
4. It writes `paper_trading/status.md`, then exits.

All memory lives in `paper_trading/state.json`. Copy the folder to another machine and it carries on from the same point.

### Background loop or scheduler?

**Use a scheduler (a systemd timer, or cron / Task Scheduler). Don't run it as a loop.**

| | Scheduler (recommended) | Loop running in the background |
|---|---|---|
| Fits the strategy | ✅ The strategy only uses daily closes; one run a day is all it needs | ❌ Runs all day and does nothing 99.9% of the time |
| After a crash or reboot | ✅ The next scheduled run starts fresh | ❌ The process dies silently; needs a supervisor to restart it |
| Missed runs | ✅ A systemd timer with `Persistent=true` runs as soon as the machine is back; the bot then catches up on missed days | ⚠️ Only if you write that logic yourself |
| Memory, stale connections, leaks | ✅ None: the process exits after each run | ❌ Can build up over weeks |
| Updating the code | ✅ `git pull`; the next run uses the new code | ❌ Needs a restart |

A loop only makes sense for intraday strategies that react to live prices. This one doesn't.

---

## Run it on a cloud instance (Ubuntu 22.04 / 24.04)

A small VM is enough: 1 vCPU, 2 GB RAM (or 1 GB plus swap), 10 GB disk. Any provider works: AWS Lightsail, DigitalOcean, Oracle Cloud free tier, Hetzner…
The time zone doesn't matter, because the bot computes Indian time itself.

### 1. Install

```bash
sudo apt update && sudo apt install -y git python3 python3-venv
git clone https://github.com/98aj/swing-trading-bot.git
cd swing-trading-bot
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
chmod +x run_paper_daily.sh
```

### 2. Download the market data (first time only, ~15 minutes)

`data/` is not in git (it's 1+ GB), so build it on the instance:

```bash
.venv/bin/python -m backtest.data          # Nifty 200/500 + ETFs + indices since 2010
```

### 3. Paper account

The repository already contains the current paper account (`paper_trading/state.json`), so the next run carries on from it.
To start a fresh account instead:

```bash
.venv/bin/python -m paper.trader init --capital 100000 --positions 8 --force    # ₹1L, 8 stocks
.venv/bin/python -m paper.trader init --capital 50000  --positions 6 --force    # ₹50k, 6 stocks
```

> **Only one machine should run the account.** Once the instance takes over, stop running it on your PC.
> To move it back, copy `paper_trading/` back the same way.

### 4. Test a run

```bash
./run_paper_daily.sh
cat paper_trading/status.md
tail -n 50 paper_trading/logs/$(date +%F).log
```

### 5a. Schedule it with a systemd timer (recommended)

The timer runs Monday–Friday at 18:30 IST. `Persistent=true` makes it run as soon as the machine is back up if a run was missed.
Replace `ubuntu` with your username if it's different.

```bash
sudo tee /etc/systemd/system/swingbot.service >/dev/null <<'EOF'
[Unit]
Description=Swing bot daily paper-trading run
Wants=network-online.target
After=network-online.target

[Service]
Type=oneshot
User=ubuntu
WorkingDirectory=/home/ubuntu/swing-trading-bot
ExecStart=/home/ubuntu/swing-trading-bot/run_paper_daily.sh
EOF

sudo tee /etc/systemd/system/swingbot.timer >/dev/null <<'EOF'
[Unit]
Description=Run swing bot every weekday at 18:30 IST

[Timer]
OnCalendar=Mon..Fri 18:30 Asia/Kolkata
Persistent=true

[Install]
WantedBy=timers.target
EOF

sudo systemctl daemon-reload
sudo systemctl enable --now swingbot.timer
systemctl list-timers swingbot.timer          # shows the next run time
sudo systemctl start swingbot.service         # optional: run once now
journalctl -u swingbot.service -n 50          # service log
```

NSE holidays don't need special handling: the run just reports "No new trading day".

### 5b. Or use cron (simpler)

Cron runs in the server's time zone, usually UTC. 18:30 IST is 13:00 UTC:

```bash
crontab -e
# add this line:
0 13 * * 1-5 /home/ubuntu/swing-trading-bot/run_paper_daily.sh
```

Unlike the systemd timer, cron does **not** catch up a run missed while the server was down. The next day's run still processes the missed days.

### 6. Daily check

```bash
cat ~/swing-trading-bot/paper_trading/status.md      # equity, holdings with stop levels, next orders, top 10 ranking
cat ~/swing-trading-bot/paper_trading/journal.md     # day-by-day log of fills and signals
```

### Updating the code

```bash
cd ~/swing-trading-bot && git pull && .venv/bin/pip install -r requirements.txt
```

The paper account is unaffected, because `state.json` is only written by the bot.
If you also commit on your PC, don't commit `paper_trading/` from there: the instance's copy is the live one.

---

## Run it on a Windows instance (Windows Server 2019/2022/2025 or Windows 10/11)

A VM with 2 GB RAM is enough; 4 GB makes Windows itself more comfortable. Connect with Remote Desktop and open **PowerShell as Administrator**.

### 1. Set the server clock to Indian time

The schedule below says 18:30, which means the server's local time.

```powershell
Set-TimeZone -Id "India Standard Time"
```

### 2. Install Python 3.12 and Git

With winget (Windows 10/11, Server 2025):

```powershell
winget install -e --id Python.Python.3.12 --scope machine
winget install -e --id Git.Git
```

Without winget (Server 2019/2022), download and install silently:

```powershell
$ProgressPreference = "SilentlyContinue"
Invoke-WebRequest https://www.python.org/ftp/python/3.12.10/python-3.12.10-amd64.exe -OutFile $env:TEMP\py.exe
Start-Process $env:TEMP\py.exe -Wait -ArgumentList "/quiet InstallAllUsers=1 PrependPath=1 Include_test=0"
Invoke-WebRequest https://github.com/git-for-windows/git/releases/download/v2.47.1.windows.1/Git-2.47.1-64-bit.exe -OutFile $env:TEMP\git.exe
Start-Process $env:TEMP\git.exe -Wait -ArgumentList "/VERYSILENT /NORESTART"
```

**Close and reopen PowerShell (as Administrator)** so it picks up the new PATH, then check:

```powershell
python --version      # Python 3.12.x
git --version
```

### 3. Get the code and install the packages

```powershell
mkdir C:\bots -Force; cd C:\bots
git clone https://github.com/98aj/swing-trading-bot.git
cd C:\bots\swing-trading-bot
python -m venv .venv
.venv\Scripts\python -m pip install --upgrade pip
.venv\Scripts\pip install -r requirements.txt
```

For a private repository, `git clone` asks you to sign in to GitHub. Use your GitHub username and a **personal access token** (GitHub → Settings → Developer settings → Personal access tokens) as the password.

### 4. Download the market data (first time only, ~15 minutes)

```powershell
.venv\Scripts\python -m backtest.data
```

### 5. Test a run

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File C:\bots\swing-trading-bot\run_paper_daily.ps1
Get-Content C:\bots\swing-trading-bot\paper_trading\status.md
```

The log in `paper_trading\logs\` should end with `=== exit code 0 ===`.

### 6. Schedule it

This creates a task that runs Monday–Friday at 18:30 IST. It runs under the SYSTEM account, so it keeps working after you disconnect from Remote Desktop, and it catches up a missed run when the server comes back.

```powershell
$action   = New-ScheduledTaskAction -Execute "powershell.exe" `
            -Argument '-NoProfile -ExecutionPolicy Bypass -File "C:\bots\swing-trading-bot\run_paper_daily.ps1"' `
            -WorkingDirectory "C:\bots\swing-trading-bot"
$trigger  = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday,Tuesday,Wednesday,Thursday,Friday -At 18:30
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Minutes 30) `
            -RestartCount 2 -RestartInterval (New-TimeSpan -Minutes 15)
Register-ScheduledTask -TaskName "SwingBotPaper" -Action $action -Trigger $trigger -Settings $settings `
            -User "SYSTEM" -RunLevel Highest -Force
```

Check and test it:

```powershell
Start-ScheduledTask -TaskName "SwingBotPaper"                                  # run once now
Get-ScheduledTaskInfo -TaskName "SwingBotPaper" | Select LastRunTime, LastTaskResult, NextRunTime
```

`LastTaskResult` should be `0`. To remove the task later: `Unregister-ScheduledTask -TaskName "SwingBotPaper" -Confirm:$false`.

### 7. Daily check

Connect with Remote Desktop and open `C:\bots\swing-trading-bot\paper_trading\status.md`, or run:

```powershell
Get-Content C:\bots\swing-trading-bot\paper_trading\status.md
```

### Updating the code later

```powershell
cd C:\bots\swing-trading-bot
git pull
.venv\Scripts\pip install -r requirements.txt
```

### On a local PC instead

Use the same steps 2–6. If the PC is often off at 18:30, `-StartWhenAvailable` runs the task when the PC next starts. You can also just run the script whenever the PC is on: missed days are caught up.

---

## Backtests

```bash
.venv/bin/python -m backtest.run                    # main report -> reports/report.md
.venv/bin/python -m backtest.bhav download          # NSE archive incl. delisted stocks (~4,200 files, ~30 min)
.venv/bin/python -m backtest.bhav build             # survivorship-free price panel
.venv/bin/python -m backtest.survivorship           # honest test + capital sizes -> reports/survivorship.md
.venv/bin/python -m backtest.improve round1         # strategy-variant search
```

The survivorship test needs about 4 GB RAM, so run it on a PC rather than a small VM.

---

## Credentials and safety

- **Paper trading needs no credentials.** Upstox historical, intraday and holiday data are public endpoints.
- `.env` (Upstox keys/token) is in `.gitignore`. **Never commit it.** The code doesn't send the token anywhere today.
- No code in this repository places orders.
- For future live trading, Upstox's order APIs only accept calls from the **static IP** registered on your Upstox account. A cloud VM with a fixed IP solves that. The live version should also check its holdings against your real Upstox holdings before sending orders.

## Known limitations

- Stops are checked on daily closes, not intraday, so a stock can gap well below its stop.
- Paper fills assume the official open price plus 0.1% slippage; real fills on less liquid stocks can be worse.
- The Nifty 200 list (`data/nifty200.csv`) should be refreshed every 6 months, when NSE reshuffles the index.
- The honest backtest approximates past Nifty 200 lists by traded value, and results are sensitive to the exact universe size.
