"""Download and cache daily OHLCV candles from Upstox (v3 historical API).

Usage:  .venv/Scripts/python -m backtest.data [--start 2010-01-01] [--refresh]

Historical candles are public on Upstox v3, so no static IP is needed for this.
Prices returned are already adjusted for splits/bonuses.
"""
from __future__ import annotations

import argparse
import gzip
import json
import time
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import quote

import pandas as pd
import requests

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
CANDLES = DATA / "candles"
MASTER_URL = "https://assets.upstox.com/market-quote/instruments/exchange/NSE.json.gz"
INDEX_LIST_URLS = ("https://nsearchives.nseindia.com/content/indices/ind_{name}list.csv",
                   "https://niftyindices.com/IndexConstituent/ind_{name}list.csv")
INDEX_LISTS = ("nifty200", "nifty500")
HIST_URL = "https://api.upstox.com/v3/historical-candle/{key}/days/1/{to}/{frm}"

ETFS = ["NIFTYBEES", "JUNIORBEES", "MID150BEES", "BANKBEES", "GOLDBEES",
        "SILVERBEES", "LIQUIDBEES", "MON100", "ITBEES"]
INDICES = {"NIFTY50": "NSE_INDEX|Nifty 50", "NIFTY200": "NSE_INDEX|Nifty 200",
           "NIFTY500": "NSE_INDEX|Nifty 500"}

session = requests.Session()
session.headers.update({"Accept": "application/json", "User-Agent": "Mozilla/5.0"})


def load_master(refresh: bool = False) -> list[dict]:
    DATA.mkdir(parents=True, exist_ok=True)
    p = DATA / "NSE.json.gz"
    fresh = p.exists() and time.time() - p.stat().st_mtime < 7 * 86400
    if not refresh and fresh:
        try:
            return json.loads(gzip.decompress(p.read_bytes()))
        except (OSError, ValueError):   # corrupt / partial download: fetch again
            pass
    try:   # refreshed weekly (new listings, renamed symbols)
        r = session.get(MASTER_URL, timeout=60)
        r.raise_for_status()
        data = json.loads(gzip.decompress(r.content))
        p.write_bytes(r.content)
        return data
    except Exception as e:
        if p.exists():
            print(f"warn: instrument list refresh failed ({e}); using cached copy")
            return json.loads(gzip.decompress(p.read_bytes()))
        raise


BUNDLED_LISTS = Path(__file__).resolve().parent / "index_lists"
LIST_COLS = {"Symbol", "ISIN Code", "Industry"}


def _valid_list(text: str) -> bool:
    first = text.lstrip("﻿").splitlines()[0] if text.strip() else ""
    return all(c in first for c in LIST_COLS)


def _symbols(text: str) -> set[str]:
    import io
    return set(pd.read_csv(io.StringIO(text))["Symbol"]) if _valid_list(text) else set()


def load_index_list(name: str = "nifty200", refresh: bool = False, max_age_days: int = 7) -> pd.DataFrame:
    """Current constituents of an NSE index (columns: Company Name, Industry, Symbol, ISIN Code).

    NSE reshuffles the Nifty indices every March and September. The list is kept current by:
      1. a fresh download from niftyindices.com at most once every `max_age_days`;
      2. else the copy bundled in backtest/index_lists/ when it is newer than the cache
         (update it with `python -m backtest.data --update-lists` on a PC, commit, and
         `git pull` on the server: niftyindices.com blocks many cloud servers);
      3. else the cached copy.
    Changes in membership are printed (they show up in the daily log)."""
    DATA.mkdir(parents=True, exist_ok=True)
    p = DATA / f"{name}.csv"
    bundled = BUNDLED_LISTS / f"{name}.csv"
    old = p.read_text(encoding="utf-8", errors="ignore") if p.exists() else ""
    new = old if _valid_list(old) else ""
    if bundled.exists() and (not new or bundled.stat().st_mtime > p.stat().st_mtime):
        new = bundled.read_text(encoding="utf-8")
    stale = not p.exists() or time.time() - p.stat().st_mtime > max_age_days * 86400
    if refresh or stale or not new:
        got = _download_list(name)
        if got:
            new = got
    if not new:
        raise RuntimeError(f"no valid {name} list: download blocked and no bundled copy")
    if new != old:
        before, after = _symbols(old), _symbols(new)
        if before and before != after:
            print(f"{name} list changed: added {sorted(after - before) or '-'}, "
                  f"removed {sorted(before - after) or '-'}")
    p.write_text(new, encoding="utf-8")   # also marks the list as checked today
    return pd.read_csv(p)


