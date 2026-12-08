"""Momentum swing strategy backtester for NSE stocks + ETFs (delivery / CNC).

Strategy (signals on last trading day of each week, fills at next day's open):
  * Universe: Nifty 200 stocks with enough history and liquidity.
  * Score: average of short and long lookback return, divided by volatility.
  * Entry filter: close above 200-DMA and 100-DMA; score > 0; share price affordable
    for one slot (important for small accounts).
  * Hold top N equal-weight; keep a holding until its rank drops below `exit_rank`
    or it loses its 200-DMA. When all N slots are full, new signals are ignored.
  * Trailing stop: close < highest close since entry - atr_mult * ATR(20), checked
    daily or only on the weekly signal day.
  * Regime: index above its 200-DMA, or market breadth (share of universe above
    200-DMA). No new stock buys when risk-off.
  * Idle money ("sleeve"): empty slots can be parked in an ETF — e.g. NIFTYBEES when
    risk-on, GOLDBEES (if trending) when risk-off — otherwise cash at `cash_rate`.
  * Costs: STT, stamp, exchange, SEBI, GST, brokerage, DP charge, slippage.
  * Optional Indian capital-gains tax (STCG/LTCG with set-off) paid at each FY end.
"""
from __future__ import annotations

from dataclasses import dataclass, field, asdict

import numpy as np
import pandas as pd

from .data import CANDLES, DATA, ETFS, INDICES

# Known demerger/data artifacts in the feed: back-adjust prices before these dates.
CORP_ACTIONS = [
    ("ADANIENT", "2015-06-03"), ("CGPOWER", "2015-01-01"), ("CGPOWER", "2016-03-15"),
    ("NMDC", "2022-10-27"), ("SIEMENS", "2025-04-07"), ("TMPV", "2025-10-14"),
    ("VEDL", "2026-04-30"),
    # Nifty 500 additions
    ("ABBOTINDIA", "2010-01-08"), ("STLTECH", "2010-03-09"), ("JSL", "2015-01-01"),
    ("JSL", "2015-11-19"), ("MINDACORP", "2015-01-01"), ("MINDACORP", "2015-01-05"),
    ("IIFL", "2019-05-30"), ("ABREL", "2019-10-11"), ("TATACHEM", "2020-03-04"),
    ("COHANCE", "2020-03-24"), ("HEGAM", "2026-09-07"),
]
# Junk history before a relisting: drop all bars before the date.
DROP_BEFORE = [("PRIVISCL", "2020-08-21")]
REGIME_INDEX = "NIFTY200"


@dataclass
class Params:
    start: str = "2011-01-01"
    end: str | None = None
    capital: float = 100_000
    top_n: int = 8
    exit_rank: int = 16
    lb_short: int = 126
    lb_long: int = 252
    vol_lb: int = 126
    min_turnover_cr: float = 10.0       # 60d median daily turnover, ₹ crore
    atr_mult: float = 4.0               # 0 disables trailing stop
    stop_check: str = "daily"           # "daily" | "weekly"  (v3.1: daily since 2026-11-30;
                                        #  same return, worst fall -36% vs -47% on honest data)
    regime: str = "breadth"              # "index" | "breadth" | "none"
    breadth_min: float = 0.40           # for regime="breadth"
    risk_on_sleeve: str | None = None   # e.g. "NIFTYBEES"
    risk_off_sleeve: str | None = "GOLDBEES"
    cash_rate: float = 0.0              # idle cash earns nothing at the broker (was 6%, liquid-fund
                                        #  assumption, until 2026-12-02); set 0.06 to model LIQUIDBEES
    slippage: float = 0.001             # per side
    brokerage: float = 20.0             # ₹ per executed order
    dp_charge: float = 20.0             # ₹ per stock sell
    tax: bool = True
    # --- v3 options
    universe: str = "nifty200"          # "nifty200" | "nifty500" (current constituents) |
                                        # "pit" (point-in-time: top pit_size by 6m turnover,
                                        #  reviewed every Mar/Sep; needs the bhav panel)
    pit_size: int = 200
    pit_alive_only: bool = False        # pit universe minus stocks that later died (bias test)
    skip_recent: int = 21               # skip last N days in momentum returns (12-1 style)
    near_high: float | None = None      # require close >= (1 - x) * 252d high, e.g. 0.20
    min_up_frac: float | None = None    # require share of up days over vol_lb >= x
    sizing: str = "equal"               # "equal" | "vol" (inverse volatility, 0.5x-1.5x slot)
    sector_cap: int | None = None       # max holdings per industry
    rebal_weeks: int = 1                # trade every N weeks (stops still checked weekly)
    # --- ETFs competing with stocks for slots
    etf_rank: tuple[str, ...] = ()      # e.g. ("GOLDBEES", "SILVERBEES", "MON100")
    etf_max: int = 2                    # max slots ETFs may take
    etf_riskoff: bool = True            # ranked ETFs may still be bought when stocks are risk-off
    etf_score: str = "voladj"           # "voladj" | "norm" (momentum / median *stock* vol)
    etf_min_turnover_cr: float = 0.5


