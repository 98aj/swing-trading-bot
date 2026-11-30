"""NSE daily bhavcopy archive -> survivorship-free price panel.

Upstox only serves stocks that are listed today, so companies that were delisted
(DHFL, Jet Airways, ...) are missing from the normal backtest. NSE's public daily
bhavcopy files contain every traded stock, alive or dead, so this module rebuilds
the full market from them.

  python -m backtest.bhav download     # ~4,200 daily files into data/bhav/ (resumable)
  python -m backtest.bhav build        # -> data/bhav_panel.pkl (adjusted OHLC + turnover)

Prices are back-adjusted for splits/bonuses/demergers using NSE's own adjusted
previous close (PREVCLOSE on the ex-date already reflects the corporate action).
"""
from __future__ import annotations

import io
import sys
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import date

import numpy as np
import pandas as pd
import requests

from backtest.data import CANDLES, DATA

BHAV = DATA / "bhav"
PANEL = DATA / "bhav_panel.pkl"
OLD = "https://nsearchives.nseindia.com/content/historical/EQUITIES/{y}/{mon}/cm{d}{mon}{y}bhav.csv.zip"
NEW = "https://nsearchives.nseindia.com/content/cm/BhavCopy_NSE_CM_0_0_0_{ymd}_F_0000.csv.zip"
SERIES = {"EQ", "BE", "BZ"}   # BE/BZ = trade-to-trade / non-compliant: distressed stocks move here
COLS = ["symbol", "series", "isin", "open", "high", "low", "close", "prevclose", "value"]

session = requests.Session()
session.headers.update({"User-Agent": "Mozilla/5.0", "Accept": "*/*"})


def _urls(d: date) -> list[str]:
    old = OLD.format(y=d.year, mon=d.strftime("%b").upper(), d=d.strftime("%d"))
    new = NEW.format(ymd=d.strftime("%Y%m%d"))
    return [old, new] if d < date(2024, 7, 8) else [new, old]


def _parse(raw: bytes) -> pd.DataFrame:
    z = zipfile.ZipFile(io.BytesIO(raw))
    df = pd.read_csv(io.BytesIO(z.read(z.namelist()[0])), low_memory=False)
    df.columns = [c.strip() for c in df.columns]
    if "TckrSymb" in df.columns:  # UDiFF format (Jul 2024 onwards)
        df = df[df["FinInstrmTp"].astype(str).str.strip() == "STK"]
        df = df.rename(columns={"TckrSymb": "symbol", "SctySrs": "series", "ISIN": "isin",
                                "OpnPric": "open", "HghPric": "high", "LwPric": "low",
                                "ClsPric": "close", "PrvsClsgPric": "prevclose", "TtlTrfVal": "value"})
    else:
        df = df.rename(columns={"SYMBOL": "symbol", "SERIES": "series", "ISIN": "isin", "OPEN": "open",
                                "HIGH": "high", "LOW": "low", "CLOSE": "close",
                                "PREVCLOSE": "prevclose", "TOTTRDVAL": "value"})
    df["series"] = df["series"].astype(str).str.strip()
    df = df[df["series"].isin(SERIES)]
    if "isin" not in df.columns:  # very old files have no ISIN column
        df["isin"] = np.nan
    return df[COLS]


def _get(d: date) -> str | None:
    out = BHAV / f"{d:%Y%m%d}.csv.gz"
    if out.exists():
        return None
    for url in _urls(d):
        for attempt in range(4):
            try:
                r = session.get(url, timeout=30)
            except requests.RequestException:
                time.sleep(2 * (attempt + 1))
                continue
            if r.status_code == 200 and r.content[:2] == b"PK":
                try:
                    _parse(r.content).to_csv(out, index=False)
                    return None
                except Exception as e:
                    return f"{d}: {e}"
            if r.status_code in (403, 404):
                break
            time.sleep(2 * (attempt + 1))
    return str(d)


def trading_days() -> list[date]:
    idx = pd.read_csv(CANDLES / "NIFTY50.csv", index_col="date", parse_dates=True).index
    return [d.date() for d in idx if d >= pd.Timestamp("2010-01-01")]


def download():
    BHAV.mkdir(parents=True, exist_ok=True)
    days = [d for d in trading_days() if not (BHAV / f"{d:%Y%m%d}.csv.gz").exists()]
    print(f"{len(days)} files to fetch", flush=True)
    failed = []
    with ThreadPoolExecutor(4) as ex:
        for i, res in enumerate(ex.map(_get, days), 1):
            if res:
                failed.append(res)
            if i % 200 == 0:
                print(f"{i}/{len(days)} (failed {len(failed)})", flush=True)
    print("failed:", failed)


LONG = DATA / "bhav_long.pkl"
EXTRA = DATA / "candles_extra"      # Upstox candles for listed stocks outside today's Nifty 500
SPLIT_RATIOS = [1/2, 1/3, 1/4, 1/5, 1/10, 2/5, 2/3, 3/4, 4/5, 3/5, 1/20, 2, 5, 10]


