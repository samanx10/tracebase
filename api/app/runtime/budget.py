"""Money limits on paid model turns.

- Server-funded turns (Vertex AI, paid by the operator) reserve the largest possible
  charge against one shared daily budget (DEMO_DAILY_BUDGET_USD, table demo_spend)
  before dispatch, and an unpriced server model is refused.
- BYOK turns are paid by the user's key: no shared reservation, and an unpriced
  model runs with its cost recorded as unknown.
- Any paid turn (BYOK or server) first checks the project's optional daily cap,
  then adds its known cost, or one unknown-cost call, to the project's daily spend.
  The cap is checked before a turn starts, so one turn can overshoot it by at most
  its own cost (bounded by the run's token budget). Unknown costs never count
  toward the cap.
"""

from datetime import date
from decimal import ROUND_UP, Decimal

from app.config import get_settings
from app.db import DbPool
from app.queue import Lease, fenced
from app.runtime.model import SpendLimitExceeded
from app.runtime.pricing import CENT_FRACTIONS, PER_TOKEN, load_prices

_TODAY = "(clock_timestamp() AT TIME ZONE 'UTC')::date"


async def reserve(
    pool: DbPool, lease: Lease, price_key: str, remaining: int
) -> tuple[date, Decimal] | None:
    """For server-funded turns only. `price_key` is the canonical provider:model."""
    rates = load_prices().get(price_key)
    if not rates:
        raise SpendLimitExceeded("Server-funded execution requires a priced model")
    amount = (max(rates.values()) * remaining / PER_TOKEN).quantize(
        CENT_FRACTIONS, rounding=ROUND_UP
    )
    limit = get_settings().demo_daily_budget_usd
    if amount <= limit:
        async with fenced(pool, lease) as conn:
            cur = await conn.execute(
                f"""INSERT INTO demo_spend (day, committed_usd)
                   VALUES ({_TODAY}, %s)
                   ON CONFLICT (day) DO UPDATE
                   SET committed_usd = demo_spend.committed_usd + excluded.committed_usd
                   WHERE demo_spend.committed_usd + excluded.committed_usd <= %s
                   RETURNING day""",
                (amount, limit),
            )
            row = await cur.fetchone()
            if row:
                return row["day"], amount
    raise SpendLimitExceeded("Insufficient daily model budget for this model call")


async def settle(
    pool: DbPool, lease: Lease, reservation: tuple[date, Decimal] | None, cost: Decimal | None
) -> None:
    # A crash or ambiguous provider failure keeps the full reservation for that UTC day.
    if reservation is None or cost is None:
        return
    day, amount = reservation
    async with fenced(pool, lease) as conn:
        await conn.execute(
            "UPDATE demo_spend SET committed_usd = committed_usd - %s + %s WHERE day = %s",
            (amount, cost, day),
        )


async def check_project_cap(pool: DbPool, project: str) -> None:
    async with pool.connection() as conn:
        cur = await conn.execute(
            f"""SELECT s.daily_spend_cap_usd AS cap, coalesce(p.known_usd, 0) AS spent
               FROM project_settings s
               LEFT JOIN project_spend p ON p.project_id = s.project_id AND p.day = {_TODAY}
               WHERE s.project_id = %s""",
            (project,),
        )
        row = await cur.fetchone()
    if row and row["cap"] is not None and row["spent"] >= row["cap"]:
        raise SpendLimitExceeded(
            f"This project's daily model spend cap (${row['cap']}) is reached."
            " Raise it in Settings or wait for the next UTC day."
        )


async def record_project_spend(
    pool: DbPool, lease: Lease, project: str, cost: Decimal | None
) -> None:
    async with fenced(pool, lease) as conn:
        await conn.execute(
            f"""INSERT INTO project_spend (project_id, day, known_usd, unknown_cost_calls)
               VALUES (%s, {_TODAY}, %s, %s)
               ON CONFLICT (project_id, day) DO UPDATE SET
               known_usd = project_spend.known_usd + excluded.known_usd,
               unknown_cost_calls = project_spend.unknown_cost_calls
                 + excluded.unknown_cost_calls""",
            (project, cost or Decimal(0), int(cost is None)),
        )
