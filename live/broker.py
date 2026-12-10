"""Thin Upstox REST client for LIVE order placement.

SAFETY
------
- `place_order` does nothing but log unless the client was built with dry_run=False.
  The `live.run` CLI only sets dry_run=False when you pass --live, so real orders are
  never sent by accident.
- Read methods (funds, positions, holdings, order_status) are always real: they are safe
  and you want them for reconciliation even in a dry run.
- Credentials come from the project .env (UPSTOX_ACCESS_TOKEN). Upstox access tokens
  EXPIRE DAILY at ~03:30 IST, so a fresh token must be present before the morning run.
  See live/README.md for the daily token refresh.

Nothing here is specific to a strategy; it just talks to the broker.
"""
from __future__ import annotations

import json
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
BASE = "https://api.upstox.com/v2"


class BrokerError(RuntimeError):
    """Upstox answered with an error (expired token, static-IP block UDAPI1221, ...)."""


def load_env() -> dict[str, str]:
    """Minimal .env reader (no dependency). Returns {} if the file is missing."""
    env: dict[str, str] = {}
    p = ROOT / ".env"
    if p.exists():
        for line in p.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip().strip('"').strip("'")
    return env


class Upstox:
    def __init__(self, dry_run: bool = True, token: str | None = None):
        self.dry_run = dry_run
        env = load_env()
        self.token = token or env.get("UPSTOX_ACCESS_TOKEN", "")
        self.s = requests.Session()
        self.s.headers.update({"Accept": "application/json",
                               "Authorization": f"Bearer {self.token}"})

    # -- helpers -----------------------------------------------------------
    def _get(self, path: str, **params) -> dict:
        r = self.s.get(f"{BASE}{path}", params=params, timeout=30)
        try:
            return r.json()
        except ValueError:
            return {"status": "error", "errors": [f"HTTP {r.status_code}: not JSON"]}

    def _data(self, path: str, **params):
        """GET and return `data`, raising BrokerError on any Upstox error, so an auth or
        static-IP failure is never mistaken for an empty account."""
        j = self._get(path, **params)
        if j.get("status") != "success":
            raise BrokerError(str(j.get("errors") or j))
        return j.get("data")

    def check_auth(self) -> tuple[bool, str]:
        """Is the access token present and valid today? (tokens expire ~03:30 IST daily)."""
        if not self.token:
            return False, "no UPSTOX_ACCESS_TOKEN in .env"
        try:
            return True, (self._data("/user/profile") or {}).get("user_name", "ok")
        except BrokerError as e:
            return False, str(e)

    # -- reads (always real; raise BrokerError on failure) -----------------
    def funds(self) -> float:
        """Available cash for the equity (SEC) segment."""
        return float(self._data("/user/get-funds-and-margin", segment="SEC")["equity"]["available_margin"])

    def positions(self) -> list[dict]:
        return self._data("/portfolio/short-term-positions") or []

    def holdings(self) -> list[dict]:
        return self._data("/portfolio/long-term-holdings") or []

    def holdings_book(self) -> dict[str, dict]:
        """{instrument_token: {"qty", "last_price"}} for delivery holdings.
        NOTE (unverified against Upstox docs): it is not documented whether `quantity`
        already includes shares bought yesterday (`t1_quantity`). Taking the larger of the
        two is right under either meaning for a position bought in one go, as this
        strategy does. `live.run reconcile` shows what actually filled."""
        book = {}
        for h in self.holdings():
            qty = max(int(h.get("quantity") or 0), int(h.get("t1_quantity") or 0))
            if h.get("instrument_token") and qty > 0:
                book[h["instrument_token"]] = {
                    "qty": qty, "last_price": float(h.get("last_price") or h.get("close_price") or 0)}
        return book

    def order_status(self, order_id: str) -> dict:
        return self._data("/order/details", order_id=order_id) or {}

    # -- the one write -----------------------------------------------------
    def place_order(self, instrument_token: str, side: str, qty: int,
                    product: str = "D", tag: str = "swingbot", amo: bool = False) -> dict:
        """Place a MARKET order (DAY). In the NSE pre-open window a market order joins
        the opening auction and fills at the opening price. amo=True places it as an
        After-Market Order (Upstox window ~4:05 pm–midnight IST for equity; not allowed
        for ETFs), which the exchange receives at the next pre-open. Returns a dict with
        order_id (or a dry-run marker). Never sends unless dry_run is False."""
        body = {"quantity": int(qty), "product": product, "validity": "DAY", "price": 0,
                "tag": tag, "instrument_token": instrument_token, "order_type": "MARKET",
                "transaction_type": side.upper(), "disclosed_quantity": 0,
                "trigger_price": 0, "is_amo": bool(amo)}
        if self.dry_run:
            return {"dry_run": True, "order_id": None, "sent": body}
        r = self.s.post(f"{BASE}/order/place", data=json.dumps(body),
                        headers={"Content-Type": "application/json"}, timeout=30)
        try:
            j = r.json()
        except ValueError:
            j = {"status": "error", "errors": [f"HTTP {r.status_code}: not JSON"]}
        oid = (j.get("data") or {}).get("order_id")
        return {"dry_run": False, "order_id": oid, "response": j}