def _download_list(name: str) -> str:
    """Official list CSV from NSE (archive first, then niftyindices.com); '' if blocked."""
    for url in INDEX_LIST_URLS:
        try:
            r = session.get(url.format(name=name), timeout=30)
            if r.ok and _valid_list(r.text):
                return r.text
        except requests.RequestException:
            pass
    return ""


def update_bundled_lists() -> None:
    """Download the latest index lists into backtest/index_lists/ (run on a PC, then commit)."""
    BUNDLED_LISTS.mkdir(parents=True, exist_ok=True)
    for name in INDEX_LISTS:
        text = _download_list(name)
        if not text:
            raise SystemExit(f"{name}: download failed or blocked by every source")
        f = BUNDLED_LISTS / f"{name}.csv"
        old = f.read_text(encoding="utf-8") if f.exists() else ""
        before, after = _symbols(old), _symbols(text)
        f.write_text(text, encoding="utf-8")
        if not before:
            print(f"{name}: {len(after)} stocks saved")
        else:
            print(f"{name}: {len(after)} stocks; added {sorted(after - before) or '-'}, "
                  f"removed {sorted(before - after) or '-'}")


def build_universe(refresh: bool = False) -> dict[str, str]:
    """Return {symbol: instrument_key} for Nifty 200/500 stocks + ETFs + indices."""
    master = load_master(refresh)
    eq = {i["trading_symbol"]: i["instrument_key"] for i in master if i.get("segment") == "NSE_EQ"}
    uni: dict[str, str] = {}
    for name in INDEX_LISTS:
        for _, row in load_index_list(name, refresh).iterrows():  # ISIN key survives renames
            uni[row["Symbol"]] = f"NSE_EQ|{row['ISIN Code']}"
    for s in ETFS:
        if s in eq:
            uni[s] = eq[s]
        else:
            print(f"warn: ETF {s} not found in instrument master")
    uni.update(INDICES)
    return uni


def fetch(key: str, start: date, end: date) -> pd.DataFrame:
    rows = []
    to = end
    while to >= start:  # API allows ~10 years per call for daily candles
        frm = max(start, to - timedelta(days=365 * 9))
        url = HIST_URL.format(key=quote(key, safe=""), to=to.isoformat(), frm=frm.isoformat())
        for attempt in range(4):
            r = session.get(url, timeout=30)
            if r.status_code == 429:
                time.sleep(2 * (attempt + 1))
                continue
            break
        j = r.json()
        if j.get("status") != "success":
            raise RuntimeError(f"{key}: {j.get('errors')}")
        rows += j["data"]["candles"]
        to = frm - timedelta(days=1)
        time.sleep(0.15)
    if not rows:
        return pd.DataFrame()
    df = pd.DataFrame(rows, columns=["date", "open", "high", "low", "close", "volume", "oi"])
    df["date"] = pd.to_datetime(df["date"].str[:10])
    return df.drop(columns="oi").drop_duplicates("date").sort_values("date").set_index("date")


