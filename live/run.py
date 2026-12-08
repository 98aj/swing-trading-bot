"""LIVE trading — same two-leg cadence as paper, but real orders at the open.

    EVENING (after 4 pm IST):  python -m live.run plan
        Reads the strategy's queued orders from paper_trading/state.json (the single
        source of truth for "what to trade next") and writes a concrete order plan to
        live/orders/<next-trading-day>.json, sized from your live capital.

    MORNING (NSE pre-open, ~9:02 IST):  python -m live.run execute [--live]
        Places the planned orders as MARKET orders so they fill at the open.
        WITHOUT --live it is a DRY RUN: it prints exactly what it would send and sends
        nothing. WITH --live it sends real orders to Upstox. Fills are read back and
        written to live/fills/<today>.json.

Prerequisites (see live/README.md): a valid Upstox access token in .env (they expire
daily ~03:30 IST), the account funded, and — for order placement — Upstox API access
from the whitelisted static IP. Run `python -m live.run check` to verify auth + funds.

This is a reviewed scaffold. Run it in DRY RUN for several sessions and compare its plan
to the paper account before ever passing --live.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import date
from pathlib import Path

import pandas as pd

from backtest.data import (CANDLES, load_master, nse_holidays, next_trading_day,
                           now_ist, is_trading_day)
from live.broker import Upstox

ROOT = Path(__file__).resolve().parent.parent
PAPER_STATE = ROOT / "paper_trading" / "state.json"
ORDERS = ROOT / "live" / "orders"
FILLS = ROOT / "live" / "fills"
BUFFER = 0.005   # size buys ~0.5% above the last close so an up-gap open still fits the slot


def _tokens(symbols) -> dict[str, str]:
    """Resolve trading symbols to Upstox instrument tokens (from the cached universe)."""
    up = ROOT / "data" / "universe.csv"
    known = pd.read_csv(up, index_col=0)["instrument_key"].to_dict() if up.exists() else {}
    missing = [s for s in symbols if s not in known]
    if missing:
        eq = {i["trading_symbol"]: i["instrument_key"]
              for i in load_master() if i.get("segment") == "NSE_EQ"}
        for s in missing:
            if s in eq:
                known[s] = eq[s]
    return {s: known[s] for s in symbols if s in known}


def _last_close(sym: str) -> float | None:
    p = CANDLES / f"{sym}.csv"
    if not p.exists():
        return None
    return float(pd.read_csv(p, index_col="date", parse_dates=True)["close"].iloc[-1])


def cmd_plan(a):
    if not PAPER_STATE.exists():
        sys.exit("No strategy state. Run the paper evening leg first: python -m paper.trader daily")
    st = json.loads(PAPER_STATE.read_text(encoding="utf-8"))
    top_n = st["params"]["top_n"]
    # live capital: broker funds if reachable, else --capital, else paper capital
    cap = a.capital
    if cap is None:
        f = Upstox(dry_run=True).funds()
        cap = f if f > 0 else st["params"]["capital"]
    slot = cap / top_n
    syms = list({s for s, _ in st.get("pending_buy", [])}
                | set(st.get("pending_sell", {})) | set(st.get("pos", {})))
    tok = _tokens(syms)
    orders = []
    # sells first (exits / stops) so they free cash for the buys
    for sym, why in st.get("pending_sell", {}).items():
        if sym in st.get("pos", {}) and sym in tok:
            orders.append({"symbol": sym, "side": "SELL", "qty": int(st["pos"][sym]["qty"]),
                           "instrument_token": tok[sym], "ref_price": _last_close(sym),
                           "product": "D", "reason": why})
    for sym, _alloc in st.get("pending_buy", []):
        px = _last_close(sym)
        if not px or sym not in tok:
            continue
        qty = int(slot // (px * (1 + BUFFER)))
        if qty > 0:
            orders.append({"symbol": sym, "side": "BUY", "qty": qty,
                           "instrument_token": tok[sym], "ref_price": px,
                           "product": "D", "reason": "entry"})
    for_date = next_trading_day(date.fromisoformat(st["last_date"][:10]), nse_holidays())
    ORDERS.mkdir(parents=True, exist_ok=True)
    out = ORDERS / f"{for_date}.json"
    plan = {"for_date": str(for_date), "decided_on": st["last_date"][:10],
            "live_capital": round(cap, 2), "slot_value": round(slot, 2), "orders": orders}
    out.write_text(json.dumps(plan, indent=2), encoding="utf-8")
    notion = sum(o["qty"] * (o["ref_price"] or 0) for o in orders if o["side"] == "BUY")
    print(f"Planned {len(orders)} orders for {for_date} open (capital ₹{cap:,.0f}, "
          f"buy notional ≈₹{notion:,.0f}). Written to {out}")
    for o in orders:
        print(f"  {o['side']:4} {o['qty']:>4} {o['symbol']:<12} ~₹{o['ref_price'] or 0:,.2f} ({o['reason']})")


def cmd_execute(a):
    today = now_ist().date()
    if not is_trading_day(today, nse_holidays()):
        print(f"{today} is not a trading day; nothing to execute.")
        return
    plan_path = ORDERS / f"{today}.json"
    if not plan_path.exists():
        sys.exit(f"No order plan for {today}. Run `python -m live.run plan` the evening before.")
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    if plan.get("for_date") != str(today):
        sys.exit(f"Plan is for {plan.get('for_date')}, not today ({today}). Aborting.")
    orders = plan["orders"]
    mode = "LIVE — SENDING REAL ORDERS" if a.live else "DRY RUN — no orders will be sent"
    print(f"=== {today} execute · {mode} ===")

    br = Upstox(dry_run=not a.live)
    ok, who = br.check_auth()
    print(f"Auth: {'OK (' + who + ')' if ok else 'FAILED — ' + who}")
    if a.live and not ok:
        sys.exit("Refusing to send live orders without a valid token. Refresh it (see README).")
    funds = br.funds()
    buy_notional = sum(o["qty"] * (o["ref_price"] or 0) for o in orders if o["side"] == "BUY")
    print(f"Funds available: ₹{funds:,.0f}" if funds >= 0 else "Funds: unreadable")
    if a.live and funds >= 0 and buy_notional > funds:
        sys.exit(f"Buy notional ₹{buy_notional:,.0f} exceeds available funds ₹{funds:,.0f}. Aborting.")

    results = []
    for o in sorted(orders, key=lambda x: x["side"] != "SELL"):   # sells before buys
        res = br.place_order(o["instrument_token"], o["side"], o["qty"], product=o["product"])
        results.append({**o, "result": res})
        oid = res.get("order_id") or ("DRY" if res.get("dry_run") else "FAILED")
        print(f"  {o['side']:4} {o['qty']:>4} {o['symbol']:<12} -> {oid}")
        time.sleep(0.2)

    # reconcile: read back fills (real mode only; dry run has no order ids)
    if a.live:
        time.sleep(5)
        for r in results:
            oid = r["result"].get("order_id")
            if oid:
                r["fill"] = br.order_status(oid)
    FILLS.mkdir(parents=True, exist_ok=True)
    fp = FILLS / f"{today}.json"
    fp.write_text(json.dumps({"mode": "live" if a.live else "dry_run", "orders": results},
                             indent=2, default=str), encoding="utf-8")
    print(f"\nWritten to {fp}")
    if not a.live:
        print("This was a DRY RUN. Re-run with --live to send real orders.")


def cmd_check(a):
    br = Upstox(dry_run=True)
    ok, who = br.check_auth()
    print(f"Token: {'valid — ' + who if ok else 'INVALID — ' + who}")
    if ok:
        print(f"Funds available: ₹{br.funds():,.0f}")
        print(f"Open positions: {len(br.positions())} · holdings: {len(br.holdings())}")
    print("Reminder: Upstox tokens expire daily ~03:30 IST; refresh before the morning run.")


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    pl = sub.add_parser("plan", help="evening: snapshot the strategy's next orders, sized for live capital")
    pl.add_argument("--capital", type=float, help="live capital to size from (default: broker funds, else paper)")
    ex = sub.add_parser("execute", help="morning: place the planned orders at the open")
    ex.add_argument("--live", action="store_true", help="SEND REAL ORDERS (default is a dry run)")
    sub.add_parser("check", help="verify the Upstox token, funds and positions")
    a = ap.parse_args()
    {"plan": cmd_plan, "execute": cmd_execute, "check": cmd_check}[a.cmd](a)


if __name__ == "__main__":
    main()
