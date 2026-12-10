# Swing Trading Bot (Paper Trading)

This bot picks strong Indian stocks once a week and **practises trading them with pretend money**.
It **never places real orders** and never touches your real money.

---

## What the bot does

- **Every Friday evening** it picks the strongest stocks from the top 200 companies in India.
- **On Monday morning** it pretends to buy them at the opening price.
- **Every evening** it checks the prices. If a stock falls too much, it pretends to sell it the next morning.
- If the market as a whole is weak, it **doesn't buy** new stocks and keeps the money safe (in cash or gold).

It runs once a day for about 1 minute, then stops until the next day.

---

## Setup on a Windows server (one time)

Open **PowerShell** on the server and run these commands **one by one**.

### Step 1: Download the bot

```powershell
cd C:\
git clone https://github.com/98aj/swing-trading-bot.git
cd C:\swing-trading-bot
```

### Step 2: Prepare Python (you need Python 3.12)

```powershell
py -3.12 -m venv .venv
```

```powershell
.venv\Scripts\python -m pip install -r requirements.txt
```

### Step 3: Download stock prices (takes about 15 minutes, only once)

```powershell
.venv\Scripts\python -m backtest.data
```

If you see `note: ... using the bundled copy`, that's normal. Just let it finish.

### Step 4: Start your practice account

For **₹50,000 with 6 stocks**:

```powershell
.venv\Scripts\python -m paper.trader init --capital 50000 --positions 6 --force
```

For **₹1,00,000 with 8 stocks**, use this instead:

```powershell
.venv\Scripts\python -m paper.trader init --capital 100000 --positions 8 --force
```

> ⚠️ This command starts a **brand-new** account. Running it again deletes the old one.

### Step 5: Make it run automatically every weekday

The bot should run at **6:30 pm India time**. Check your server's time zone first:

```powershell
Get-TimeZone | Select Id
```

**If it says `UTC`**, use 13:00:

```powershell
schtasks /Create /TN SwingBotPaper /SC WEEKLY /D MON,TUE,WED,THU,FRI /ST 13:00 /RU SYSTEM /F /TR "powershell -NoProfile -ExecutionPolicy Bypass -File C:\swing-trading-bot\run_paper_daily.ps1"
```

**If it says `India Standard Time`**, use 18:30 instead of 13:00 in the same command.
**If it says `Eastern Standard Time`** (USA), use 08:00.

> Don't change the server's time zone. Other programs (like MT5) may depend on it.

### Step 6: Check it works

Run it once now:

```powershell
schtasks /Run /TN SwingBotPaper
```

Wait 1 minute, then:

```powershell
schtasks /Query /TN SwingBotPaper /V /FO LIST | findstr /C:"Next Run Time" /C:"Last Result"
```

- **Last Result: 0** means it worked ✅
- **Last Result: 267011** means it hasn't run yet. Wait a minute and check again.
- **Next Run Time** shows when it runs next.

**That's it! Setup is done.** The bot now runs by itself every weekday.

### Step 7 (optional): add the morning run, so paper matches live timing

The task above is the **evening "decide" leg** — it marks the close and queues the next
orders. By default it also fills those orders itself (using the recorded open), so your
numbers are correct with just that one task.

To make paper rehearse **live** trading exactly (decide in the evening, *execute at the
open* the next morning), add a second task for the **morning "execute" leg**. On a **UTC**
server it runs at **03:50** (= 9:20 am India time):

```powershell
schtasks /Create /TN SwingBotPaperOpen /SC WEEKLY /D MON,TUE,WED,THU,FRI /ST 03:50 /RU SYSTEM /F /TR "powershell -NoProfile -ExecutionPolicy Bypass -File C:\swing-trading-bot\run_paper_open.ps1"
```

(India Standard Time: use `09:20`. Eastern US: `22:50` the night before.) If this run is
ever missed, the evening leg still fills the orders — so nothing breaks.

### Already running the bot? Update it like this

If the bot is **already set up** on your server and you just want the newest version,
do this. It's only two steps, and your practice account is **not** touched.

**1. Get the newest version** (always do this one):

```powershell
cd C:\swing-trading-bot
git pull
```

That's all that's needed. Your existing evening task keeps working exactly as before.

**2. (Optional) Turn on the morning run** — only if you want the bot to *buy in the
morning*, like real trading. On a **UTC** server:

```powershell
schtasks /Create /TN SwingBotPaperOpen /SC WEEKLY /D MON,TUE,WED,THU,FRI /ST 03:50 /RU SYSTEM /F /TR "powershell -NoProfile -ExecutionPolicy Bypass -File C:\swing-trading-bot\run_paper_open.ps1"
```

(India Standard Time: use `09:20`. Eastern US: `22:50`.) **Don't** delete or change your
old evening task — it stays, and it's the safety net if the morning run is ever missed.

### Going live (real orders)

When you're ready to trade real money, see [`live/README.md`](live/README.md). It copies the
paper account's decisions into your Upstox account each evening (as after-market orders that
fill at the next open), sized for your account. It runs as a **dry run** (prints what it
would send, sends nothing) until you add the line `LIVE_TRADING=yes` to your `.env` file,
and it needs the whitelisted **static IP** and a **daily-refreshed Upstox token**.

---

## Daily use

### See your account

```powershell
Get-Content C:\swing-trading-bot\paper_trading\status.md
```

This shows:
- how much your account is worth, and its profit or loss,
- which stocks you hold, and the price at which each will be sold if it falls,
- what the bot will buy or sell next,
- whether the market is good for buying (**RISK-ON**) or not (**RISK-OFF**).

### See the full history

```powershell
Get-Content C:\swing-trading-bot\paper_trading\journal.md
```

### When should I look?

- **Saturday:** to see which stocks were picked on Friday.
- **Monday evening:** to see them bought.
- Otherwise, **once or twice a week** is enough.

---

## Good to know

- **No buys in the first few days?** That's normal. The bot only picks stocks on **Fridays**, so new accounts wait until then.
- **Number of stocks stays fixed.** As the account grows, each stock gets more money, but the count (6 or 8) stays the same.
- **Server turned off?** No problem. Next time it runs, it catches up on the missed days by itself.
- **Expect ups and downs.** In past tests the strategy made about **16% a year with ₹50,000** and **19% a year with ₹1,00,000**, but some periods fell by **35–40%** before recovering. Practise for at least **2–3 months** before thinking about real money.
- **Cash earns nothing.** Money waiting between trades earns no interest, just like in a real Upstox account.
- **Run the bot on one computer only.** If it runs on both your PC and the server, you'll have two separate accounts.

---

## Get the latest version of the bot

```powershell
cd C:\swing-trading-bot
git pull
```

Your practice account is not affected.

---

## Something not working?

| Problem | What to do |
|---|---|
| `py is not recognized` | Use your Python's full path instead of `py -3.12`, e.g. `C:\Python312\python.exe -m venv .venv` |
| `No module named backtest` | You're in the wrong folder. Run `cd C:\swing-trading-bot` first |
| Last Result is not 0 | Look at today's log: `Get-Content C:\swing-trading-bot\paper_trading\logs\<today's date>.log` |
| Account shows old date | Run it by hand: `.venv\Scripts\python -m paper.trader daily` |

---

More details (how the strategy works, test results, Linux setup): see [docs/technical.md](docs/technical.md).
