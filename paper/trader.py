"""Paper trading for the v3.1 momentum swing strategy (v3 + daily stop check). No real orders are ever sent.

It drives the same `Simulator` the backtest uses, one trading day at a time, and
saves its state between runs, so paper results follow exactly the backtested rules:
signals at the week's last close, simulated fills at the next day's official open.

Commands
  init  --capital 100000 [--positions 8] [--force]   start a new paper account
  daily                                              update data, process new days, write reports
  status                                             rewrite reports without fetching data

Run `daily` once every trading day after ~4 pm IST (missed days are caught up automatically).
Outputs go to paper_trading/: status.md (read this), journal.md, trades.csv, equity.csv, state.json.
"""
from __future__ import annotations

import argparse
import json
import sys
from dataclasses import replace
from pathlib import Path

import pandas as pd

from backtest.data import CANDLES, nse_holidays, next_trading_day, now_ist, update, is_trading_day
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


def cmd_daily(a):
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
    new = dates[dates > sim.last_date]
    if len(new) == 0:
        print(f"No new trading day since {sim.last_date.date()}.")
    for i, d in enumerate(new):
        k = dates.get_loc(d)
        sim.step(d, _next_day(sim, dates, k, holidays))
        eq = sim.equity[-1][1]
        lines = [f"## {d.date()} — equity ₹{eq:,.0f}"]
        lines += [f"- {x}" for x in sim.log]
        pend = describe_pending(sim)
        if pend:
            lines += ["- Signals for next open:"] + [f"  - {x}" for x in pend]
        journal(lines + [""])
        print("\n".join(lines))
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
    dl = sub.add_parser("daily")
    dl.add_argument("--no-update", action="store_true", help="skip the Upstox data refresh")
    sub.add_parser("status")
    a = ap.parse_args()
    {"init": cmd_init, "daily": cmd_daily, "status": cmd_status}[a.cmd](a)


if __name__ == "__main__":
    main()
