"""Grid of strategy variants for a small account; prints one table row per variant.

Usage:  .venv/Scripts/python -m backtest.experiments [--capital 100000]
"""
from __future__ import annotations

import argparse
import sys
import time
from dataclasses import replace

import pandas as pd

from .data import ETFS
from .engine import Params, load_panel, run, stats


def row(name, res, p):
    eq = res["equity"]
    s = stats(eq)
    a, b = eq.loc[:"2018-12-31"], eq.loc["2019-01-01":]
    t = res["trades"]
    etf_t = t[t.symbol.isin(ETFS) & (t.reason != "sleeve")] if len(t) else t
    t = t[~t.symbol.isin(ETFS)] if len(t) else t
    yrs = (eq.index[-1] - eq.index[0]).days / 365.25
    return dict(variant=name, CAGR=s["CAGR"], MaxDD=s["MaxDD"], Sharpe=s["Sharpe"],
                CAGR_11_18=stats(a)["CAGR"] if len(a) > 300 else float("nan"),
                CAGR_19_now=stats(b)["CAGR"], trades_yr=len(t) / yrs,
                avg_pos=res["positions"].mean(), costs_pct=res["costs"] / eq.mean() / yrs,
                etf_trades_yr=len(etf_t) / yrs,
                etf_pnl_share=(etf_t.pnl.sum() / max(eq.iloc[-1] - p.capital, 1)) if len(etf_t) else 0.0,
                final=s["Final"])


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--capital", type=float, default=100_000)
    a = ap.parse_args()
    panel = load_panel()
    v2 = Params(capital=a.capital)   # current defaults = v2
    v3 = v2
    ALL = ("NIFTYBEES", "JUNIORBEES", "MID150BEES", "BANKBEES", "ITBEES", "GOLDBEES", "SILVERBEES", "MON100")
    DIV = ("GOLDBEES", "SILVERBEES", "MON100")
    variants = {
        "v3 plain (gold only as parking)": v3,
        "all ETFs, vol-adj score, max 2": replace(v3, etf_rank=ALL),
        "all ETFs, normalised score, max 2": replace(v3, etf_rank=ALL, etf_score="norm"),
        "gold+silver+Nasdaq, vol-adj, max 2": replace(v3, etf_rank=DIV),
        "gold+silver+Nasdaq, normalised, max 2": replace(v3, etf_rank=DIV, etf_score="norm"),
        "gold+silver+Nasdaq, normalised, max 1": replace(v3, etf_rank=DIV, etf_score="norm", etf_max=1),
        "gold+silver+Nasdaq, normalised, max 3": replace(v3, etf_rank=DIV, etf_score="norm", etf_max=3),
        "gold+silver+Nasdaq, norm, max 2, not in risk-off": replace(v3, etf_rank=DIV, etf_score="norm", etf_riskoff=False),
        "gold+Nasdaq only, normalised, max 2": replace(v3, etf_rank=("GOLDBEES", "MON100"), etf_score="norm"),
        "Indian index ETFs only, norm, max 2": replace(v3, etf_rank=ALL[:5], etf_score="norm"),
    }
    rows = []
    for name, prm in variants.items():
        t0 = time.time()
        rows.append(row(name, run(prm, panel), prm))
        print(f"{name}: {rows[-1]['CAGR']:.1%} ({time.time() - t0:.0f}s)", flush=True)
    # same-universe equal-weight buy & hold, to see how much is just the universe (survivorship)
    from .run import ew_universe
    for u in ("nifty200",):
        members = set(pd.read_csv(f"data/{u}.csv").Symbol)
        pn = dict(panel, close=panel["close"][[c for c in panel["close"].columns if c in members]])
        eq = ew_universe(pn, "2011-01-01", None, a.capital)
        st, a1, b1 = stats(eq), stats(eq.loc[:"2018-12-31"]), stats(eq.loc["2019-01-01":])
        rows.append(dict(variant=f"[benchmark] EW buy&hold {u}", CAGR=st["CAGR"], MaxDD=st["MaxDD"],
                         Sharpe=st["Sharpe"], CAGR_11_18=a1["CAGR"], CAGR_19_now=b1["CAGR"],
                         trades_yr=0, avg_pos=float("nan"), costs_pct=0.0, final=st["Final"]))
    df = pd.DataFrame(rows).set_index("variant")
    pd.options.display.width = 200
    fmt = {c: "{:.1%}".format for c in ("CAGR", "MaxDD", "CAGR_11_18", "CAGR_19_now", "costs_pct")}
    fmt.update(Sharpe="{:.2f}".format, trades_yr="{:.0f}".format, etf_trades_yr="{:.1f}".format, etf_pnl_share="{:.0%}".format, avg_pos="{:.1f}".format,
               final="₹{:,.0f}".format)
    print(df.to_string(formatters=fmt))
    df.to_csv("reports/experiments.csv")


if __name__ == "__main__":
    main()
