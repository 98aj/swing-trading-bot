"""Run the momentum swing backtest and write reports/.

Usage:  .venv/Scripts/python -m backtest.run [--capital 1000000] [--no-sweep]
"""
from __future__ import annotations

import argparse
from dataclasses import replace
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd

from .data import ETFS, INDICES
from .engine import Params, load_panel, run, stats, yearly

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "reports"


def pct(x):
    return f"{x * 100:,.1f}%"


def fmt_stats(name: str, s: dict) -> str:
    return (f"| {name} | {pct(s['CAGR'])} | {pct(s['Vol'])} | {s['Sharpe']:.2f} | "
            f"{pct(s['MaxDD'])} | {s['Calmar']:.2f} | {s['LongestDD_days']} |")


def ew_universe(panel, start, end, capital) -> pd.Series:
    """Equal-weight, daily-rebalanced buy & hold of the *current* constituents (same universe)."""
    C = panel["close"]
    members = set(pd.read_csv(ROOT / "data" / "nifty200.csv").Symbol)
    stocks = [s for s in C.columns if s in members]
    r = C[stocks].loc[start:end].pct_change(fill_method=None).clip(-0.5, 1.0)
    return (1 + r.mean(axis=1).fillna(0)).cumprod() * capital


def survivorship_gap(panel, start, end) -> float:
    """CAGR of equal-weight monthly-rebalanced *current* constituents minus Nifty 200 index.
    The gap is a rough upper bound on how much survivorship bias flatters results."""
    C = panel["close"]
    members = set(pd.read_csv(ROOT / "data" / "nifty200.csv").Symbol)
    stocks = [s for s in C.columns if s in members]
    m = C[stocks].loc[start:end].resample("ME").last()
    ew = (1 + m.pct_change(fill_method=None).mean(axis=1).fillna(0)).cumprod()
    idx = C["NIFTY200"].loc[start:end].resample("ME").last()
    return stats(ew)["CAGR"] - stats(idx)["CAGR"]


