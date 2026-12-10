"""LIVE trading — same strategy and two-leg cadence as paper, but real Upstox orders.

    EVENING (after the paper evening run):  python -m live.run plan
        Reads the strategy's decision from paper_trading/state.json (the single source of
        truth for "what to trade next"), sizes it for YOUR live account, and writes
        live/orders/<next-trading-day>.json. Sends nothing.

    Then place the orders, either way:
      a) EVENING, as After-Market Orders (recommended — no morning token needed):
            python -m live.run execute --amo [--live]
         Run 4:05 pm–midnight IST. Stocks go in as AMOs and reach the exchange at the
         next pre-open. ETF orders (the gold/cash sleeve) can't be AMOs, so they wait
         for the morning run below.
      b) MORNING, in the pre-open (~9:02 IST):
            python -m live.run execute [--live]
         Places whatever hasn't been sent yet (everything, if you skipped the AMO run).

    AFTER THE OPEN (~9:30 IST):  python -m live.run reconcile
        Reads back what actually filled and at what price.

Without --live every `execute` is a DRY RUN: it prints exactly what it would send and
sends nothing. The scheduled scripts never pass --live; they send real orders only when
.env contains the line LIVE_TRADING=yes (the single on/off switch). `execute` never sends the same order twice for a day, so running it
again (or running both a and b) is safe.

Sizing: the paper account's orders are scaled by (live account value / paper account
value), and sells use the quantity you actually hold at Upstox, so the live account
tracks the strategy even when its size differs from the paper account.

Prerequisites (see live/README.md): a valid Upstox token in .env (expires daily ~03:30
IST), Upstox API access from your whitelisted static IP, and a funded account.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import date
from pathlib import Path

import pandas as pd

from backtest.data import (CANDLES, ETFS, load_master, nse_holidays, next_trading_day,
                           now_ist, is_trading_day)
from live.broker import BrokerError, Upstox, load_env

ROOT = Path(__file__).resolve().parent.parent
PAPER_STATE = ROOT / "paper_trading" / "state.json"
ORDERS = ROOT / "live" / "orders"
FILLS = ROOT / "live" / "fills"
BUFFER = 0.005    # size buys ~0.5% above the last close so an up-gap open still fits the slot
SELL_HAIRCUT = 0.99   # count sell proceeds at 99% (costs + a down-gap) when budgeting buys


# --------------------------------------------------------------------- helpers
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


def _order(sym, side, qty, tok, px, reason):
    return {"symbol": sym, "side": side, "qty": int(qty), "instrument_token": tok,
            "ref_price": px, "product": "D", "reason": reason, "etf": sym in ETFS}


def _key(o) -> str:
    return f"{o['side']}:{o['symbol']}"


def _load_state_fresh(today: date, wait_min: float, allow_stale: bool) -> tuple[dict, bool]:
    """The paper state, once the paper evening run has closed `today`. Waits up to
    `wait_min` minutes for it (the two tasks are scheduled minutes apart)."""
    deadline = time.time() + wait_min * 60
    while True:
        if PAPER_STATE.exists():
            st = json.loads(PAPER_STATE.read_text(encoding="utf-8"))
            if st["last_date"][:10] == str(today) and not st.get("open_done"):
                return st, False
        if time.time() >= deadline:
            break
        time.sleep(30)
    if not PAPER_STATE.exists():
        sys.exit("No strategy state. Run the paper evening leg first: python -m paper.trader daily")
    st = json.loads(PAPER_STATE.read_text(encoding="utf-8"))
    msg = (f"Paper account was last closed on {st['last_date'][:10]}, not today ({today}) — "
           "the paper evening run (python -m paper.trader daily) hasn't finished today.")
    if not allow_stale:
        sys.exit(msg + " Not planning from old decisions. (Testing? add --allow-stale.)")
    print("WARNING: " + msg + " Planning anyway (--allow-stale); `execute --live` will refuse this plan.")
    return st, True


# ------------------------------------------------------------------------ plan
def cmd_plan(a):
    today = now_ist().date()
    holidays = nse_holidays()
    if not is_trading_day(today, holidays) and not a.allow_stale:
        print(f"{today} is not a trading day; nothing to plan.")
        return
    st, stale = _load_state_fresh(today, 0 if a.allow_stale else a.wait, a.allow_stale)
    prm = st["params"]
    paper_eq = float(st["equity"][-1][1]) if st.get("equity") else float(prm["capital"])
    paper_pos = st.get("pos", {})
    sleeves = {s for s in (prm.get("risk_on_sleeve"), prm.get("risk_off_sleeve")) if s}
    tgt = st.get("sleeve_target")

    syms = ({s for s, _ in st.get("pending_buy", [])} | set(st.get("pending_sell", {}))
            | set(paper_pos) | sleeves)
    tok = _tokens(syms)
    unresolved = sorted(s for s in syms if s not in tok)
    if unresolved:
        print("WARNING: no Upstox instrument for:", ", ".join(unresolved), "(skipped)")

    # --- your real account: cash + holdings, straight from Upstox
    try:
        br = Upstox(dry_run=True)
        free = br.funds()
        book = br.holdings_book()
        broker_ok = True
    except BrokerError as e:
        broker_ok, free, book = False, None, {}
        print(f"WARNING: could not read your Upstox account ({e}).\n"
              "  Sizing from --capital / the paper account instead. `execute --live` will refuse "
              "this plan — run `plan` on the whitelisted machine with a valid token.")
    if broker_ok:
        held_val = sum(b["qty"] * (b["last_price"] or 0) for b in book.values())
        live_eq = free + held_val
        src = "Upstox (cash + holdings)"
        if a.capital:
            print(f"note: --capital ignored; using your real Upstox account value ₹{live_eq:,.0f}")
    else:
        live_eq = a.capital or paper_eq
        src = "--capital" if a.capital else "paper account (fallback)"
        free = live_eq * (float(st["cash"]) / paper_eq)
    scale = live_eq / paper_eq

    def live_qty(sym):   # what you actually hold (paper qty if Upstox is unreadable)
        if broker_ok:
            return book.get(tok.get(sym), {}).get("qty", 0)
        return int(paper_pos.get(sym, {}).get("qty", 0))

    orders, skipped = [], []
    # 1) sells: exits and stops — whole live position
    for sym, why in st.get("pending_sell", {}).items():
        q = live_qty(sym)
        if sym in tok and q > 0:
            orders.append(_order(sym, "SELL", q, tok[sym], _last_close(sym), why))
        elif sym in paper_pos:
            skipped.append(f"SELL {sym}: not held in your Upstox account")
    # 2) sleeve exits / trims (mirrors the engine's open leg)
    tgt_sym, tgt_val = (tgt[0], float(tgt[1]) * scale) if tgt else (None, 0.0)
    min_sleeve = max(0.25 * tgt_val, 5000 * scale)
    if tgt:
        for s in sleeves:
            q, px = live_qty(s), _last_close(s)
            if q <= 0 or s not in tok or not px:
                continue
            if s != tgt_sym or tgt_val <= 0:
                orders.append(_order(s, "SELL", q, tok[s], px, "sleeve exit"))
            elif q * px - tgt_val > min_sleeve:
                orders.append(_order(s, "SELL", int((q * px - tgt_val) // px), tok[s], px, "sleeve trim"))
    # 3) buys, scaled to the live account and kept within cash + sell proceeds
    budget = free + sum(o["qty"] * (o["ref_price"] or 0) * SELL_HAIRCUT
                        for o in orders if o["side"] == "SELL")
    for sym, alloc in st.get("pending_buy", []):
        px = _last_close(sym)
        if sym not in tok or not px:
            continue
        if live_qty(sym) > 0:
            skipped.append(f"BUY {sym}: already held in your Upstox account")
            continue
        want = alloc * scale
        spend = min(want, budget - 200)
        qty = int(spend // (px * (1 + BUFFER)))
        if qty <= 0 or qty * px < 0.25 * want:
            skipped.append(f"BUY {sym}: not enough cash (needs ≈₹{want:,.0f}, have ≈₹{max(budget, 0):,.0f})")
            continue
        orders.append(_order(sym, "BUY", qty, tok[sym], px, "entry"))
        budget -= qty * px * (1 + BUFFER)
    # 4) sleeve top-up with what is left
    if tgt_sym and tgt_val > 0 and tgt_sym in tok and _last_close(tgt_sym):
        px = _last_close(tgt_sym)
        sold = sum(o["qty"] for o in orders if o["symbol"] == tgt_sym and o["side"] == "SELL")
        need = min(tgt_val - (live_qty(tgt_sym) - sold) * px, budget - 500)
        if need > min_sleeve:
            qty = int(need // (px * 1.002))
            if qty > 0:
                orders.append(_order(tgt_sym, "BUY", qty, tok[tgt_sym], px, "sleeve"))

    for_date = next_trading_day(date.fromisoformat(st["last_date"][:10]), holidays)
    ORDERS.mkdir(parents=True, exist_ok=True)
    out = ORDERS / f"{for_date}.json"
    plan = {"for_date": str(for_date), "decided_on": st["last_date"][:10],
            "broker_ok": broker_ok, "stale": stale, "capital_source": src,
            "live_value": round(live_eq, 2), "paper_value": round(paper_eq, 2),
            "scale": round(scale, 4), "orders": orders, "skipped": skipped}
    out.write_text(json.dumps(plan, indent=2), encoding="utf-8")
    buys = sum(o["qty"] * (o["ref_price"] or 0) for o in orders if o["side"] == "BUY")
    print(f"Planned {len(orders)} orders for the {for_date} open.\n"
          f"  Live account ₹{live_eq:,.0f} ({src}) vs paper ₹{paper_eq:,.0f} → scale {scale:.2f}; "
          f"buys ≈₹{buys:,.0f}")
    for o in orders:
        print(f"  {o['side']:4} {o['qty']:>5} {o['symbol']:<12} ~₹{o['ref_price'] or 0:,.2f}  ({o['reason']})")
    for s in skipped:
        print(f"  skipped: {s}")
    print(f"Written to {out}")


# --------------------------------------------------------------------- execute
def _fills_path(d, live: bool) -> Path:
    return FILLS / (f"{d}.json" if live else f"{d}.dryrun.json")


def cmd_execute(a):
    now = now_ist()
    today, holidays = now.date(), nse_holidays()
    if a.amo:
        # evening: place tomorrow's plan as After-Market Orders
        if not ((now.hour, now.minute) >= (16, 5)):
            sys.exit("AMO orders can be placed from 4:05 pm to midnight IST. Run this in the evening.")
        for_date = next_trading_day(today, holidays)
    else:
        if not is_trading_day(today, holidays):
            print(f"{today} is not a trading day; nothing to execute.")
            return
        if (now.hour, now.minute) >= (15, 30):
            sys.exit("The market is closed. For tomorrow's orders use: execute --amo")
        for_date = today
    plan_path = ORDERS / f"{for_date}.json"
    if not plan_path.exists():
        sys.exit(f"No order plan for {for_date}. Run `python -m live.run plan` after the paper evening run.")
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    if plan.get("for_date") != str(for_date):
        sys.exit(f"Plan is for {plan.get('for_date')}, not {for_date}. Aborting.")
    if a.live and (not plan.get("broker_ok") or plan.get("stale")):
        sys.exit("This plan was not sized from your real Upstox account (or was made from an old "
                 "paper state). Re-run `plan` on the whitelisted machine before sending live orders.")

    mode = "LIVE — SENDING REAL ORDERS" if a.live else "DRY RUN — no orders will be sent"
    kind = "AMO (after-market)" if a.amo else "at the open"
    print(f"=== orders for {for_date} · {kind} · {mode} ===")
    br = Upstox(dry_run=not a.live)
    ok, who = br.check_auth()
    print(f"Auth: {'OK (' + who + ')' if ok else 'FAILED — ' + who}")
    if a.live and not ok:
        sys.exit("Refusing to send live orders without a valid token. Refresh it (see live/README.md).")

    # never send the same order twice for a day
    fp = _fills_path(for_date, a.live)
    rec = json.loads(fp.read_text(encoding="utf-8")) if fp.exists() else {"for_date": str(for_date), "orders": {}}
    sent = {k for k, r in rec["orders"].items() if r.get("order_id") or r.get("dry_run")}

    # fresh view of the account: sell what you really hold; fund buys from cash + sells
    try:
        book, free = br.holdings_book(), br.funds()
        print(f"Cash available: ₹{free:,.0f}")
    except BrokerError as e:
        if a.live:
            sys.exit(f"Can't read your Upstox account ({e}). Not sending orders blind.")
        book, free = None, None
        print(f"(dry run) Upstox account unreadable — {e}. Showing the plan as-is.")

    todo, notes = [], []
    for o in plan["orders"]:
        if _key(o) in sent:
            notes.append(f"{_key(o)} already sent")
            continue
        if a.amo and o["etf"]:
            notes.append(f"{_key(o)} is an ETF (no AMO) — the morning run places it")
            continue
        o = dict(o)
        if o["side"] == "SELL" and book is not None:
            held = book.get(o["instrument_token"], {}).get("qty", 0)
            if held <= 0:
                notes.append(f"{_key(o)} skipped: not held")
                continue
            o["qty"] = min(o["qty"], held)
        todo.append(o)
    if book is not None and free is not None:
        budget = free + sum(o["qty"] * (o["ref_price"] or 0) * SELL_HAIRCUT
                            for o in plan["orders"] if o["side"] == "SELL")
        for o in [o for o in todo if o["side"] == "BUY"]:
            cost = o["qty"] * (o["ref_price"] or 0)
            if cost > budget * 1.02:   # sizing is clearly off — don't overspend
                todo.remove(o)
                notes.append(f"{_key(o)} skipped: ₹{cost:,.0f} exceeds remaining budget ₹{budget:,.0f}")
            else:
                budget -= cost

    for o in sorted(todo, key=lambda x: x["side"] != "SELL"):   # sells before buys
        res = br.place_order(o["instrument_token"], o["side"], o["qty"],
                             product=o["product"], amo=a.amo)
        oid = res.get("order_id") or ("DRY" if res.get("dry_run") else "FAILED")
        rec["orders"][_key(o)] = {**o, **res, "amo": a.amo, "at": now.isoformat(timespec="seconds")}
        print(f"  {o['side']:4} {o['qty']:>5} {o['symbol']:<12} -> {oid}")
        if oid == "FAILED":
            print(f"      {res.get('response')}")
        time.sleep(0.2)
    for n in notes:
        print(f"  note: {n}")
    if not todo:
        print("  Nothing to send.")
    FILLS.mkdir(parents=True, exist_ok=True)
    fp.write_text(json.dumps(rec, indent=2, default=str), encoding="utf-8")
    print(f"\nWritten to {fp}")
    if a.live:
        print("Check what filled after ~9:30 IST:  python -m live.run reconcile")
    else:
        print("This was a DRY RUN. Add --live to send real orders.")


# ------------------------------------------------------------------- reconcile
def cmd_reconcile(a):
    d = a.date or str(now_ist().date())
    fp = _fills_path(d, True)
    if not fp.exists():
        print(f"No live orders recorded for {d} (dry-run days have nothing to reconcile).")
        return
    rec = json.loads(fp.read_text(encoding="utf-8"))
    br = Upstox(dry_run=True)
    print(f"=== fills for {d} ===")
    for k, r in rec["orders"].items():
        oid = r.get("order_id")
        if not oid:
            print(f"  {k:<22} not placed")
            continue
        try:
            s = br.order_status(oid)
        except BrokerError as e:
            print(f"  {k:<22} {oid}: can't read ({e})")
            continue
        r["status"] = {x: s.get(x) for x in ("status", "filled_quantity", "average_price", "status_message")}
        print(f"  {k:<22} {s.get('status')}: {s.get('filled_quantity')}/{r['qty']} "
              f"@ {s.get('average_price')}  {s.get('status_message') or ''}")
    fp.write_text(json.dumps(rec, indent=2, default=str), encoding="utf-8")


# ----------------------------------------------------------------------- check
def cmd_check(a):
    br = Upstox(dry_run=True)
    ok, who = br.check_auth()
    print(f"Token: {'valid — ' + who if ok else 'INVALID — ' + who}")
    if ok:
        try:
            book = br.holdings_book()
            print(f"Cash available: ₹{br.funds():,.0f} · holdings: {len(book)} · "
                  f"open positions: {len(br.positions())}")
        except BrokerError as e:
            print(f"Account unreadable: {e}")
    print("Reminder: Upstox tokens expire daily ~03:30 IST.")


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    pl = sub.add_parser("plan", help="evening: size the strategy's next orders for your live account")
    pl.add_argument("--capital", type=float, help="account value to size from if Upstox can't be read")
    pl.add_argument("--wait", type=float, default=20, help="minutes to wait for the paper evening run (default 20)")
    pl.add_argument("--allow-stale", action="store_true", help="testing: plan even from an old paper state")
    ex = sub.add_parser("execute", help="place the planned orders (dry run unless --live)")
    ex.add_argument("--live", action="store_true", help="SEND REAL ORDERS (default is a dry run)")
    ex.add_argument("--amo", action="store_true", help="evening: place tomorrow's stock orders as AMOs")
    rc = sub.add_parser("reconcile", help="after the open: read back what filled")
    rc.add_argument("--date", help="YYYY-MM-DD (default today)")
    sub.add_parser("check", help="verify the Upstox token, cash and holdings")
    a = ap.parse_args()
    if a.cmd == "execute" and not a.live and load_env().get("LIVE_TRADING", "").strip().lower() == "yes":
        a.live = True   # the one switch for scheduled runs: LIVE_TRADING=yes in .env
    {"plan": cmd_plan, "execute": cmd_execute, "reconcile": cmd_reconcile, "check": cmd_check}[a.cmd](a)


if __name__ == "__main__":
    main()
