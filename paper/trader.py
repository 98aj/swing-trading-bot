"""Paper trading for the v3.1 momentum swing strategy (v3 + daily stop check). No real orders are ever sent.

It drives the same `Simulator` the backtest uses, one trading day at a time, and
saves its state between runs, so paper results follow exactly the backtested rules:
signals at the week's last close, simulated fills at the next day's official open.

Two-run cadence (mirrors live trading: decide in the evening, execute at the open)
  init  --capital 100000 [--positions 8] [--force]   start a new paper account
  open                                               MORNING (~9:20 IST): execute queued orders at the open
  daily                                              EVENING (after 4 pm IST): mark the close, decide next orders
  status                                             rewrite reports without fetching data

Schedule `open` ~9:20 IST and `daily` after ~4 pm IST on every trading day. Missed days
are caught up automatically, and if `open` is skipped, `daily` fills at the open itself
(single-run fallback), so results never depend on both runs firing.
Outputs go to paper_trading/: status.md (read this), journal.md, trades.csv, equity.csv, state.json.
"""
from __future__ import annotations

import argparse
import json
import sys
from dataclasses import replace
from pathlib import Path

import pandas as pd

from backtest.data import (CANDLES, nse_holidays, next_trading_day, now_ist, update,
                           update_intraday, is_trading_day)
from backtest.engine import Params, Simulator, load_panel, stats

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "paper_trading"
STATE = OUT / "state.json"


def _next_day(sim: Simulator, dates: pd.DatetimeIndex, i: int, holidays) -> pd.Timestamp:
    if i + 1 < len(dates):
        return dates[i + 1]
    return pd.Timestamp(next_trading_day(dates[i].date(), holidays))


def save(sim: Simulator):
    OUT.mkdir(exist_ok=True)
    tmp = STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps(sim.to_state(), default=str, indent=1), encoding="utf-8")
    tmp.replace(STATE)   # atomic: a crash never leaves a half-written state


def load(panel) -> Simulator:
    if not STATE.exists():
        sys.exit("No paper account yet. Run:  python -m paper.trader init --capital 100000")
    return Simulator.from_state(json.loads(STATE.read_text(encoding="utf-8")), panel)


