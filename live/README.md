# Live trading

Same strategy and the same two-leg daily cadence as paper trading — the only difference
is that the morning leg sends **real orders** to Upstox instead of simulating fills.

```
EVENING (after 4 pm IST)   paper: python -m paper.trader daily   decide next orders
                           live:  python -m live.run plan        snapshot them to a plan file
MORNING (pre-open ~9:02)   live:  python -m live.run execute --live   place orders at the open
```

The strategy decision lives in one place — `paper_trading/state.json`, produced by the
paper evening leg. `live.run plan` reads it and writes a concrete, sized order plan to
`live/orders/<next-trading-day>.json`. `live.run execute` places that plan at the open.

## Safety model

- **Dry run by default.** `execute` prints exactly what it would send and sends nothing.
  It sends real orders **only** with `--live`. `run_live_open.ps1` ships in dry-run mode;
  you add `--live` to it yourself once you trust it.
- **Guards before sending:** valid token check, funds check (aborts if buy notional >
  available funds), and sells are placed before buys to free cash.
- Validate for several sessions in dry run and compare the plan against the paper account
  before enabling `--live`.

## Prerequisites (the operational gotchas)

1. **Static IP.** Upstox permits authenticated calls (funds, positions, order placement)
   **only from the static IP configured in your Upstox account** — otherwise you get
   `UDAPI1221`. Run the live legs on the whitelisted machine, and make sure that machine's
   public IP matches the one set in your Upstox API settings. (Market data is public and
   needs no static IP — that is why paper works anywhere.)
2. **Daily token.** Upstox access tokens **expire every day at ~03:30 IST.** A fresh
   `UPSTOX_ACCESS_TOKEN` must be in `.env` before the 9:02 morning run. The OAuth login
   returns it (API key/secret/redirect are already in `.env`); automating it needs your
   2FA/TOTP. Until that is set up, refresh the token manually each morning.
3. **Funded account**, and the symbols tradable as delivery (product `D` / CNC).

## Check it's ready

```
python -m live.run check     # token valid today? funds? positions?
```

## Set up the two daily runs (simple steps)

Run these **on the whitelisted static-IP machine**, in PowerShell. They are **safe to add
now**: the morning run ships in dry-run mode — it prints what it *would* do and sends **no
real orders** until you add `--live` yourself (see "Going live for real" below).

**Step A — evening run** (decides tomorrow's orders). On a **UTC** server, run it at
**13:10** — a few minutes *after* the paper evening task, because it reads that task's
decision:

```powershell
schtasks /Create /TN SwingBotLivePlan /SC WEEKLY /D MON,TUE,WED,THU,FRI /ST 13:10 /RU SYSTEM /F /TR "powershell -NoProfile -ExecutionPolicy Bypass -File C:\swing-trading-bot\run_live_eod.ps1"
```

**Step B — morning run** (places the orders at the open). On a **UTC** server, run it at
**03:32** (= 9:02 am India time, during the pre-open window):

```powershell
schtasks /Create /TN SwingBotLiveOpen /SC WEEKLY /D MON,TUE,WED,THU,FRI /ST 03:32 /RU SYSTEM /F /TR "powershell -NoProfile -ExecutionPolicy Bypass -File C:\swing-trading-bot\run_live_open.ps1"
```

(India Standard Time: use `18:40` for the evening run and `09:02` for the morning run.)

**Going live for real.** Both tasks run in dry-run first. Watch them for several days and
compare against your paper account. When you fully trust it, open
`C:\swing-trading-bot\run_live_open.ps1`, add `--live` to the `execute` line, and save. Only
then does the morning run place real orders. Remember: a fresh Upstox token must be in
`.env` each morning **before** the 03:32 run (see Prerequisites above).

## Timing — why the morning leg is earlier than paper

Paper's `open` runs ~9:20 IST: it just reads the opening print after it happens. Live must
place orders **during the pre-open session (9:00–9:08 IST)** so they join the opening
auction and fill at the open — hence ~9:02. A run after 9:15 has missed the open.

## Files

- `live/broker.py` — Upstox REST client (reads always real; `place_order` gated by dry-run).
- `live/run.py` — `plan` / `execute` / `check`.
- `live/orders/<date>.json` — the order plan for that day's open (git-ignored).
- `live/fills/<date>.json` — what was sent and the fills read back (git-ignored).

## Not yet included (do before trusting real money)

- Sizing uses live capital / `top_n` from a reference close; actual fills at the open can
  differ, so per-position notional drifts slightly. For tight control, reconcile against
  real broker holdings and adjust.
- No partial-fill / rejection retry logic beyond reading status back.
- Automated daily token refresh (needs your TOTP).
