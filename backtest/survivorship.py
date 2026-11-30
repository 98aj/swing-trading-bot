"""Survivorship check + capital-size illustration for v3.

  python -m backtest.survivorship      -> reports/survivorship.md, reports/surv_*.png

Compares the same v3 rules on:
  A  Upstox data, today's Nifty 200 list               (the original backtest)
  A' NSE bhavcopy data, today's Nifty 200 list         (data cross-check: should match A)
  B  bhavcopy, point-in-time top 200, survivors only   (only removes index-membership hindsight)
  C  bhavcopy, point-in-time top 200, incl. dead stocks (honest: what you could have known)
"""
from __future__ import annotations

import sys
from dataclasses import replace

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from backtest.data import ROOT
from backtest.engine import Params, load_panel, run, stats

REP = ROOT / "reports"
CAPITALS = [25_000, 50_000, 100_000, 200_000, 500_000, 1_000_000, 2_500_000]


NOTES = [
    "## How this was tested", "",
    "- **Data:** every NSE daily bhavcopy since Jan 2010 (4,192 files). These include stocks that later "
    "delisted, merged or were suspended (DHFL, Jet Airways, Gitanjali, Reliance Capital, HDFC, the merged PSU banks…). "
    "Listed stocks use Upstox's split-adjusted candles. Delisted ones use NSE prices with splits and bonuses detected "
    "automatically. Demergers (>30% overnight gaps, all checked by hand) are back-adjusted.",
    "- **Point-in-time universe:** every March and September, the 200 stocks with the highest average daily traded "
    "value over the previous 6 months, using only data known at the time. This is a proxy: the real Nifty 200 ranks "
    "by free-float market cap, and its historical lists aren't published in a usable form.",
    "- **Delisting rule:** a holding with no trades for 20 days is sold at its last traded price. In a bankruptcy, "
    "real holders often get less.",
    "- **Same rules everywhere:** v3, weekly signals, next-open fills, full costs, 0.1% slippage and Indian "
    "capital-gains tax.",
    "",
]


def positions_for(cap: float) -> int:
    return 4 if cap < 50_000 else 6 if cap < 100_000 else 8


def row(name, r):
    s = stats(r["equity"])
    tr = r["trades"]
    eq = r["equity"]
    return dict(variant=name, CAGR=s["CAGR"], MaxDD=s["MaxDD"], Sharpe=s["Sharpe"],
                final=eq.iloc[-1],
                cagr_11_18=(eq.loc[:"2018"].iloc[-1] / eq.iloc[0]) ** (1 / 8) - 1,
                cagr_19_now=(eq.iloc[-1] / eq.loc[:"2018"].iloc[-1]) ** (
                    365.25 / (eq.index[-1] - eq.loc[:"2018"].index[-1]).days) - 1,
                trades=len(tr), delisted=int((tr.reason == "delisted").sum()) if len(tr) else 0)


