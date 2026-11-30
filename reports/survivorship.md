# Survivorship check and capital sizes — v3 momentum

Period 2011-01-03 → 2026-11-27, after all costs and tax.

## 1. Does the original result survive removing hindsight?

| Version | CAGR | 2011–18 | 2019–now | Max DD | Sharpe | ₹1L becomes | Trades | Delisting exits |
|---|---|---|---|---|---|---|---|---|
| A  Upstox, today's Nifty 200 list (original) | 22.7% | 14.0% | 32.2% | -31.1% | 0.83 | ₹2,592,549 | 653 | 0 |
| A' NSE data, today's Nifty 200 list (cross-check) | 22.7% | 14.0% | 32.2% | -31.1% | 0.83 | ₹2,592,549 | 653 | 0 |
| B  NSE data, point-in-time top 200, survivors only | 20.9% | 14.4% | 27.7% | -44.0% | 0.68 | ₹2,033,455 | 678 | 0 |
| C  NSE data, point-in-time top 200, incl. delisted (honest) | 20.5% | 15.3% | 26.0% | -47.0% | 0.67 | ₹1,937,588 | 692 | 2 |
| NIFTY50 index (price only) | 9.4% | | | -38.4% | 0.21 | ₹415,863 | | |
| NIFTY200 index (price only) | 10.0% | | | -38.2% | 0.25 | ₹458,371 | | |

![](surv_equity.png)

Holdings that stopped trading (suspended/delisted) in the honest run:

| Symbol | Entry | Last price date | Return |
|---|---|---|---|
| ESSAROIL | 2015-12-07 | 2016-03-09 | +26.7% |
| CAIRN | 2016-12-19 | 2017-05-24 | +11.3% |

Worst trades in the honest run:

| Symbol | Entry | Exit | Return | Reason |
|---|---|---|---|---|
| VAKRANGEE | 2017-12-26 | 2018-02-05 | -41.4% | stop |
| DELTACORP | 2016-11-07 | 2016-11-15 | -37.5% | stop |
| ATGL | 2023-01-09 | 2023-01-30 | -30.7% | stop |
| ADANIPOWER | 2018-12-31 | 2019-02-11 | -30.3% | stop |
| GNFC | 2022-04-18 | 2022-05-16 | -29.6% | stop |
| STLTECH | 2026-10-05 | 2026-11-09 | -28.2% | stop |
| DBL | 2018-04-09 | 2018-06-04 | -27.1% | stop |
| TITAGARH | 2015-04-06 | 2015-05-11 | -25.5% | stop |

## 2. Different starting capital (honest version)

| Start | Positions | Ends at | CAGR | Max DD | Worst fall in ₹ | Costs / yr | Total tax | Trades / yr |
|---|---|---|---|---|---|---|---|---|
| ₹25,000 | 4.0 | ₹306,370 | 17.1% | -58.5% | ₹-114,966 | 4.7% | ₹27,727 | 27 |
| ₹50,000 | 6.0 | ₹740,497 | 18.5% | -49.2% | ₹-203,735 | 3.6% | ₹58,298 | 35 |
| ₹100,000 | 8.0 | ₹1,937,588 | 20.5% | -47.0% | ₹-557,426 | 2.9% | ₹194,001 | 44 |
| ₹200,000 | 8.0 | ₹3,985,185 | 20.7% | -46.6% | ₹-1,141,568 | 2.6% | ₹405,747 | 43 |
| ₹500,000 | 8.0 | ₹10,279,306 | 20.9% | -46.1% | ₹-2,944,191 | 2.5% | ₹1,079,034 | 44 |
| ₹1,000,000 | 8.0 | ₹20,562,530 | 20.9% | -46.2% | ₹-5,874,504 | 2.5% | ₹2,179,350 | 43 |
| ₹2,500,000 | 8.0 | ₹50,851,245 | 20.9% | -46.1% | ₹-14,534,238 | 2.4% | ₹5,420,753 | 43 |

![](surv_capital.png)

## 3. What to expect over 3 and 5 years (honest version)

Every possible start date since 2011, with the return earned over the next 3 / 5 years:

| Horizon | Worst | 25th pct | Median | 75th pct | Best | Share of periods losing money | Share beating Nifty 200 |
|---|---|---|---|---|---|---|---|
| 3 years | -7.4% | 14.7% | 26.7% | 32.6% | 46.4% | 5% | 82% |
| 5 years | -2.1% | 16.9% | 21.8% | 26.6% | 44.0% | 1% | 91% |

![](surv_rolling5.png)
## How this was tested

- **Data:** every NSE daily bhavcopy since Jan 2010 (4,192 files). These include stocks that later delisted, merged or were suspended (DHFL, Jet Airways, Gitanjali, Reliance Capital, HDFC, the merged PSU banks…). Listed stocks use Upstox's split-adjusted candles. Delisted ones use NSE prices with splits and bonuses detected automatically. Demergers (>30% overnight gaps, all checked by hand) are back-adjusted.
- **Point-in-time universe:** every March and September, the 200 stocks with the highest average daily traded value over the previous 6 months, using only data known at the time. This is a proxy: the real Nifty 200 ranks by free-float market cap, and its historical lists aren't published in a usable form.
- **Delisting rule:** a holding with no trades for 20 days is sold at its last traded price. In a bankruptcy, real holders often get less.
- **Same rules everywhere:** v3, weekly signals, next-open fills, full costs, 0.1% slippage and Indian capital-gains tax.
