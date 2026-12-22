"""How long a Conduit tool call takes as Tracebase sees it, and how much is Conduit's pipeline.

Sends N `search_documents` calls through the same client the run loop uses
(app/conduit/client.py: cached agent token, stateless JSON-RPC over HTTP), all
tagged with one trace id, then reads Conduit's audit rows for that trace from its
database for the per-stage timings. Local numbers only: label them as such.

Calls are paced (--per-minute, default 100) to stay under the gateway's own
rate limit (RATE_LIMIT_PER_MINUTE 120, burst 20 by default), so the numbers are
for the gateway as configured, rate-limit stage included, with no refusals.

    uv run python -m benchmarks.conduit_latency --url http://localhost:8001 \\
        --client-id agt_... --client-secret cs_... \\
        --conduit-db postgres://conduit:conduit@127.0.0.1:15433/conduit
"""

import argparse
import asyncio
import os
import statistics
import time

import psycopg

from app.conduit.client import ConduitClient, Connection

PIPELINE_STAGES = ("authenticate", "tenant", "grant", "validate", "ratelimit", "risk")


def pct(values: list[float], p: float) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, round(p / 100 * (len(ordered) - 1)))]


def row(label: str, values: list[float]) -> str:
    return f"{label:<38}{pct(values, 50):>8.2f}{pct(values, 95):>8.2f}{max(values):>8.2f}"


async def measure(
    conn: Connection, n: int, warmup: int, trace: str, per_minute: float
) -> list[float]:
    client = ConduitClient()
    interval = 60 / per_minute
    next_at = time.monotonic()

    async def paced(args: dict, trace_id: str):
        nonlocal next_at
        await asyncio.sleep(max(0.0, next_at - time.monotonic()))
        next_at = time.monotonic() + interval
        return await client.call(conn, "search_documents", args, trace_id=trace_id)

    try:
        for _ in range(warmup):
            await paced({"query": "vpn"}, trace + "-w")
        times = []
        for i in range(n):
            query = ("vpn password reset", "invoice payment terms", "laptop policy")[i % 3]
            out = await paced({"query": query}, trace)
            assert out.ok, out.result
            times.append(out.latency_ms)
        return times
    finally:
        await client.aclose()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://localhost:8001")
    parser.add_argument("--client-id", required=True)
    parser.add_argument("--client-secret", default=os.environ.get("CONDUIT_CLIENT_SECRET"))
    parser.add_argument(
        "--conduit-db", default="postgres://conduit:conduit@127.0.0.1:15433/conduit"
    )
    parser.add_argument("-n", type=int, default=100)
    parser.add_argument("--warmup", type=int, default=10)
    parser.add_argument(
        "--per-minute", type=float, default=100, help="call pace; keep under the gateway's limit"
    )
    args = parser.parse_args()

    conn = Connection("bench", args.url, args.client_id, args.client_secret, None, "bench")
    trace = f"bench_{int(time.time())}"
    client_ms = asyncio.run(measure(conn, args.n, args.warmup, trace, args.per_minute))

    with psycopg.connect(args.conduit_db) as db:
        rows = db.execute(
            "SELECT stage_us, total_us FROM audit_events WHERE trace_id = %s", (trace,)
        ).fetchall()
    total = [r[1] / 1000 for r in rows]
    pipeline = [sum(r[0].get(s, 0) for s in PIPELINE_STAGES) / 1000 for r in rows]
    execute = [r[0].get("execute", 0) / 1000 for r in rows]

    print(
        f"{args.n} search_documents calls via Tracebase's Conduit client"
        f" (after {args.warmup} warm-up, paced at {args.per_minute:g}/min), ms"
    )
    print(f"{'':<38}{'p50':>8}{'p95':>8}{'max':>8}")
    print(row("Tracebase client round trip", client_ms))
    print(row("Conduit gateway total (audit)", total))
    print(row("Conduit pipeline excl. execute", pipeline))
    print(row("Conduit execute (search only)", execute))
    print(
        f"audit rows matched: {len(rows)};"
        f" mean client round trip {statistics.mean(client_ms):.2f} ms"
    )


if __name__ == "__main__":
    main()
