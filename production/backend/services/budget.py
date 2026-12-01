"""Bolna wallet vs the cost of a round of dials.

Units: Bolna's `GET /user/me` wallet and an execution's `total_cost` (our call.cost) are both CENTS (USD). Checked
1 Dec 2026: the API said wallet 4836.706 while the Bolna dashboard showed $48.37; Nov's call.cost sum matched the
dashboard's $380.80.

Every dial goes through redial.create_round, which calls `allowed_dials` before it claims a lead:
  - after a balance-low auto-pause (sync.pause_for_balance_low stores BALANCE_LOW = {at, wallet}) nothing dials until
    the wallet is above what it was then (a top-up); the first check that sees it higher clears the flag;
  - a round whose projected cost (dials x the agent's average cost per dialled call, last COST_LOOKBACK) is more than
    the wallet goes out in chunks: only the dials the wallet covers now; the rest stay PENDING and the sync starts
    the next chunk (redial.maybe_next_chunk) when there is budget again. Not one dial covered -> refused.
"""
from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone

from . import bolna
from .classify import dialled_sql
from .errors import ApiError
from .ist import fmt_ist
from .settings_store import get_setting, set_setting

BALANCE_LOW = "bolnaBalanceLow"  # {at: ISO UTC, wallet: cents} while dialling is blocked after a balance-low pause
COST_LOOKBACK = timedelta(days=30)


class BudgetError(ApiError):
    """A round the wallet can't pay for (409). `info` is budget()'s dict; `code` tells the UI which case it is
    ("blocked", "too_low", "over_budget" = start again with chunked=true)."""

    def __init__(self, message: str, info: dict, code: str = "blocked"):
        super().__init__(409, message, {"code": code, "budget": info})
        self.info = info


def wallet_cents() -> float:
    w = bolna.get_user().get("wallet")
    if not isinstance(w, (int, float)):
        raise RuntimeError(f"Bolna /user/me has no numeric wallet: {w!r}")
    return float(w)


def cost_per_dial(conn, agent_id: str, now: datetime) -> float | None:
    """The agent's average cost (cents) per dialled call with a cost, over COST_LOOKBACK; None without history."""
    with conn.cursor() as cur:
        cond, params = dialled_sql("k")
        cur.execute("SELECT avg(k.cost) AS c FROM call k WHERE k.agent_id = %s AND k.cost IS NOT NULL "
                    f"AND k.started_at >= %s AND {cond}", (agent_id, now - COST_LOOKBACK, *params))
        c = cur.fetchone()["c"]
    return float(c) if c is not None else None


def budget(conn, agent_id: str, dials: int, now: datetime | None = None) -> dict:
    """Wallet, the agent's cost per dial, the projected cost of `dials`, how many dials the wallet covers, and the
    balance-low block (if any). All money in cents. Clears the block once the wallet is above its stored value."""
    now = now or datetime.now(timezone.utc)
    wallet = wallet_cents()
    per = cost_per_dial(conn, agent_id, now)
    low = get_setting(conn, BALANCE_LOW)
    if low is not None and wallet > low["wallet"]:  # topped up: unblock
        set_setting(conn, BALANCE_LOW, None)
        conn.commit()
        low = None
    return {"wallet": wallet, "per_dial": per, "dials": dials,
            "projected": per * dials if per is not None else None,
            "affordable": math.floor(wallet / per) if per else None,
            "blocked_since": fmt_ist(datetime.fromisoformat(low["at"])) + " IST" if low else None}


def note_refusal(conn, wallet: float, now: datetime) -> None:
    """Bolna refused a call for low balance with `wallet` (cents) now: block dialling until a top-up (BALANCE_LOW).
    Does not commit."""
    if get_setting(conn, BALANCE_LOW) is None:
        set_setting(conn, BALANCE_LOW, {"at": now.isoformat(), "wallet": wallet})


def usd(cents: float) -> str:
    return f"${cents / 100:,.2f}"


def allowed_dials(conn, agent_id: str, dials: int, now: datetime | None = None) -> int:
    """How many of `dials` may go out now: all of them, or the chunk the wallet covers (a batch goes through in
    chunks; the rest wait for the next one). Raises BudgetError while the balance-low block holds, or when not
    even one dial fits."""
    b = budget(conn, agent_id, dials, now)
    if b["blocked_since"]:
        raise BudgetError(f"Bolna refused calls for low balance at {b['blocked_since']} with {usd(b['wallet'])} in the "
                          f"wallet, and it has not been topped up since. Top up Bolna, then try again.", b)
    if b["projected"] is None or b["projected"] <= b["wallet"]:
        return dials
    if b["affordable"] < 1:
        raise BudgetError(f"The Bolna balance ({usd(b['wallet'])}) does not cover one dial ({b['per_dial']:.2f}¢ a dial "
                          f"with this agent). Top up Bolna, then try again.", b, "too_low")
    return b["affordable"]


def confirm_chunks(conn, agent_id: str, dials: int, chunked: bool, now: datetime | None = None) -> None:
    """A start the user asked for: more dials than the wallet covers is stopped (BudgetError "over_budget", with
    the chunk count) until they confirm the split (chunked=true). The automatic paths (next chunk, auto-redial, the
    calendar) never ask. Also raises allowed_dials' refusals (balance-low block, not one dial)."""
    allowed = allowed_dials(conn, agent_id, dials, now)
    if allowed < dials and not chunked:
        b = budget(conn, agent_id, dials, now)
        chunks = math.ceil(dials / allowed)
        raise BudgetError(f"{dials:,} dials selected but the Bolna balance ({usd(b['wallet'])}) covers about "
                          f"{allowed:,}. Start in {chunks} chunks of up to {allowed:,} (the next goes out when there is "
                          f"budget again), or top up Bolna first.", {**b, "chunks": chunks}, "over_budget")