def rolling_cagr(eq: pd.Series, years: int) -> pd.Series:
    n = int(252 * years)
    return (eq / eq.shift(n)) ** (1 / years) - 1


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    REP.mkdir(exist_ok=True)
    up = load_panel("upstox")
    bh = load_panel("bhav")
    base = Params()
    runs = {
        "A  Upstox, today's Nifty 200 list (original)": run(base, up),
        "A' NSE data, today's Nifty 200 list (cross-check)": run(base, bh),
        "B  NSE data, point-in-time top 200, survivors only": run(replace(base, universe="pit", pit_alive_only=True), bh),
        "C  NSE data, point-in-time top 200, incl. delisted (honest)": run(replace(base, universe="pit"), bh),
    }
    tbl = pd.DataFrame([row(k, v) for k, v in runs.items()])
    honest = runs["C  NSE data, point-in-time top 200, incl. delisted (honest)"]
    orig = runs["A  Upstox, today's Nifty 200 list (original)"]
    C = up["close"]
    idx = {n: C[n].loc[base.start:].dropna() for n in ("NIFTY50", "NIFTY200")}

    # delisted trades in the honest run
    tr = honest["trades"]
    dl = tr[tr.reason == "delisted"] if len(tr) else tr
    worst = tr.nsmallest(8, "ret") if len(tr) else tr

    # capital sizes: honest rules, positions per size
    caps = []
    curves = {}
    for cap in CAPITALS:
        n = positions_for(cap)
        p = replace(base, universe="pit", capital=cap, top_n=n, exit_rank=2 * n)
        r = run(p, bh)
        eq = r["equity"]
        s = stats(eq)
        years = (eq.index[-1] - eq.index[0]).days / 365.25
        tax = sum(t for _, t in r["taxes"])
        caps.append(dict(capital=cap, positions=n, final=eq.iloc[-1], CAGR=s["CAGR"], MaxDD=s["MaxDD"],
                         worst_rupees=(eq - eq.cummax()).min(),
                         costs_yr_pct=r["costs"] / years / eq.mean(), tax=tax,
                         trades_yr=len(r["trades"]) / years))
        curves[cap] = eq
    caps = pd.DataFrame(caps)

    # what ₹1L becomes over different 5-year windows (honest)
    eqh = honest["equity"]
    r5 = rolling_cagr(eqh, 5).dropna()
    r3 = rolling_cagr(eqh, 3).dropna()
    n5 = rolling_cagr(idx["NIFTY200"], 5).dropna()

    # ---------------- charts
    fig, ax = plt.subplots(figsize=(10, 5.2))
    for k, v in runs.items():
        ax.plot(v["equity"] / 1e5, label=k.split("(")[0].strip()[:55], lw=1.6 if k.startswith("C") else 1.1)
    ax.plot(idx["NIFTY200"] / idx["NIFTY200"].iloc[0], label="Nifty 200 index", color="grey", ls="--")
    ax.set_yscale("log"); ax.set_ylabel("₹1 lakh grows to (lakh, log scale)")
    ax.set_title("v3 momentum: original backtest vs survivorship-free versions")
    ax.legend(fontsize=8); ax.grid(alpha=.3)
    fig.tight_layout(); fig.savefig(REP / "surv_equity.png", dpi=130); plt.close(fig)

    fig, ax = plt.subplots(figsize=(10, 5.2))
    for cap, eq in curves.items():
        ax.plot(eq, label=f"₹{cap/1e5:g}L start → ₹{eq.iloc[-1]/1e5:,.1f}L")
    ax.set_yscale("log"); ax.set_ylabel("Portfolio value (₹, log scale)")
    ax.set_title("Honest v3 (point-in-time universe, incl. delisted) by starting capital, after costs & tax")
    ax.legend(fontsize=8); ax.grid(alpha=.3)
    fig.tight_layout(); fig.savefig(REP / "surv_capital.png", dpi=130); plt.close(fig)

    fig, ax = plt.subplots(figsize=(10, 4))
    ax.plot(r5 * 100, label="v3 honest: 5-year CAGR ending on date")
    ax.plot(n5 * 100, label="Nifty 200 index: 5-year CAGR", color="grey", ls="--")
    ax.axhline(0, color="k", lw=.6); ax.set_ylabel("% per year"); ax.grid(alpha=.3); ax.legend(fontsize=8)
    ax.set_title("If you had started 5 years earlier: annual return you'd have earned")
    fig.tight_layout(); fig.savefig(REP / "surv_rolling5.png", dpi=130); plt.close(fig)

    # ---------------- report
    f = lambda x: f"{x:.1%}"
    rs = lambda x: f"₹{x:,.0f}"
    L = ["# Survivorship check and capital sizes — v3 momentum", "",
         f"Period {eqh.index[0].date()} → {eqh.index[-1].date()}, after all costs and tax.", "",
         "## 1. Does the original result survive removing hindsight?", "",
         "| Version | CAGR | 2011–18 | 2019–now | Max DD | Sharpe | ₹1L becomes | Trades | Delisting exits |",
         "|---|---|---|---|---|---|---|---|---|"]
    for _, t in tbl.iterrows():
        L.append(f"| {t.variant} | {f(t.CAGR)} | {f(t.cagr_11_18)} | {f(t.cagr_19_now)} | {f(t.MaxDD)} | "
                 f"{t.Sharpe:.2f} | {rs(t.final)} | {t.trades} | {t.delisted} |")
    for n, s in idx.items():
        st = stats(s)
        L.append(f"| {n} index (price only) | {f(st['CAGR'])} | | | {f(st['MaxDD'])} | {st['Sharpe']:.2f} | "
                 f"{rs(1e5 * s.iloc[-1] / s.iloc[0])} | | |")
    L += ["", "![](surv_equity.png)", ""]
    if len(dl):
        L += ["Holdings that stopped trading (suspended/delisted) in the honest run:", "",
              "| Symbol | Entry | Last price date | Return |", "|---|---|---|---|"]
        for _, t in dl.iterrows():
            L.append(f"| {t.symbol} | {t.entry_date} | {t.exit_date} | {t.ret:+.1%} |")
        L.append("")
    L += ["Worst trades in the honest run:", "", "| Symbol | Entry | Exit | Return | Reason |", "|---|---|---|---|---|"]
    for _, t in worst.iterrows():
        L.append(f"| {t.symbol} | {t.entry_date} | {t.exit_date} | {t.ret:+.1%} | {t.reason} |")
    L += ["", "## 2. Different starting capital (honest version)", "",
          "| Start | Positions | Ends at | CAGR | Max DD | Worst fall in ₹ | Costs / yr | Total tax | Trades / yr |",
          "|---|---|---|---|---|---|---|---|---|"]
    for _, c in caps.iterrows():
        L.append(f"| {rs(c.capital)} | {c.positions} | {rs(c.final)} | {f(c.CAGR)} | {f(c.MaxDD)} | "
                 f"{rs(c.worst_rupees)} | {f(c.costs_yr_pct)} | {rs(c.tax)} | {c.trades_yr:.0f} |")
    L += ["", "![](surv_capital.png)", "",
          "## 3. What to expect over 3 and 5 years (honest version)", "",
          "Every possible start date since 2011, with the return earned over the next 3 / 5 years:", "",
          "| Horizon | Worst | 25th pct | Median | 75th pct | Best | Share of periods losing money | Share beating Nifty 200 |",
          "|---|---|---|---|---|---|---|---|"]
    n3 = rolling_cagr(idx["NIFTY200"], 3).dropna()
    for name, r, n in (("3 years", r3, n3), ("5 years", r5, n5)):
        j = r.index.intersection(n.index)
        L.append(f"| {name} | {f(r.min())} | {f(r.quantile(.25))} | {f(r.median())} | {f(r.quantile(.75))} | "
                 f"{f(r.max())} | {(r < 0).mean():.0%} | {(r.loc[j] > n.loc[j]).mean():.0%} |")
    L += ["", "![](surv_rolling5.png)", ""]
    L += NOTES
    (REP / "survivorship.md").write_text("\n".join(L), encoding="utf-8")
    tbl.to_csv(REP / "survivorship.csv", index=False)
    caps.to_csv(REP / "surv_capital.csv", index=False)
    print("\n".join(L))


if __name__ == "__main__":
    main()
