"""Reserve the largest possible charge before dispatching a paid demo turn."""

from datetime import date
from decimal import ROUND_UP, Decimal

from app.config import get_settings
from app.db import DbPool
from app.queue import Lease, fenced
from app.runtime.model import BudgetExceeded
from app.runtime.pricing import CENT_FRACTIONS, PER_TOKEN, load_prices


async def reserve(
    pool: DbPool, lease: Lease, model: str, remaining: int
) -> tuple[date, Decimal] | None:
    if not lease.is_demo or model.startswith("fake-"):
        return None
    rates = load_prices().get(model)
    if not rates:
        raise BudgetExceeded("Public demo requires a priced model")
    amount = (max(rates.values()) * remaining / PER_TOKEN).quantize(
        CENT_FRACTIONS, rounding=ROUND_UP
    )
    limit = get_settings().demo_daily_budget_usd
    if amount <= limit:
        async with fenced(pool, lease) as conn:
            cur = await conn.execute(
                """INSERT INTO demo_spend (day, committed_usd)
                   VALUES ((clock_timestamp() AT TIME ZONE 'UTC')::date, %s)
                   ON CONFLICT (day) DO UPDATE
                   SET committed_usd = demo_spend.committed_usd + excluded.committed_usd
                   WHERE demo_spend.committed_usd + excluded.committed_usd <= %s
                   RETURNING day""",
                (amount, limit),
            )
            row = await cur.fetchone()
            if row:
                return row["day"], amount
    raise BudgetExceeded("Insufficient daily demo budget for this model call")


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