def journal(lines: list[str]):
    OUT.mkdir(exist_ok=True)
    with open(OUT / "journal.md", "a", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


# ---------------------------------------------------------------- commands
def cmd_init(a):
    if STATE.exists() and not a.force:
        sys.exit(f"{STATE} already exists. Use --force to wipe it and start over.")
    panel = load_panel()
    holidays = nse_holidays()
    idx = panel["close"]["NIFTY50"].dropna().index
    d = idx[-1] if not a.as_of else idx[idx <= pd.Timestamp(a.as_of)][-1]
    n = a.positions
    p = replace(Params(), capital=a.capital, top_n=n, exit_rank=2 * n, start=str(d.date()))
    sim = Simulator(p, panel)
    later = idx[idx > d]
    nxt = later[0] if len(later) else pd.Timestamp(next_trading_day(d.date(), holidays))
    sim.step(d, nxt)
    for f in ("journal.md", "trades.csv", "equity.csv"):
        (OUT / f).unlink(missing_ok=True)
    save(sim)
    journal([f"# Paper trading journal", "",
             f"## {d.date()} — account opened with ₹{a.capital:,.0f}, {n} positions (v3.1 rules)",
             *(f"- {x}" for x in describe_pending(sim)), ""])
    write_reports(sim, panel)
    print(f"Paper account created from {d.date()} close. Orders queued for {nxt.date()} open.")
    print((OUT / "status.md").read_text(encoding="utf-8"))


def _journal_step(sim):
    """Append and print one full day's journal entry (fills, exits, next signals)."""
    eq = sim.equity[-1][1]
    lines = [f"## {sim.last_date.date()} — equity ₹{eq:,.0f}"]
    lines += [f"- {x}" for x in sim.log]
    pend = describe_pending(sim)
    if pend:
        lines += ["- Signals for next open:"] + [f"  - {x}" for x in pend]
    journal(lines + [""])
    print("\n".join(lines))


def cmd_open(a):
    """MORNING leg: execute the orders queued last evening at today's real open.
    Run in the NSE pre-open/open window (~9:20 IST). This mirrors how live trading
    places its orders at the open; here the fills are simulated at the opening price."""
    OUT.mkdir(exist_ok=True)
    if not STATE.exists():
        sys.exit("No paper account yet. Run:  python -m paper.trader init --capital 100000")
    pre = json.loads(STATE.read_text(encoding="utf-8"))
    holidays = nse_holidays()
    today = now_ist().date()
    if not is_trading_day(today, holidays):
        print(f"{today} is not a trading day; nothing to execute.")
        return
    if pre.get("open_done") == str(today):
        print(f"Open leg already executed today ({today}). Nothing to do.")
        return
    syms = ({s for s, _ in pre.get("pending_buy", [])}
            | set(pre.get("pending_sell", {})) | set(pre.get("pos", {})))
    if not syms:
        print("No orders queued for today's open; nothing to execute.")
        return
    if not a.no_update:
        print("Fetching today's opening prices from Upstox ...", flush=True)
        problems = update_intraday(tuple(sorted(syms)))
        if problems:
            print("Data problems:", *problems, sep="\n  ")
    panel = load_panel()
    sim = load(panel)
    dates = sim.C.index
    td = pd.Timestamp(today)
    if td not in dates:
        print(f"Today's ({today}) open is not available yet; run again after ~9:20 IST.")
        return
    # catch up any fully-complete days missed before today (run both legs, like the backtest)
    for d in dates[(dates > sim.last_date) & (dates < td)]:
        k = dates.get_loc(d)
        sim.step(d, _next_day(sim, dates, k, holidays))
        _journal_step(sim)
    # today's execution leg only; the close leg runs this evening via `daily`
    sim.step_open(td)
    sim.open_done = str(today)
    save(sim)
    lines = [f"## {today} (open) — executed queued orders at the open"]
    lines += [f"- {x}" for x in sim.log] if sim.log else ["- (no fills)"]
    journal(lines + [""])
    print("\n".join(lines))
    write_reports(sim, panel)
    print(f"\nReports written to {OUT}")


def cmd_daily(a):
    """EVENING leg: mark today's close, run stops, and decide tomorrow's orders.
    Run after ~4 pm IST. If the morning `open` leg already ran today, this just closes
    the day; if it didn't (single-run mode), this fills at the open and closes in one go.
    Missed days are always caught up."""
    OUT.mkdir(exist_ok=True)
    pre = json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else None
    if pre is None:
        sys.exit("No paper account yet. Run:  python -m paper.trader init --capital 100000")
    if not a.no_update:
        print("Updating market data from Upstox ...", flush=True)
        problems = update(extra=tuple(pre["pos"]) + tuple(s for s, _ in pre["pending_buy"]))
        if problems:
            print("Data problems:", *problems, sep="\n  ")
    panel = load_panel()
    sim = load(panel)
    holidays = nse_holidays()
    dates = sim.C.index

    # 1) if this morning's open leg ran, close that same day now (MTM + next signals)
    od = sim.open_done
    if od:
        td = pd.Timestamp(od)
        if td in dates and (sim.last_date is None or td > sim.last_date):
            k = dates.get_loc(td)
            sim.step_close(td, _next_day(sim, dates, k, holidays))
            sim.open_done = None
            _journal_step(sim)
        else:
            print(f"Open leg from {od} can't be closed yet (final candle missing); will retry next run.")

    # 2) catch up any remaining complete days (covers a missed morning or evening run;
    #    these run both legs at once, exactly like the backtest)
    new = dates[dates > sim.last_date]
    if len(new) == 0 and not od:
        print(f"No new trading day since {sim.last_date.date()}.")
    for d in new:
        k = dates.get_loc(d)
        sim.step(d, _next_day(sim, dates, k, holidays))
        _journal_step(sim)
    save(sim)
    write_reports(sim, panel)
    warn_stale(sim)
    print(f"\nReports written to {OUT}")


def cmd_status(a):
    panel = load_panel()
    sim = load(panel)
    write_reports(sim, panel)
    print((OUT / "status.md").read_text(encoding="utf-8"))


# ---------------------------------------------------------------- reporting
def describe_pending(sim: Simulator) -> list[str]:
    out = []
    for s, why in sim.pending_sell.items():
        if s in sim.pos:
            out.append(f"SELL all {sim.pos[s].qty} {s} ({why})")
    for s, alloc in sim.pending_buy:
        px = sim.last_px.get(s) or float(sim.C[s].dropna().iloc[-1])
        out.append(f"BUY {s} ~₹{alloc:,.0f} (≈{int(alloc // (px * 1.0023))} sh @ last close {px:,.2f})")
    if sim.sleeve_target is not None:
        sym, val = sim.sleeve_target
        if sym and val > 0:
            out.append(f"PARK idle cash in {sym}: target ₹{val:,.0f}")
        elif any(s in sim.pos for s in sim.sleeves):
            out.append("EXIT parking ETF (back to cash / stocks)")
    return out


def warn_stale(sim: Simulator):
    now = now_ist()
    today = now.date()
    if is_trading_day(today) and (now.hour, now.minute) >= (16, 0) and sim.last_date.date() < today:
        print(f"WARNING: today's candle ({today}) is not available yet; run `daily` again later.")


def write_reports(sim: Simulator, panel):
    OUT.mkdir(exist_ok=True)
    p, C = sim.p, sim.C
    d = sim.last_date
    eq = pd.Series(dict(sim.equity))
    cur = eq.iloc[-1]
    start = eq.index[0]
    nifty = C["NIFTY50"].loc[start:d].dropna()
    n_ret = nifty.iloc[-1] / nifty.iloc[0] - 1
    days = (d - start).days
    breadth = float(sim.breadth.get(d, float("nan")))
    risk_on = bool(sim.reg.get(d, True))
    nxt = next_trading_day(d.date(), nse_holidays())

    L = [f"# Paper trading status — {d.date()}",
         "",
         f"Strategy **{'v3.1' if p.stop_check == 'daily' else 'v3'}** · {p.top_n} positions · capital ₹{p.capital:,.0f} · started {start.date()} "
         f"({days} days) · **paper only, no real orders**",
         "",
         "| Equity | Return | Nifty 50 same period | Cash | Max drawdown |",
         "|---|---|---|---|---|",
         f"| ₹{cur:,.0f} | {cur / p.capital - 1:+.2%} | {n_ret:+.2%} | ₹{sim.cash:,.0f} | "
         f"{(eq / eq.cummax() - 1).min():.2%} |",
         "",
         f"Market regime: **{'RISK-ON' if risk_on else 'RISK-OFF (no new stock buys)'}** — "
         f"{breadth:.0%} of Nifty 200 stocks above their 200-DMA (threshold {p.breadth_min:.0%}).",
         ""]

    L += ["## Holdings", ""]
    if sim.pos:
        L += ["| Symbol | Qty | Avg cost | Last | Value | P&L | Stop (close below) | Since |",
              "|---|---|---|---|---|---|---|---|"]
        for s, ps in sorted(sim.pos.items()):
            last = sim.last_px.get(s, ps.entry_px)
            val = ps.qty * last
            pnl = val - ps.cost_basis
            a = sim.ATR.at[d, s] if s in sim.ATR.columns else float("nan")
            stop = ps.trail_high - p.atr_mult * a if s in sim.slot_syms and pd.notna(a) else None
            L.append(f"| {s} | {ps.qty} | {ps.cost_basis / ps.qty:,.2f} | {last:,.2f} | ₹{val:,.0f} | "
                     f"₹{pnl:,.0f} ({pnl / ps.cost_basis:+.1%}) | {f'{stop:,.2f}' if stop else '—'} | "
                     f"{ps.entry_date.date()} |")
    else:
        L.append("_No positions — all cash._")
    L += ["", f"## Orders for next open ({nxt})", ""]
    pend = describe_pending(sim)
    L += [f"- {x}" for x in pend] if pend else ["_None. New signals are generated at each week's last close._"]
    when = "every day's close" if p.stop_check == "daily" else "the week's last close"
    L += ["", f"Stops are checked on {when} (not intraday); a stop-out sells at the next open.", ""]

    if len(sim.last_rank):
        L += ["## Top 10 ranked stocks (latest weekly signal)", "",
              "| # | Symbol | Score | Close | Held |", "|---|---|---|---|---|"]
        for k, (s, v) in enumerate(sim.last_rank.head(10).items(), 1):
            L.append(f"| {k} | {s} | {v:.2f} | {C.at[d, s]:,.2f} | {'✓' if s in sim.pos else ''} |")
        L.append("")

    tr = pd.DataFrame(sim.trades)
    if len(tr):
        tr.to_csv(OUT / "trades.csv", index=False)
        wins = (tr.pnl > 0).mean()
        L += ["## Closed trades", "",
              f"{len(tr)} trades · win rate {wins:.0%} · realised P&L ₹{tr.pnl.sum():,.0f} · "
              f"costs so far ₹{sim.costs:,.0f}", "",
              "| Symbol | Entry | Exit | Return | P&L | Reason |", "|---|---|---|---|---|---|"]
        for _, t in tr.tail(10).iloc[::-1].iterrows():
            L.append(f"| {t.symbol} | {t.entry_date} | {t.exit_date} | {t.ret:+.1%} | ₹{t.pnl:,.0f} | {t.reason} |")
        L.append("")
    eq.rename("equity").to_csv(OUT / "equity.csv", index_label="date")
    (OUT / "status.md").write_text("\n".join(L), encoding="utf-8")


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    i = sub.add_parser("init")
    i.add_argument("--capital", type=float, default=100_000)
    i.add_argument("--positions", type=int, default=8)
    i.add_argument("--force", action="store_true")
    i.add_argument("--as-of", help="start from an earlier close (backfill / testing); "
                                   "the next `daily` replays every day since")
    op = sub.add_parser("open", help="morning leg: execute queued orders at the open (~9:20 IST)")
    op.add_argument("--no-update", action="store_true", help="skip the intraday open-price fetch")
    dl = sub.add_parser("daily", help="evening leg: mark the close, decide next orders (after 4 pm IST)")
    dl.add_argument("--no-update", action="store_true", help="skip the Upstox data refresh")
    sub.add_parser("status")
    a = ap.parse_args()
    {"init": cmd_init, "open": cmd_open, "daily": cmd_daily, "status": cmd_status}[a.cmd](a)


if __name__ == "__main__":
    main()
