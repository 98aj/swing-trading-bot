"""Search for improvements on the honest (survivorship-free) version of v3.

  python -m backtest.improve round1          single changes vs the honest base
  python -m backtest.improve round2          combinations of round-1 winners
  python -m backtest.improve robust NAME     neighbours / sub-periods / costs for one candidate

A change only counts if it helps in BOTH halves (2011-18 and 2019-now): guards against
fitting one lucky period. Results -> reports/improve_<round>.csv
"""
from __future__ import annotations

import sys
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace

import pandas as pd

from backtest.data import ROOT
from backtest.engine import Params, load_panel, run, stats

REP = ROOT / "reports"
BASE = replace(Params(), universe="pit")
_PANEL = None


def _init():
    global _PANEL
    _PANEL = load_panel("bhav")


def evaluate(item):
    name, p = item
    try:
        r = run(p, _PANEL)
    except Exception as e:  # one broken variant shouldn't sink the grid
        return dict(variant=name, error=repr(e))
    eq = r["equity"]
    s = stats(eq)
    yrs = (eq.index[-1] - eq.index[0]).days / 365.25
    dd = eq / eq.cummax() - 1
    pre = eq.loc[:"2018"]
    if len(pre) > 1:   # half-period split only when the run covers both halves
        cut = pre.iloc[-1]
        y1 = (pre.index[-1] - eq.index[0]).days / 365.25
        y2 = (eq.index[-1] - pre.index[-1]).days / 365.25
        c1, c2 = (cut / eq.iloc[0]) ** (1 / y1) - 1, (eq.iloc[-1] / cut) ** (1 / y2) - 1
    else:
        c1 = c2 = float("nan")
    return dict(variant=name, CAGR=s["CAGR"], c11_18=c1, c19_now=c2, MaxDD=s["MaxDD"],
                DD_11_18=dd.loc[:"2018"].min(), DD_19_now=dd.loc["2019":].min(),
                Sharpe=s["Sharpe"], trades_yr=len(r["trades"]) / yrs,
                avg_pos=r["positions"].mean(), final=eq.iloc[-1])


def grid(variants: dict) -> pd.DataFrame:
    with ProcessPoolExecutor(3, initializer=_init) as ex:
        rows = list(ex.map(evaluate, variants.items()))
    df = pd.DataFrame(rows)
    b = df.iloc[0]
    df["d_11_18"] = df.c11_18 - b.c11_18
    df["d_19_now"] = df.c19_now - b.c19_now
    df["both_better"] = (df.d_11_18 > 0) & (df.d_19_now > 0)
    return df


def round1() -> dict:
    B = BASE
    return {
        "base (honest v3)": B,
        # momentum definition
        "skip 10d": replace(B, skip_recent=10),
        "skip 42d": replace(B, skip_recent=42),
        "6m only": replace(B, lb_long=126),
        "12m only": replace(B, lb_short=252),
        "9m+12m": replace(B, lb_short=189),
        "3m+6m+12m (lb 63/252)": replace(B, lb_short=63),
        # universe
        "top 100": replace(B, pit_size=100),
        "top 150": replace(B, pit_size=150),
        "top 300": replace(B, pit_size=300),
        "min turnover 25cr": replace(B, min_turnover_cr=25),
        "min turnover 5cr": replace(B, min_turnover_cr=5),
        # portfolio
        "6 stocks": replace(B, top_n=6, exit_rank=12),
        "10 stocks": replace(B, top_n=10, exit_rank=20),
        "12 stocks": replace(B, top_n=12, exit_rank=24),
        "exit rank 3x (24)": replace(B, exit_rank=24),
        "exit rank 1.5x (12)": replace(B, exit_rank=12),
        "inverse-vol sizing": replace(B, sizing="vol"),
        "rebalance every 2 weeks": replace(B, rebal_weeks=2),
        # filters
        "within 20% of 52w high": replace(B, near_high=0.20),
        "within 10% of 52w high": replace(B, near_high=0.10),
        "up-day share >= 52%": replace(B, min_up_frac=0.52),
        # risk control
        "breadth >= 50%": replace(B, breadth_min=0.50),
        "breadth >= 30%": replace(B, breadth_min=0.30),
        "index regime": replace(B, regime="index"),
        "no regime": replace(B, regime="none"),
        "stop 3x ATR": replace(B, atr_mult=3.0),
        "stop 5x ATR": replace(B, atr_mult=5.0),
        "stop checked daily": replace(B, stop_check="daily"),
        "no stop": replace(B, atr_mult=0),
        "no gold (cash)": replace(B, risk_off_sleeve=None),
        "sector cap 2": replace(B, sector_cap=2),
    }


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    which = sys.argv[1]
    if which == "round1":
        variants = round1()
    elif which == "robust":
        from backtest.improve_robust import variants as vr
        variants = vr(BASE)
    elif which == "round2":
        from backtest.improve_round2 import variants as v2
        variants = v2(BASE)
    else:
        raise SystemExit(__doc__)
    df = grid(variants)
    df.to_csv(REP / f"improve_{which}.csv", index=False)
    pd.set_option("display.width", 250)
    fmt = {c: "{:.1%}".format for c in ["CAGR", "c11_18", "c19_now", "MaxDD", "DD_11_18", "DD_19_now",
                                        "d_11_18", "d_19_now"]}
    print(df.drop(columns=["final"]).to_string(formatters=fmt, index=False))


if __name__ == "__main__":
    main()
