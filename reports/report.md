# Momentum swing backtest — NSE stocks + ETFs
Period **2011-01-03 → 2026-11-27**, starting capital ₹100,000. Signals weekly (Friday close), fills next open, delivery (CNC).

| Strategy | CAGR | Vol | Sharpe (rf 6%) | Max DD | Calmar | Longest DD (days) |
|---|---|---|---|---|---|---|
| **Momentum (after costs & tax)** | 22.7% | 20.2% | 0.83 | -31.2% | 0.73 | 1080 |
| Momentum (after costs, pre-tax) | 24.8% | 20.0% | 0.94 | -32.0% | 0.77 | 1080 |
| Same universe, equal-weight buy & hold (no costs) | 19.4% | 17.3% | 0.77 | -38.5% | 0.50 | 720 |
| NIFTY50 index (price, no dividends) | 9.4% | 16.4% | 0.21 | -38.4% | 0.24 | 862 |
| NIFTY200 index (price, no dividends) | 10.0% | 16.3% | 0.25 | -38.2% | 0.26 | 1087 |
| NIFTY500 index (price, no dividends) | 10.4% | 16.2% | 0.27 | -38.3% | 0.27 | 1157 |

Final value: **₹2,568,734** (pre-tax ₹3,374,172). Total trading costs ₹337,673; total tax ₹384,509.
Average time invested in stocks/gold: 93.7%.

## Trades (stocks)
- 642 round trips (~40/year), win rate 42.7%
- Avg win 22.1%, avg loss -6.9%, payoff 3.20x
- Median holding 42 days; exits by reason: rank 408, stop 227, trend 7
- Best: DIXON 222.8%; worst: ADANIPOWER -32.0%

## Calendar-year returns

| Year | Momentum | Nifty 50 | Nifty 200 |
|---|---|---|---|
| 2011 | -20.1% | -24.9% | -27.3% |
| 2012 | 14.7% | 27.7% | 31.6% |
| 2013 | 7.6% | 6.8% | 4.4% |
| 2014 | 88.1% | 31.4% | 35.5% |
| 2015 | 17.3% | -4.1% | -1.9% |
| 2016 | 11.4% | 3.0% | 3.7% |
| 2017 | 27.1% | 28.6% | 33.4% |
| 2018 | -8.3% | 3.2% | -1.0% |
| 2019 | 2.0% | 12.0% | 8.7% |
| 2020 | 79.6% | 14.9% | 15.6% |
| 2021 | 154.7% | 24.1% | 27.5% |
| 2022 | -2.2% | 4.3% | 3.6% |
| 2023 | 60.8% | 20.0% | 23.5% |
| 2024 | 21.7% | 8.8% | 13.6% |
| 2025 | 7.8% | 10.5% | 8.4% |
| 2026 | -5.5% | -2.0% | -0.3% |

## Bias check
Equal-weight *current* Nifty 200 constituents beat the actual Nifty 200 index by **9.4% CAGR** over the same period. Part of that is equal-weighting, part is survivorship (today's list excludes stocks that were dropped). Treat this as a haircut to apply to the momentum CAGR above.

## Robustness (after costs & tax)

| Variant | CAGR | Max DD | Sharpe |
|---|---|---|---|
| v3 base (8 stocks, 12-1 momentum, breadth regime, weekly 4xATR stop, gold) | 22.7% | -31.2% | 0.83 |
| v2 (no skip of last month) | 20.2% | -31.7% | 0.68 |
| v1 original (15 stocks, index regime, daily 3xATR, no skip) | 15.1% | -29.3% | 0.52 |
| Skip 10 days instead of 21 | 24.2% | -28.4% | 0.88 |
| Skip 42 days | 20.9% | -28.2% | 0.76 |
| 6 stocks | 23.5% | -29.7% | 0.81 |
| 10 stocks | 20.5% | -31.6% | 0.74 |
| Index regime instead of breadth | 21.3% | -31.9% | 0.77 |
| No regime filter | 20.6% | -45.6% | 0.67 |
| No trailing stop | 21.3% | -35.7% | 0.76 |
| No gold | 21.2% | -27.0% | 0.78 |
| Slippage 0.3%/side | 20.2% | -34.1% | 0.70 |
| Capital 50k, 6 stocks | 22.4% | -30.8% | 0.77 |
| Start 2016 | 24.6% | -33.3% | 0.88 |
| In-sample 2011-2018 | 13.9% | -22.3% | 0.45 |
| Out-of-sample 2019-now | 31.2% | -23.4% | 1.13 |