def main():
    import sys
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--capital", type=float, default=100_000)
    ap.add_argument("--no-sweep", action="store_true")
    a = ap.parse_args()
    OUT.mkdir(exist_ok=True)

    panel = load_panel()
    base = Params(capital=a.capital)
    res = run(base, panel)
    pre = run(replace(base, tax=False), panel)
    eq = res["equity"]
    start, end = eq.index[0], eq.index[-1]

    C = panel["close"]
    bench = {k: C[k].loc[start:end].dropna() for k in ("NIFTY50", "NIFTY200", "NIFTY500")}
    bench = {k: v / v.iloc[0] * base.capital for k, v in bench.items()}

    lines = [f"# Momentum swing backtest — NSE stocks + ETFs",
             f"Period **{start.date()} → {end.date()}**, starting capital ₹{base.capital:,.0f}. "
             "Signals weekly (Friday close), fills next open, delivery (CNC).", "",
             "| Strategy | CAGR | Vol | Sharpe (rf 6%) | Max DD | Calmar | Longest DD (days) |",
             "|---|---|---|---|---|---|---|",
             fmt_stats("**Momentum (after costs & tax)**", stats(eq)),
             fmt_stats("Momentum (after costs, pre-tax)", stats(pre["equity"]))]
    ew = ew_universe(panel, start, end, base.capital)
    lines.append(fmt_stats("Same universe, equal-weight buy & hold (no costs)", stats(ew)))
    for k, v in bench.items():
        lines.append(fmt_stats(f"{k} index (price, no dividends)", stats(v)))

    s = stats(eq)
    t = res["trades"]
    stock_t = t[~t.symbol.isin(ETFS)] if len(t) else t
    lines += ["", f"Final value: **₹{s['Final']:,.0f}** (pre-tax ₹{stats(pre['equity'])['Final']:,.0f}). "
              f"Total trading costs ₹{res['costs']:,.0f}; total tax ₹{sum(x for _, x in res['taxes']):,.0f}.",
              f"Average time invested in stocks/gold: {pct(res['exposure'].mean())}.", ""]
    if len(stock_t):
        win = stock_t[stock_t.pnl > 0]; loss = stock_t[stock_t.pnl <= 0]
        yrs = (end - start).days / 365.25
        lines += ["## Trades (stocks)",
                  f"- {len(stock_t)} round trips (~{len(stock_t) / yrs:.0f}/year), win rate {pct(len(win) / len(stock_t))}",
                  f"- Avg win {pct(win.ret.mean())}, avg loss {pct(loss.ret.mean())}, "
                  f"payoff {abs(win.ret.mean() / loss.ret.mean()):.2f}x",
                  f"- Median holding {stock_t.days.median():.0f} days; exits by reason: "
                  + ", ".join(f"{k} {v}" for k, v in stock_t.reason.value_counts().items()),
                  f"- Best: {stock_t.loc[stock_t.ret.idxmax(), 'symbol']} {pct(stock_t.ret.max())}; "
                  f"worst: {stock_t.loc[stock_t.ret.idxmin(), 'symbol']} {pct(stock_t.ret.min())}", ""]

    yr = pd.DataFrame({"Momentum": yearly(eq), "NIFTY50": yearly(bench["NIFTY50"]),
                       "NIFTY200": yearly(bench["NIFTY200"])})
    lines += ["## Calendar-year returns", "", "| Year | Momentum | Nifty 50 | Nifty 200 |", "|---|---|---|---|"]
    lines += [f"| {d.year} | {pct(r.Momentum)} | {pct(r.NIFTY50)} | {pct(r.NIFTY200)} |" for d, r in yr.iterrows()]

    gap = survivorship_gap(panel, start, end)
    lines += ["", "## Bias check",
              f"Equal-weight *current* Nifty 200 constituents beat the actual Nifty 200 index by "
              f"**{pct(gap)} CAGR** over the same period. Part of that is equal-weighting, part is "
              "survivorship (today's list excludes stocks that were dropped). Treat this as a haircut "
              "to apply to the momentum CAGR above."]

    if not a.no_sweep:
        lines += ["", "## Robustness (after costs & tax)", "",
                  "| Variant | CAGR | Max DD | Sharpe |", "|---|---|---|---|"]
        variants = {
            "v3 base (8 stocks, 12-1 momentum, breadth regime, weekly 4xATR stop, gold)": base,
            "v2 (no skip of last month)": replace(base, skip_recent=0),
            "v1 original (15 stocks, index regime, daily 3xATR, no skip)": replace(base, top_n=15, exit_rank=30, regime="index", stop_check="daily", atr_mult=3.0, skip_recent=0),
            "Skip 10 days instead of 21": replace(base, skip_recent=10),
            "Skip 42 days": replace(base, skip_recent=42),
            "6 stocks": replace(base, top_n=6, exit_rank=12),
            "10 stocks": replace(base, top_n=10, exit_rank=20),
            "Index regime instead of breadth": replace(base, regime="index"),
            "No regime filter": replace(base, regime="none"),
            "No trailing stop": replace(base, atr_mult=0),
            "No gold": replace(base, risk_off_sleeve=None),
            "Slippage 0.3%/side": replace(base, slippage=0.003),
            "Capital 50k, 6 stocks": replace(base, capital=50_000, top_n=6, exit_rank=12),
            "Start 2016": replace(base, start="2016-01-01"),
            "In-sample 2011-2018": replace(base, end="2018-12-31"),
            "Out-of-sample 2019-now": replace(base, start="2019-01-01"),
        }
        for name, prm in variants.items():
            r = res if prm is base else run(prm, panel)
            st = stats(r["equity"])
            lines.append(f"| {name} | {pct(st['CAGR'])} | {pct(st['MaxDD'])} | {st['Sharpe']:.2f} |")
            print("variant", name, pct(st["CAGR"]))

    # chart
    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(11, 7), sharex=True,
                                   gridspec_kw={"height_ratios": [3, 1]})
    ax1.plot(eq.index, eq / 1e5, label="Momentum (after costs & tax)", lw=1.8, color="#1f6feb")
    for k, c in (("NIFTY50", "#888"), ("NIFTY200", "#d29922")):
        ax1.plot(bench[k].index, bench[k] / 1e5, label=k, lw=1.1, color=c)
    ax1.set_yscale("log"); ax1.set_ylabel("Portfolio value, ₹ lakh (log scale)"); ax1.legend(); ax1.grid(alpha=.3)
    ax1.set_title("Momentum swing strategy vs indices")
    dd = eq / eq.cummax() - 1
    ddn = bench["NIFTY50"] / bench["NIFTY50"].cummax() - 1
    ax2.fill_between(dd.index, dd * 100, 0, color="#1f6feb", alpha=.4, label="Momentum")
    ax2.plot(ddn.index, ddn * 100, color="#888", lw=.8, label="Nifty 50")
    ax2.set_ylabel("Drawdown %"); ax2.legend(loc="lower left"); ax2.grid(alpha=.3)
    fig.tight_layout(); fig.savefig(OUT / "equity.png", dpi=130)

    t.to_csv(OUT / "trades.csv", index=False)
    eq.to_csv(OUT / "equity.csv")
    (OUT / "report.md").write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