def download(start: date, refresh: bool = False) -> None:
    CANDLES.mkdir(parents=True, exist_ok=True)
    uni = build_universe(refresh)
    end = date.today()
    failed = []
    for i, (sym, key) in enumerate(uni.items(), 1):
        out = CANDLES / f"{sym}.csv"
        if out.exists() and not refresh:
            continue
        try:
            df = fetch(key, start, end)
            if df.empty:
                failed.append(sym)
                continue
            df.to_csv(out)
            print(f"[{i}/{len(uni)}] {sym}: {len(df)} bars from {df.index[0].date()}")
        except Exception as e:  # keep going; report at end
            failed.append(sym)
            print(f"[{i}/{len(uni)}] {sym}: FAILED {e}")
    pd.Series(uni).to_csv(DATA / "universe.csv", header=["instrument_key"])
    print(f"done. failed={failed}")


INTRADAY_URL = "https://api.upstox.com/v3/historical-candle/intraday/{key}/days/1"
HOLIDAY_URL = "https://api.upstox.com/v2/market/holidays"


def now_ist():
    from datetime import datetime, timezone
    return datetime.now(timezone.utc) + timedelta(hours=5, minutes=30)


def nse_holidays(refresh_days: int = 7) -> set[date]:
    """NSE trading holidays (Upstox public API), cached in data/holidays.json."""
    p = DATA / "holidays.json"
    fresh = p.exists() and (time.time() - p.stat().st_mtime) < refresh_days * 86400
    if not fresh:
        try:
            j = session.get(HOLIDAY_URL, timeout=20).json()
            days = sorted({h["date"] for h in j.get("data", [])
                           if h.get("holiday_type") == "TRADING_HOLIDAY"
                           and "NSE" in h.get("closed_exchanges", [])})
            old = json.loads(p.read_text()) if p.exists() else []
            p.write_text(json.dumps(sorted(set(old) | set(days))))
        except Exception as e:  # offline: fall back to cache / weekends only
            print(f"warn: could not refresh holidays: {e}")
    return {date.fromisoformat(x) for x in json.loads(p.read_text())} if p.exists() else set()


def is_trading_day(d: date, holidays: set[date] | None = None) -> bool:
    holidays = nse_holidays() if holidays is None else holidays
    return d.weekday() < 5 and d not in holidays


def next_trading_day(d: date, holidays: set[date] | None = None) -> date:
    holidays = nse_holidays() if holidays is None else holidays
    d = d + timedelta(days=1)
    while not is_trading_day(d, holidays):
        d += timedelta(days=1)
    return d


def _today_candle(key: str) -> pd.DataFrame:
    """Today's daily candle from the intraday endpoint (only valid after the close)."""
    j = session.get(INTRADAY_URL.format(key=quote(key, safe="")), timeout=30).json()
    rows = j.get("data", {}).get("candles", []) if j.get("status") == "success" else []
    if not rows:
        return pd.DataFrame()
    df = pd.DataFrame(rows, columns=["date", "open", "high", "low", "close", "volume", "oi"])
    df["date"] = pd.to_datetime(df["date"].str[:10])
    return df.drop(columns="oi").set_index("date")