# ---------------------------------------------------------------- data prep
def load_panel(source: str = "upstox") -> dict[str, pd.DataFrame]:
    """source="upstox": today's listed stocks (data/candles).
    source="bhav": every NSE stock incl. delisted ones (data/bhav_panel.pkl), plus
    ETFs and indices from data/candles."""
    fields = {f: {} for f in ("open", "high", "low", "close", "volume")}
    for p in CANDLES.glob("*.csv"):
        if source == "bhav" and p.stem not in ETFS and p.stem not in INDICES:
            continue
        df = pd.read_csv(p, index_col="date", parse_dates=True)
        for f in fields:
            fields[f][p.stem] = df[f]
    panel = {f: pd.DataFrame(d).sort_index() for f, d in fields.items()}
    if source == "bhav":
        bp = pd.read_pickle(DATA / "bhav_panel.pkl")
        panel = {f: pd.concat([bp[f], panel[f]], axis=1) for f in panel}
    cal = panel["close"]["NIFTY50"].dropna().index  # trading calendar
    panel = {f: d.reindex(cal) for f, d in panel.items()}
    # The feed skips odd single days per stock. A lone NaN would blank every rolling
    # indicator (200-DMA, ATR) for the whole window, so forward-fill short gaps.
    c = panel["close"]
    filled = c.ffill(limit=5).where(c.bfill().notna() | c.notna())  # don't extend past delisting
    gap = c.isna() & filled.notna()
    panel["close"] = filled
    for f in ("open", "high", "low"):
        panel[f] = panel[f].mask(gap, filled)
    panel["volume"] = panel["volume"].mask(gap, 0)

    for sym, d in CORP_ACTIONS:   # (bhav panel uses Upstox candles for these listed stocks)
        d = pd.Timestamp(d)
        if sym not in panel["close"]:
            continue
        c = panel["close"][sym]
        if d not in c.index:
            continue
        prev = c.iloc[:c.index.get_loc(d)].last_valid_index()
        ratio = c.loc[d] / c.loc[prev]
        mask = c.index < d
        for f in ("open", "high", "low", "close"):
            panel[f].loc[mask, sym] *= ratio
        panel["volume"].loc[mask, sym] /= ratio
    for sym, d in DROP_BEFORE:
        if sym in panel["close"]:
            for f in panel:
                panel[f].loc[panel[f].index < pd.Timestamp(d), sym] = np.nan

    # Demergers (and the odd missed bonus) are not adjusted by the data feeds and show up
    # as a >30% overnight gap. Checked by hand on 2026-11-29: all 34 such gaps since 2010
    # in the 900-stock panel were corporate actions, none a real crash -> back-adjust them.
    c, o = panel["close"], panel["open"]
    gap_r = o / c.ffill().shift(1)
    for col in c.columns:
        if col in ETFS or col in INDICES:
            continue
        for d in gap_r.index[((gap_r[col] < 0.7) | (gap_r[col] > 1.5)).values]:
            ratio = float(gap_r.at[d, col])
            mask = c.index < d
            for f in ("open", "high", "low", "close"):
                panel[f].loc[mask, col] *= ratio
            panel["volume"].loc[mask, col] /= ratio

    # sanitize bad opening prints: open far from both prev close and own close
    o, c, h, l = panel["open"], panel["close"], panel["high"], panel["low"]
    bad = ((o / c.shift(1) - 1).abs() > 0.15) & ((o / c - 1).abs() > 0.15)
    o = o.mask(bad, c)
    panel["open"] = o.clip(lower=l, upper=h).fillna(o)
    return panel


