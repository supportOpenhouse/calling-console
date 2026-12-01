"""Bolna wallet vs the cost of a round of dials.

Units: Bolna's `GET /user/me` wallet and an execution's `total_cost` (our call.cost) are both CENTS (USD). Checked
1 Dec 2026: the API said wallet 4836.706 while the Bolna dashboard showed $48.37; Nov's call.cost sum matched the
dashboard's $380.80.

Every dial goes through redial.create_round, which calls `require` before it claims a lead:
  - after a balance-low auto-pause (sync.pause_for_balance_low stores BALANCE_LOW = {at, wallet}) nothing dials until
    the wallet is above what it was then (a top-up); the first check that sees it higher clears the flag;
  - a round whose projected cost (dials x the agent's average cost per dialled call, last COST_LOOKBACK) is more than
    the wallet is refused, naming how many dials the wallet covers.
"""
from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone

from . import bolna
from .classify import NOT_DIALED_STATUSES
from .errors import ApiError
from .settings_store import get_setting, set_setting

BALANCE_LOW = "bolnaBalanceLow"  # {at: ISO UTC, wallet: cents} while dialling is blocked after a balance-low pause
COST_LOOKBACK = timedelta(days=30)


class BudgetError(ApiError):
    """A round the wallet can't pay for (409). `info` is budget()'s dict."""

    def __init__(self, message: str, info: dict):
        super().__init__(409, message)
        self.info = info


def wallet_cents() -> float:
    w = bolna.get_user().get("wallet")
    if not isinstance(w, (int, float)):
        raise RuntimeError(f"Bolna /user/me has no numeric wallet: {w!r}")
    return float(w)


def cost_per_dial(conn, agent_id: str, now: datetime) -> float | None:
    """The agent's average cost (cents) per dialled call with a cost, over COST_LOOKBACK; None without history."""
    with conn.cursor() as cur:
        cur.execute("SELECT avg(cost) AS c FROM call WHERE agent_id = %s AND cost IS NOT NULL AND started_at >= %s "
                    "AND lower(status) <> ALL(%s)", (agent_id, now - COST_LOOKBACK, list(NOT_DIALED_STATUSES)))
        c = cur.fetchone()["c"]
    return float(c) if c is not None else None


def budget(conn, agent_id: str, dials: int, now: datetime | None = None) -> dict:
    """Wallet, the agent's cost per dial, the projected cost of `dials`, how many dials the wallet covers, and the
    balance-low block (if any). All money in cents. Clears the block once the wallet is above its stored value."""
    now = now or datetime.now(timezone.utc)
    wallet = wallet_cents()
    per = cost_per_dial(conn, agent_id, now)
    low = get_setting(conn, BALANCE_LOW)
    if low is not None and wallet > low["wallet"]:
        set_setting(conn, BALANCE_LOW, None)
        conn.commit()
        low = None
    return {"wallet": wallet, "per_dial": per, "dials": dials,
            "projected": per * dials if per is not None else None,
            "affordable": math.floor(wallet / per) if per else None, "blocked_since": low["at"] if low else None}


def usd(cents: float) -> str:
    return f"${cents / 100:,.2f}"


def require(conn, agent_id: str, dials: int, now: datetime | None = None) -> dict:
    """budget(), raising BudgetError when the balance-low block holds or the round costs more than the wallet."""
    b = budget(conn, agent_id, dials, now)
    if b["blocked_since"]:
        raise BudgetError(f"Bolna balance is low ({usd(b['wallet'])}): dialling is paused since a call was refused at "
                          f"{b['blocked_since']}. Top up Bolna, then try again.", b)
    if b["projected"] is not None and b["projected"] > b["wallet"]:
        raise BudgetError(f"{dials:,} dials would cost about {usd(b['projected'])} ({b['per_dial']:.2f}¢ a dial) but the "
                          f"Bolna balance is {usd(b['wallet'])}: about {b['affordable']:,} dials fit. Lower the cap "
                          f"(or pick fewer leads) to {b['affordable']:,}, or top up Bolna.", b)
    return b
