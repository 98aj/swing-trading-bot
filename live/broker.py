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
    def _get(self, path: str, **params):
        r = self.s.get(f"{BASE}{path}", params=params, timeout=30)
        return r.json()

    def check_auth(self) -> tuple[bool, str]:
        """Is the access token present and valid today? (tokens expire ~03:30 IST daily)."""
        if not self.token:
            return False, "no UPSTOX_ACCESS_TOKEN in .env"
        j = self._get("/user/profile")
        if j.get("status") == "success":
            return True, j.get("data", {}).get("user_name", "ok")
        return False, str(j.get("errors") or j)

    # -- reads (always real) ----------------------------------------------
    def funds(self) -> float:
        """Available cash for the equity (SEC) segment, or -1 if it can't be read."""
        j = self._get("/user/get-funds-and-margin", segment="SEC")
        try:
            return float(j["data"]["equity"]["available_margin"])
        except Exception:
            return -1.0

    def positions(self) -> list[dict]:
        return self._get("/portfolio/short-term-positions").get("data", []) or []

    def holdings(self) -> list[dict]:
        return self._get("/portfolio/long-term-holdings").get("data", []) or []

    def order_status(self, order_id: str) -> dict:
        return self._get("/order/details", order_id=order_id).get("data", {}) or {}

    # -- the one write -----------------------------------------------------
    def place_order(self, instrument_token: str, side: str, qty: int,
                    product: str = "D", tag: str = "swingbot") -> dict:
        """Place a MARKET order (DAY). In the NSE pre-open window a market order joins
        the opening auction and fills at the opening price. Returns a dict with
        order_id (or a dry-run marker). Never sends unless dry_run is False."""
        body = {"quantity": int(qty), "product": product, "validity": "DAY", "price": 0,
                "tag": tag, "instrument_token": instrument_token, "order_type": "MARKET",
                "transaction_type": side.upper(), "disclosed_quantity": 0,
                "trigger_price": 0, "is_amo": False}
        if self.dry_run:
            return {"dry_run": True, "order_id": None, "sent": body}
        r = self.s.post(f"{BASE}/order/place", data=json.dumps(body),
                        headers={"Content-Type": "application/json"}, timeout=30)
        j = r.json()
        oid = (j.get("data") or {}).get("order_id")
        return {"dry_run": False, "order_id": oid, "response": j}