def update(lists: tuple[str, ...] = ("nifty200",), extra: tuple[str, ...] = (),
           days_back: int = 15) -> list[str]:
    """Bring cached candles up to date. Re-downloads a symbol's full history when the
    overlap no longer matches (a split/bonus re-adjusted past prices). Returns problems."""
    master = load_master()
    eq = {i["trading_symbol"]: i["instrument_key"] for i in master if i.get("segment") == "NSE_EQ"}
    uni: dict[str, str] = {}
    for name in lists:
        for _, row in load_index_list(name).iterrows():
            uni[row["Symbol"]] = f"NSE_EQ|{row['ISIN Code']}"
    for s in ETFS:
        if s in eq:
            uni[s] = eq[s]
    uni.update(INDICES)
    known = pd.read_csv(DATA / "universe.csv", index_col=0)["instrument_key"].to_dict()
    for s in extra:  # e.g. holdings that have since left the index
        uni.setdefault(s, known.get(s) or eq.get(s))
    now = now_ist()
    today = now.date()
    after_close = is_trading_day(today) and (now.hour, now.minute) >= (15, 45)
    problems = []
    for sym, key in uni.items():
        if not key:
            problems.append(f"{sym}: no instrument key")
            continue
        out = CANDLES / f"{sym}.csv"
        try:
            old = pd.read_csv(out, index_col="date", parse_dates=True) if out.exists() else None
            if old is None or old.empty:
                new = fetch(key, date(2010, 1, 1), today)
            else:
                recent = fetch(key, old.index[-1].date() - timedelta(days=days_back), today)
                # the newest cached row may be a provisional morning candle (update_intraday);
                # its close was a 9:20 price, so leave it out of the corporate-action check
                overlap = old.index[:-1].intersection(recent.index)
                if len(overlap) and ((recent.loc[overlap, "close"] / old.loc[overlap, "close"] - 1)
                                     .abs().max() > 0.01):
                    print(f"{sym}: past prices re-adjusted (corporate action) -> full reload")
                    new = fetch(key, date(2010, 1, 1), today)
                else:
                    new = pd.concat([old[~old.index.isin(recent.index)], recent]).sort_index()
            if after_close:
                # always take the final candle after the close: today's row may already
                # exist as a provisional morning candle whose close is a 9:20 price
                tc = _today_candle(key)
                if not tc.empty and tc.index[-1].date() == today:
                    row = tc.loc[[tc.index[-1]]]
                    new = pd.concat([new[~new.index.isin(row.index)], row]).sort_index()
            new = new[~new.index.duplicated(keep="last")]
            new.to_csv(out)
            time.sleep(0.05)
        except Exception as e:
            problems.append(f"{sym}: {e}")
    return problems


def update_intraday(symbols: tuple[str, ...]) -> list[str]:
    """Upsert TODAY's forming candle for `symbols` (plus NIFTY50, which drives the
    trading calendar) from the intraday endpoint. Used by the paper/live MORNING leg:
    once the market is open the candle's OPEN is the real opening print, which is all
    the execution leg needs. High/low/close are provisional and get overwritten by the
    evening `update()` with the final daily candle, so this never corrupts the cache.
    Returns a list of problems (symbols with no intraday candle yet, etc.)."""
    master = load_master()
    eq = {i["trading_symbol"]: i["instrument_key"] for i in master if i.get("segment") == "NSE_EQ"}
    upath = DATA / "universe.csv"
    known = pd.read_csv(upath, index_col=0)["instrument_key"].to_dict() if upath.exists() else {}
    keys: dict[str, str] = {"NIFTY50": INDICES["NIFTY50"]}   # calendar driver must have today's row
    for s in symbols:
        k = known.get(s) or eq.get(s)
        if k:
            keys[s] = k
    today = now_ist().date()
    problems = []
    for sym, key in keys.items():
        try:
            tc = _today_candle(key)
            if tc.empty or tc.index[-1].date() != today:
                problems.append(f"{sym}: no intraday candle yet (market open after 9:15 IST?)")
                continue
            out = CANDLES / f"{sym}.csv"
            old = pd.read_csv(out, index_col="date", parse_dates=True) if out.exists() else pd.DataFrame()
            row = tc.loc[[tc.index[-1]]]
            new = pd.concat([old[~old.index.isin(row.index)], row]).sort_index()
            new = new[~new.index.duplicated(keep="last")]
            new.to_csv(out)
        except Exception as e:
            problems.append(f"{sym}: {e}")
    return problems


def load_prices(field: str = "close") -> pd.DataFrame:
    """Wide DataFrame (date x symbol) of one OHLCV field from the cache."""
    frames = {p.stem: pd.read_csv(p, index_col="date", parse_dates=True)[field]
              for p in CANDLES.glob("*.csv")}
    return pd.DataFrame(frames).sort_index()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", default="2010-01-01")
    ap.add_argument("--refresh", action="store_true")
    ap.add_argument("--update-lists", action="store_true",
                    help="download the latest Nifty 200/500 lists into backtest/index_lists/")
    a = ap.parse_args()
    if a.update_lists:
        update_bundled_lists()
    else:
        download(date.fromisoformat(a.start), a.refresh)