def load_long() -> pd.DataFrame:
    """All bhavcopy rows, one per stock per day, keyed by the stock's latest symbol."""
    if LONG.exists():
        return pd.read_pickle(LONG)
    frames = []
    for p in sorted(BHAV.glob("*.csv.gz")):
        df = pd.read_csv(p)
        df["date"] = pd.Timestamp(p.name[:8])
        frames.append(df)
    long = pd.concat(frames, ignore_index=True)
    for c in ["open", "high", "low", "close", "prevclose", "value"]:
        long[c] = pd.to_numeric(long[c], errors="coerce")
    # company shares only: ETF / mutual-fund units have ISINs starting with INF
    fund = set(long.loc[long["isin"].astype(str).str.startswith("INF"), "symbol"])
    fund |= {s for s in long["symbol"].unique() if "BEES" in s or "ETF" in s}
    long = long[~long["symbol"].isin(fund)]
    # renames keep the ISIN; splits keep the symbol -> map both to the latest symbol
    long = long.sort_values("date")
    last_sym = long.dropna(subset=["isin"]).groupby("isin")["symbol"].last()
    long["key"] = long["isin"].map(last_sym).fillna(long["symbol"])
    sym_key = long.groupby("symbol")["key"].last()
    long["key"] = long["symbol"].map(sym_key)
    long = long.sort_values("value").drop_duplicates(["key", "date"], keep="last")
    long = long.sort_values(["key", "date"])
    pd.to_pickle(long, LONG)
    return long


def split_factors(W: dict) -> pd.DataFrame:
    """Detect splits/bonuses from raw prices: an overnight jump far beyond normal price
    bands whose size is a clean corporate-action ratio. Returns factor on the ex-date."""
    C, O = W["close"], W["open"]
    last = C.ffill().shift(1)
    r = (O.fillna(C) / last)
    f = pd.DataFrame(1.0, index=C.index, columns=C.columns)
    big = ((r < 0.75) | (r > 1.6)) & C.notna()
    for d, sym in zip(*np.where(big.values)):
        x = r.iat[d, sym]
        best = min(SPLIT_RATIOS, key=lambda q: abs(x / q - 1))
        if abs(x / best - 1) < 0.07:
            f.iat[d, sym] = best
    return f


def build():
    """Survivorship-free panel. Listed stocks use Upstox's adjusted candles (same source as
    the main backtest); delisted stocks use NSE bhavcopy prices with detected splits."""
    from backtest.data import fetch
    long = load_long()
    W = {f: long.pivot(index="date", columns="key", values=f).sort_index()
         for f in ["open", "high", "low", "close", "value"]}
    C = W["close"]
    alive = set(C.columns[C.iloc[-10:].notna().any()])

    # candidates for a top-200-by-turnover universe at any review (with margin)
    avg = W["value"].rolling(126, min_periods=100).mean()
    rk = avg.iloc[::21].rank(axis=1, ascending=False)
    ever = set(rk.columns[(rk <= 260).any()])
    # latest ISIN of each listed key, to fetch its adjusted history from Upstox
    isin = long.dropna(subset=["isin"]).groupby("key")["isin"].last()
    EXTRA.mkdir(exist_ok=True)
    need = sorted(k for k in ever & alive
                  if not (CANDLES / f"{k}.csv").exists() and not (EXTRA / f"{k}.csv").exists()
                  and k in isin.index)
    print(f"{len(ever)} stocks ever near the top 200; {len(ever - alive)} delisted; "
          f"fetching {len(need)} listed ones from Upstox", flush=True)
    for k in need:
        try:
            df = fetch(f"NSE_EQ|{isin[k]}", date(2010, 1, 1), date.today())
            if not df.empty:
                df.to_csv(EXTRA / f"{k}.csv")
        except Exception as e:
            print(f"  {k}: {e}")

    keep = sorted(ever)
    f = split_factors({k: W[k][keep] for k in ("open", "close")})
    cum = f.iloc[::-1].cumprod().iloc[::-1].shift(-1).fillna(1.0)
    panel = {k: W[k][keep] * cum for k in ["open", "high", "low", "close"]}
    panel["volume"] = W["value"][keep] / panel["close"]
    n_up = 0
    for k in keep:   # prefer Upstox adjusted candles wherever the stock is still listed
        src = CANDLES / f"{k}.csv" if (CANDLES / f"{k}.csv").exists() else EXTRA / f"{k}.csv"
        if k in alive and src.exists():
            u = pd.read_csv(src, index_col="date", parse_dates=True).reindex(C.index)
            for fld in ("open", "high", "low", "close", "volume"):
                panel[fld][k] = u[fld]
            n_up += 1
    panel["source"] = {k: ("upstox" if k in alive else "bhav") for k in keep}
    pd.to_pickle(panel, PANEL)
    dead = [k for k in keep if k not in alive]
    print(f"panel: {len(keep)} stocks ({n_up} Upstox-adjusted, {len(dead)} delisted from NSE files), "
          f"{int((f[dead] != 1).sum().sum())} splits/bonuses detected in delisted stocks")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    {"download": download, "build": build}[sys.argv[1]]()