def atr(h: pd.DataFrame, l: pd.DataFrame, c: pd.DataFrame, n: int = 20) -> pd.DataFrame:
    pc = c.shift(1)
    tr = np.maximum(h - l, np.maximum((h - pc).abs(), (l - pc).abs()))
    return tr.rolling(n, min_periods=n).mean()


# ---------------------------------------------------------------- costs
def buy_cost(value: float, p: Params, etf: bool) -> float:
    stt = 0.0 if etf else 0.001 * value
    exch = 0.0000297 * value
    gst = 0.18 * (p.brokerage + exch)
    return stt + 0.00015 * value + exch + 0.000001 * value + p.brokerage + gst + p.slippage * value


def sell_cost(value: float, p: Params, etf: bool) -> float:
    stt = 0.00001 * value if etf else 0.001 * value
    exch = 0.0000297 * value
    gst = 0.18 * (p.brokerage + exch)
    return stt + exch + 0.000001 * value + p.brokerage + gst + p.dp_charge + p.slippage * value


# ---------------------------------------------------------------- tax
def fy_of(d: pd.Timestamp) -> int:
    return d.year if d.month >= 4 else d.year - 1


@dataclass
class TaxBook:
    st: float = 0.0
    lt: float = 0.0
    cf_st: float = 0.0   # carried-forward short-term loss (positive number)
    cf_lt: float = 0.0
    paid: list = field(default_factory=list)

    def record(self, gain: float, held_days: int):
        if held_days > 365:
            self.lt += gain
        else:
            self.st += gain

    def settle(self, fy: int) -> float:
        st_rate, lt_rate, exempt = (0.20, 0.125, 125_000) if fy >= 2024 else (0.15, 0.10, 100_000)
        st, lt = self.st, self.lt
        if st < 0:              # ST loss can offset LT gain
            lt += st
            st = 0.0
            if lt < 0:
                self.cf_st += -lt
                lt = 0.0
        elif lt < 0:            # LT loss only carries forward against LT
            self.cf_lt += -lt
            lt = 0.0
        use = min(self.cf_st, st); st -= use; self.cf_st -= use
        use = min(self.cf_st, lt); lt -= use; self.cf_st -= use
        use = min(self.cf_lt, lt); lt -= use; self.cf_lt -= use
        tax = (st * st_rate + max(0.0, lt - exempt) * lt_rate) * 1.04  # + cess
        self.paid.append((fy, round(tax, 2)))
        self.st = self.lt = 0.0
        return tax


# ---------------------------------------------------------------- simulator
@dataclass
class Position:
    qty: int
    entry_px: float
    cost_basis: float
    entry_date: pd.Timestamp
    trail_high: float


