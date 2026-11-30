# Improving the honest version of v3 (2026-11-29)

All tests use the survivorship-free data: past top-200 lists, delisted stocks included, after costs and tax. A change counts only if it helps in **both** halves (2011–18 and 2019–now). Raw numbers: `improve_round1.csv`, `improve_round2.csv`, `improve_robust.csv`.

## Round 1: 31 single changes
Nothing raised profit reliably.
- **Momentum definition:** skip 10 or 42 days, 6m only, 9m+12m, 3m+6m+12m: each was worse in at least one half. "12m only" was +0.7%, which is noise level.
- **Universe:** the top 100, 150 and 300 were all clearly worse than the top 200 (11–16% vs 20.5%). So 200 sits on a peak, and small differences mean little.
- **Portfolio:** 6, 10 or 12 stocks, a different exit rank, rebalancing every 2 weeks, a sector cap: all lower return.
- **Filters:** near the 52-week high, share of up days: no gain in both halves.
- **Risk:** the regime threshold, ATR stop width and gold were all worse or neutral. **Checking the stop daily** kept the return (20.3%) and cut the worst fall from −47% to −36%.

## Round 2 and stress test: v3 vs v4 (12-1 momentum + daily stop check)

| Scenario | v3 CAGR | v4 CAGR | v3 worst fall | v4 worst fall |
|---|---|---|---|---|
| Base (top 200) | 20.5% | 21.3% | −47% | −36% |
| ₹50k / 6 stocks | 18.5% | 21.2% | −49% | −37% |
| Slippage 0.3% | 18.0% | 18.5% | −51% | −40% |
| Start 2016 | 19.9% | 22.4% | −47% | −37% |
| Start 2021 | 25.8% | 27.3% | −34% | −27% |
| **Top 175 stocks** | 21.1% | **15.7%** | −41% | −36% |
| **Top 225 stocks** | 20.2% | **17.9%** | −40% | −41% |

v4's extra profit depends on the exact list size, so it isn't reliable. Its smaller worst fall is reliable. The daily stop alone gives the same lower drawdown at every list size tested (150, 200 and 250), for about 0–1% less return.

## Conclusion
- **Profit:** no change reliably raises it. Gains of 1–2% in a single test are within noise.
- **Risk:** a daily stop check reliably cuts the worst fall by about 10 percentage points (−47% → −36%).
- **Recommendation:** v3.1 = v3 + daily stop check. Expect roughly 16–21% a year, with falls of about 35–40% possible.
