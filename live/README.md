# Live trading

Same strategy as paper trading. The paper account makes the decisions; the live part copies
them into your real Upstox account, sized for **your** account.

```
EVENING ~6:40 pm IST   plan          size tomorrow's orders for your account
                       execute --amo place the STOCK orders as After-Market Orders (AMO)
MORNING ~9:02 am IST   execute       place ETF orders (gold/cash fund can't be AMO) + any that failed
AFTER OPEN ~9:30 am    execute       retry buys that waited for that morning's sell money
                       reconcile     read back what actually filled, at what price
```

Most days, everything goes in the evening as AMOs. The two morning runs only matter for ETF
orders and for buys that need that morning's sells to free the cash.

## Safety model

- **Nothing real is sent until you switch it on.** Every run is a *dry run* — it prints
  exactly what it would send and sends nothing — until your `.env` file contains the line:

  ```
  LIVE_TRADING=yes
  ```

  That one line is the only on/off switch. Remove it (or change `yes` to `no`) to go back to
  dry runs.
- **It sizes from your real account.** Orders are scaled by *your Upstox account value ÷ the
  paper account value*, and sells use the shares you actually hold at Upstox.
- **It refuses rather than guesses.** It won't send real orders if the paper evening run
  hasn't finished today, if your Upstox account couldn't be read when planning, or if the
  token is invalid.
- **No duplicates.** Each order is sent at most once per day, however many times the runs fire.
- **Stop-loss sells are never held back.** If cash is short, only buys are trimmed or skipped.

Run in dry-run mode for at least a couple of weeks and compare with the paper account
before adding `LIVE_TRADING=yes`.

## Prerequisites

1. **Static IP.** Upstox only accepts account and order calls from the static IP set in your
   Upstox API settings — otherwise you get `UDAPI1221`. Run the live tasks on that machine.
   (Prices are public, which is why paper trading works anywhere.)
2. **Upstox token.** Tokens **expire every day at ~3:30 am IST**. Put a fresh
   `UPSTOX_ACCESS_TOKEN` in `.env` **once every trading day before 9:00 am** — that one token
   covers that morning's runs *and* that evening's run. If you refresh later in the day, the
   morning runs refuse to send (harmless: the stock orders already went in as AMOs the
   evening before), and the evening run still works.
3. **A funded account**; stocks are bought as delivery (CNC).

## Set up the scheduled runs (simple steps)

Do this **on the whitelisted static-IP machine**, in PowerShell. Times below are for a
**UTC** server (check with `Get-TimeZone | Select Id`). The paper evening task
(`SwingBotPaper`) must already be set up — the live evening run reads its decision.

**1. Evening run** — plans and places tomorrow's stock orders (13:10 UTC = 6:40 pm India):

```powershell
schtasks /Create /TN SwingBotLiveEvening /SC WEEKLY /D MON,TUE,WED,THU,FRI /ST 13:10 /RU SYSTEM /F /TR "powershell -NoProfile -ExecutionPolicy Bypass -File C:\swing-trading-bot\run_live_eod.ps1"
```

**2. Morning run** — ETF orders and retries, in the pre-open (03:32 UTC = 9:02 am India):

```powershell
schtasks /Create /TN SwingBotLiveOpen /SC WEEKLY /D MON,TUE,WED,THU,FRI /ST 03:32 /RU SYSTEM /F /TR "powershell -NoProfile -ExecutionPolicy Bypass -File C:\swing-trading-bot\run_live_open.ps1"
```

**3. After-open run** — retries and fill check (04:00 UTC = 9:30 am India):

```powershell
schtasks /Create /TN SwingBotLiveAfterOpen /SC WEEKLY /D MON,TUE,WED,THU,FRI /ST 04:00 /RU SYSTEM /F /TR "powershell -NoProfile -ExecutionPolicy Bypass -File C:\swing-trading-bot\run_live_after_open.ps1"
```

On an **India Standard Time** server use `18:40`, `09:02` and `09:30` instead.

If you set up an earlier version with a task named `SwingBotLivePlan`, remove it — the
evening run above replaces it:

```powershell
schtasks /Delete /TN SwingBotLivePlan /F
```

## Check on it

```powershell
Get-Content C:\swing-trading-bot\live\logs\$(Get-Date -Format yyyy-MM-dd).log
```

Or by hand, from `C:\swing-trading-bot`:

```powershell
.venv\Scripts\python -m live.run check
```

shows whether the token works, your cash and your holdings.

## Files

- `live/orders/<date>.json` — the sized order plan for that day's open.
- `live/fills/<date>.json` — real orders sent, and what filled (`reconcile`).
- `live/fills/<date>.dryrun.json` — what dry runs *would* have sent.
- `live/logs/<date>.log` — the scheduled runs' output.

## Known limits

- Upstox doesn't document whether a holding's `quantity` already includes shares bought the
  day before (`t1_quantity`); the bot uses the larger of the two, which is right for how this
  strategy buys. Check `reconcile` after the first live sells.
- Live and paper positions can drift a little (fills differ from the paper open price); the
  bot doesn't top up or trim a holding just to match paper exactly.
- Automatic daily token refresh isn't included (it needs your TOTP/2FA).