class Simulator:
    """Day-by-day strategy simulator. The backtest and paper trading both drive this,
    so live paper results follow exactly the rules that were backtested.

    Call `step(d, next_day)` once per trading day, in order. `next_day` is the next
    trading date (None if unknown) - it decides week-end signals and FY-end tax.
    State can be saved/restored with `to_state()` / `from_state()`.
    """

    def __init__(self, p: Params, panel: dict[str, pd.DataFrame]):
        self.p = p
        self.panel = panel
        self._signals()
        self.cash = p.capital
        self.costs = 0.0
        self.pos: dict[str, Position] = {}
        self.pending_sell: dict[str, str] = {}
        self.pending_buy: list[tuple[str, float]] = []
        self.sleeve_target: tuple[str | None, float] | None = None
        self.tax = TaxBook()
        self.trades: list[dict] = []
        self.equity: list[tuple] = []
        self.exposure: list[tuple] = []
        self.npos: list[tuple] = []
        self.last_px: dict[str, float] = {}
        self.week_count = 0
        self.started = False
        self.last_date: pd.Timestamp | None = None
        self.last_rank = pd.Series(dtype=float)
        self.stale: dict[str, int] = {}   # consecutive days a holding had no price
        self.log: list[str] = []      # human-readable events from the latest step
        self.open_done: str | None = None  # paper/live: date (ISO) whose open leg ran but close leg has not

    # ------------------------------------------------------------ signals
    def _signals(self):
        p, panel = self.p, self.panel
        O, H, L, C, V = (panel[k] for k in ("open", "high", "low", "close", "volume"))
        self.O, self.C = O, C
        self.non_stock = set(ETFS) | set(INDICES)
        if p.universe == "pit":
            members = pd.read_csv(DATA / "nifty500.csv")
            stocks = [s for s in C.columns if s not in self.non_stock]
        else:
            members = pd.read_csv(DATA / f"{p.universe}.csv")
            stocks = [s for s in members["Symbol"] if s in C.columns and s not in self.non_stock]
        self.industry = dict(zip(members["Symbol"], members["Industry"]))
        sleeves = {s for s in (p.risk_on_sleeve, p.risk_off_sleeve) if s}
        etfs = [e for e in p.etf_rank if e in C.columns]
        self.etf_set = set(etfs)
        self.etfs = etfs
        rankable = stocks + etfs
        self.slot_syms = set(rankable)      # symbols that occupy strategy slots
        self.sleeves = sleeves - self.slot_syms
        Cs, Cr = C[stocks], C[rankable]
        lag = Cr.shift(p.skip_recent) if p.skip_recent else Cr
        r_s = lag / Cr.shift(p.lb_short) - 1
        r_l = lag / Cr.shift(p.lb_long) - 1
        rets = Cr.pct_change(fill_method=None)
        vol = rets.rolling(p.vol_lb, min_periods=p.vol_lb).std() * np.sqrt(252)
        mom = (r_s + r_l) / 2
        score = mom / vol
        if etfs and p.etf_score == "norm":   # stop low-vol ETFs from dominating the ranking
            score[etfs] = mom[etfs].div(vol[stocks].median(axis=1), axis=0)
        sma100, sma200 = Cr.rolling(100).mean(), Cr.rolling(200).mean()
        turnover = (Cr * V[rankable]).rolling(60, min_periods=40).median() / 1e7
        min_to = pd.Series(float(p.min_turnover_cr), index=rankable)
        min_to[etfs] = p.etf_min_turnover_cr
        eligible = (Cr > sma200) & (Cr > sma100) & (score > 0) & turnover.ge(min_to, axis=1)
        member = self._membership(stocks, C, V)          # date x stock, True = in universe
        eligible[stocks] &= member
        if p.near_high is not None:
            eligible &= Cr >= (1 - p.near_high) * Cr.rolling(252, min_periods=200).max()
        if p.min_up_frac is not None:
            eligible &= (rets > 0).astype(float).rolling(p.vol_lb).mean() >= p.min_up_frac
        self.score = score.where(eligible)
        self.vol, self.sma200 = vol, sma200
        self.ATR = atr(H, L, C)
        s200 = sma200[stocks]
        above = (Cs > s200).astype(float).where(s200.notna() & member)
        self.breadth = above.sum(axis=1) / above.notna().sum(axis=1).replace(0, np.nan)
        if p.regime == "index":
            reg = C[REGIME_INDEX] > C[REGIME_INDEX].rolling(200).mean()
        elif p.regime == "breadth":
            reg = self.breadth >= p.breadth_min
        else:
            reg = pd.Series(True, index=C.index)
        self.reg = reg
        self.sleeve_trend = {s: C[s] > C[s].rolling(200).mean() for s in self.sleeves}

    def _membership(self, stocks, C, V) -> pd.DataFrame:
        p = self.p
        if p.universe != "pit":
            return pd.DataFrame(True, index=C.index, columns=stocks)
        Cs = C[stocks]
        avg_val = (Cs * V[stocks]).rolling(126, min_periods=100).mean()
        idx = C.index
        nxt_month = pd.Series(idx.month, index=idx).shift(-1)
        reviews = [d for d in idx if d.month in (3, 9) and nxt_month.get(d) != d.month]
        alive = set(Cs.columns[Cs.iloc[-10:].notna().any()]) if p.pit_alive_only else None
        member = pd.DataFrame(False, index=idx, columns=stocks)
        # first review uses whatever 6m history exists by then
        first = avg_val.dropna(how="all").index
        if len(first):
            reviews = sorted(set([first[0]] + [r for r in reviews if r > first[0]]))
        for k, r in enumerate(reviews):
            row = avg_val.loc[r].dropna()
            if alive is not None:
                row = row[row.index.isin(alive)]
            top = row.nlargest(p.pit_size).index
            end = reviews[k + 1] if k + 1 < len(reviews) else None
            sl = (idx > r) & ((idx <= end) if end is not None else True)
            member.loc[sl, top] = True
        return member

    # ------------------------------------------------------------ helpers
    def _px(self, sym, d, frame):
        if sym not in frame.columns:
            return None
        v = frame.at[d, sym]
        return None if pd.isna(v) else float(v)

    def _sell(self, sym, qty, fill, d, reason):
        p, ps = self.p, self.pos[sym]
        qty = min(qty, ps.qty)
        val = qty * fill
        cst = sell_cost(val, p, sym in self.non_stock)
        basis = ps.cost_basis * qty / ps.qty
        self.costs += cst
        self.cash += val - cst
        gain = val - cst - basis
        held = (d - ps.entry_date).days
        if p.tax:
            self.tax.record(gain, held)
        self.trades.append(dict(symbol=sym, entry_date=ps.entry_date.date(), exit_date=d.date(),
                                entry_px=round(ps.entry_px, 2), exit_px=round(fill, 2), qty=qty,
                                pnl=round(gain, 2), ret=round(gain / basis, 4), days=held,
                                reason=reason))
        self.log.append(f"SOLD {qty} {sym} @ {fill:.2f} ({reason}), P&L Rs{gain:,.0f} ({gain / basis:+.1%})")
        ps.qty -= qty
        ps.cost_basis -= basis
        if ps.qty == 0:
            del self.pos[sym]

    def _buy(self, sym, qty, fill, d):
        val = qty * fill
        cst = buy_cost(val, self.p, sym in self.non_stock)
        self.costs += cst
        self.cash -= val + cst
        if sym in self.pos:
            ps = self.pos[sym]; ps.qty += qty; ps.cost_basis += val + cst
        else:
            self.pos[sym] = Position(qty, fill, val + cst, d, fill)
        self.log.append(f"BOUGHT {qty} {sym} @ {fill:.2f} (Rs{val:,.0f})")

    # ------------------------------------------------------------ one trading day
    def step(self, d: pd.Timestamp, next_day: pd.Timestamp | None):
        """One full trading day. The backtest calls this; it runs both legs back to
        back, so backtest results are unchanged. Paper and live trading instead call
        the two legs at their real-world times: step_open() in the morning (execute
        queued orders at the open) and step_close() in the evening (mark the close and
        decide the next orders)."""
        self.step_open(d)
        self.step_close(d, next_day)

    def step_open(self, d: pd.Timestamp):
        """Morning leg: fill the queued sells and buys at today's official open.
        In live trading this is the moment real orders hit the exchange at the open."""
        p, O = self.p, self.O
        self.log = []

        # 1) sells at open
        for sym in list(self.pending_sell):
            fill = self._px(sym, d, O)
            if sym not in self.pos:
                del self.pending_sell[sym]
            elif fill is not None:
                self._sell(sym, self.pos[sym].qty, fill, d, self.pending_sell.pop(sym))

        # 2) sleeve: exit/reduce first so cash funds stock buys
        if self.sleeve_target is not None:
            tgt_sym, tgt_val = self.sleeve_target
            for s in [s for s in self.pos if s in self.sleeves]:
                f = self._px(s, d, O)
                if f is None:
                    continue
                if s != tgt_sym or tgt_val <= 0:
                    self._sell(s, self.pos[s].qty, f, d, "sleeve")
                else:
                    excess = self.pos[s].qty * f - tgt_val
                    if excess > max(0.25 * tgt_val, 5000):
                        self._sell(s, int(excess // f), f, d, "sleeve")

        # 3) buys
        for sym, alloc in self.pending_buy:
            fill = self._px(sym, d, O)
            if fill is None or sym in self.pos:
                continue
            spend = min(alloc, self.cash - 200)
            qty = int(spend // (fill * (1 + 0.0013 + p.slippage)))
            if qty > 0 and qty * fill >= 0.25 * alloc:   # skip crumbs: fixed costs would eat them
                self._buy(sym, qty, fill, d)
        self.pending_buy = []

        # 4) sleeve top-up with what is left
        if self.sleeve_target is not None:
            tgt_sym, tgt_val = self.sleeve_target
            f = self._px(tgt_sym, d, O) if tgt_sym else None
            if f and tgt_val > 0:
                cur = self.pos[tgt_sym].qty * f if tgt_sym in self.pos else 0.0
                need = min(tgt_val - cur, self.cash - 500)
                if need > max(0.25 * tgt_val, 5000):
                    qty = int(need // (f * 1.002))
                    if qty > 0:
                        self._buy(tgt_sym, qty, f, d)
            self.sleeve_target = None

    def step_close(self, d: pd.Timestamp, next_day: pd.Timestamp | None):
        """Evening leg (after the close): mark to market, settle FY-end tax, run the
        trailing stops, and at a week-end rank the universe to decide the orders that
        the next step_open() will execute at the open. Sets last_date."""
        p, C = self.p, self.C
        week_end = next_day is None or next_day.to_period("W") != d.to_period("W")

        # 5) mark to market, interest on idle cash
        if self.started:
            self.cash += self.cash * p.cash_rate / 252
        self.started = True
        mv = 0.0
        for sym, ps in list(self.pos.items()):
            c = self._px(sym, d, C)
            if c is not None:
                self.last_px[sym] = c
                ps.trail_high = max(ps.trail_high, c)
                self.stale.pop(sym, None)
            else:
                self.stale[sym] = self.stale.get(sym, 0) + 1
                if self.stale[sym] >= 20:   # suspended/delisted: exit at last traded price
                    self._sell(sym, ps.qty, self.last_px.get(sym, ps.entry_px), d, "delisted")
                    self.stale.pop(sym, None)
                    continue
            mv += ps.qty * self.last_px.get(sym, ps.entry_px)
        eq = self.cash + mv
        self.equity.append((d, eq))
        self.exposure.append((d, mv / eq if eq else 0))
        self.npos.append((d, sum(1 for s in self.pos if s in self.slot_syms)))

        # 6) FY-end tax
        if p.tax and next_day is not None and fy_of(next_day) != fy_of(d):
            t = self.tax.settle(fy_of(d))
            self.cash -= t
            self.log.append(f"FY{fy_of(d)} capital-gains tax Rs{t:,.0f}")

        # 7) trailing stops
        if p.atr_mult > 0 and (p.stop_check == "daily" or week_end):
            for sym, ps in self.pos.items():
                if sym not in self.slot_syms:
                    continue
                c, a = self._px(sym, d, C), self.ATR.at[d, sym]
                if c is not None and not pd.isna(a) and c < ps.trail_high - p.atr_mult * a:
                    self.pending_sell.setdefault(sym, "stop")

        # 8) week-end: trend exits; every `rebal_weeks`: rank exits + new entries
        if week_end:
            trade_day = self.week_count % max(1, p.rebal_weeks) == 0
            self.week_count += 1
            self._rebalance(d, eq, trade_day)
        self.last_date = d

    def _rebalance(self, d, eq, trade_day):
        p, C = self.p, self.C
        sc = self.score.loc[d].dropna().sort_values(ascending=False)
        self.last_rank = sc
        rank = {s: k + 1 for k, s in enumerate(sc.index)}
        for sym in self.pos:
            if sym in self.pending_sell or sym in self.sleeves:
                continue
            if sym not in self.slot_syms:
                # held stock dropped out of the index at a rebalance (live/paper only; the
                # backtest's universe never shrinks under a holding) -> treat as rank exit
                self.pending_sell[sym] = "left index"
                continue
            c, m = self._px(sym, d, C), self.sma200.at[d, sym]
            below = c is not None and not pd.isna(m) and c < m
            if below:
                self.pending_sell[sym] = "trend"
            elif trade_day and rank.get(sym, 10**9) > p.exit_rank:
                self.pending_sell[sym] = "rank"
        held = [s for s in self.pos if s in self.slot_syms and s not in self.pending_sell]
        slots = p.top_n - len(held)
        risk_on = bool(self.reg.get(d, True))
        slot_value = eq / p.top_n
        etf_only = bool(trade_day and not risk_on and p.etf_riskoff and self.etfs)
        if trade_day and (risk_on or etf_only) and slots > 0:
            n_etf = sum(1 for s in held if s in self.etf_set)
            per_sector: dict[str, int] = {}
            for s in held:
                k = self.industry.get(s, "?")
                per_sector[k] = per_sector.get(k, 0) + 1
            med_vol = self.vol.loc[d, sc.index].median() if len(sc) else np.nan
            for sym in sc.index:
                if slots == 0:
                    break
                if sym in self.pos or C.at[d, sym] > 0.95 * slot_value:  # can't afford a share
                    continue
                is_etf = sym in self.etf_set
                if (etf_only and not is_etf) or (is_etf and n_etf >= p.etf_max):
                    continue
                sec = self.industry.get(sym, "?")
                if p.sector_cap and per_sector.get(sec, 0) >= p.sector_cap:
                    continue
                alloc = slot_value
                if p.sizing == "vol" and not pd.isna(med_vol):
                    alloc *= float(np.clip(med_vol / self.vol.at[d, sym], 0.5, 1.5))
                self.pending_buy.append((sym, alloc))
                per_sector[sec] = per_sector.get(sec, 0) + 1
                n_etf += is_etf
                slots -= 1
        elif not trade_day:
            slots = 0 if risk_on else slots   # leave sleeve alone between trade days
        # park empty slots in the sleeve ETF (or cash)
        sym_s = p.risk_on_sleeve if risk_on else p.risk_off_sleeve
        if sym_s not in self.sleeves:
            sym_s = None
        if sym_s and (pd.isna(C.at[d, sym_s]) or not bool(self.sleeve_trend[sym_s].get(d, False))):
            sym_s = None
        if sym_s or any(s in self.pos for s in self.sleeves):
            self.sleeve_target = (sym_s, slots * slot_value if sym_s else 0.0)

    # ------------------------------------------------------------ persistence
    def to_state(self) -> dict:
        return dict(
            params=asdict(self.p), cash=self.cash, costs=self.costs,
            pos={s: dict(qty=x.qty, entry_px=x.entry_px, cost_basis=x.cost_basis,
                         entry_date=x.entry_date.isoformat(), trail_high=x.trail_high)
                 for s, x in self.pos.items()},
            pending_sell=self.pending_sell, pending_buy=self.pending_buy,
            sleeve_target=self.sleeve_target,
            tax=dict(st=self.tax.st, lt=self.tax.lt, cf_st=self.tax.cf_st, cf_lt=self.tax.cf_lt,
                     paid=self.tax.paid),
            trades=[{k: (v.isoformat() if hasattr(v, "isoformat") else v) for k, v in t.items()}
                    for t in self.trades],
            equity=[(d.isoformat(), e) for d, e in self.equity],
            last_px=self.last_px, week_count=self.week_count, started=self.started,
            stale=self.stale,
            last_date=self.last_date.isoformat() if self.last_date is not None else None,
            open_done=self.open_done,
        )

    @classmethod
    def from_state(cls, state: dict, panel: dict[str, pd.DataFrame]) -> "Simulator":
        params = dict(state["params"])
        params["etf_rank"] = tuple(params.get("etf_rank", ()))
        sim = cls(Params(**params), panel)
        sim.cash, sim.costs = state["cash"], state["costs"]
        sim.pos = {s: Position(x["qty"], x["entry_px"], x["cost_basis"],
                               pd.Timestamp(x["entry_date"]), x["trail_high"])
                   for s, x in state["pos"].items()}
        sim.pending_sell = dict(state["pending_sell"])
        sim.pending_buy = [tuple(x) for x in state["pending_buy"]]
        sim.sleeve_target = tuple(state["sleeve_target"]) if state["sleeve_target"] else None
        t = state["tax"]
        sim.tax = TaxBook(t["st"], t["lt"], t["cf_st"], t["cf_lt"], [tuple(x) for x in t["paid"]])
        sim.trades = state["trades"]
        sim.equity = [(pd.Timestamp(d), e) for d, e in state["equity"]]
        sim.last_px = dict(state["last_px"])
        sim.stale = dict(state.get("stale", {}))
        sim.week_count, sim.started = state["week_count"], state["started"]
        sim.last_date = pd.Timestamp(state["last_date"]) if state["last_date"] else None
        sim.open_done = state.get("open_done")
        return sim


def run(p: Params, panel: dict[str, pd.DataFrame] | None = None) -> dict:
    """Backtest over [p.start, p.end]."""
    panel = panel or load_panel()
    sim = Simulator(p, panel)
    dates = sim.C.loc[p.start:p.end].index
    for i, d in enumerate(dates):
        sim.step(d, dates[i + 1] if i + 1 < len(dates) else None)
    eq = pd.Series(dict(sim.equity), name="equity")
    return dict(params=asdict(p), equity=eq, exposure=pd.Series(dict(sim.exposure)),
                positions=pd.Series(dict(sim.npos)), trades=pd.DataFrame(sim.trades),
                taxes=sim.tax.paid, costs=sim.costs, panel=panel)


# ---------------------------------------------------------------- metrics
def stats(eq: pd.Series, rf: float = 0.06) -> dict:
    eq = eq.dropna()
    yrs = (eq.index[-1] - eq.index[0]).days / 365.25
    r = eq.pct_change().dropna()
    cagr = (eq.iloc[-1] / eq.iloc[0]) ** (1 / yrs) - 1
    vol = r.std() * np.sqrt(252)
    dd = eq / eq.cummax() - 1
    under = dd < 0
    spells = (under != under.shift()).cumsum()[under]
    longest = max(((g.index[-1] - g.index[0]).days for _, g in eq[under].groupby(spells)), default=0)
    down = r[r < 0].std() * np.sqrt(252)
    return dict(CAGR=cagr, Vol=vol, Sharpe=(cagr - rf) / vol if vol else np.nan,
                Sortino=(cagr - rf) / down if down else np.nan, MaxDD=dd.min(),
                Calmar=cagr / abs(dd.min()) if dd.min() else np.nan,
                LongestDD_days=longest, Final=eq.iloc[-1])


def yearly(eq: pd.Series) -> pd.Series:
    y = eq.resample("YE").last()
    return y.pct_change().fillna(y.iloc[0] / eq.iloc[0] - 1)
