"""Opt-in paired benchmark. Run with pytest -q -s tests/bench_tracing.py."""

from contextlib import asynccontextmanager
from statistics import median
from time import perf_counter

from app.runtime.spans import Span, SpanWriter
from tests.conftest import drain
from tests.test_durability import start
from tests.test_release_api import setup


@asynccontextmanager
async def unrecorded(self, **kwargs):
    yield Span("unrecorded")


def test_tracing_overhead(client, monkeypatch):
    """Keep the durable root required by checkpoints in both workloads."""
    aid = setup(client)["id"]
    traced = SpanWriter.span
    samples: dict[bool, list[float]] = {False: [], True: []}
    for pair in range(55):
        for enabled in (True, False) if pair % 2 else (False, True):
            monkeypatch.setattr(SpanWriter, "span", traced if enabled else unrecorded)
            rid = start(client, aid)
            before = perf_counter()
            assert drain(client) == 1
            elapsed = (perf_counter() - before) * 1000
            result = client.get(f"/runs/{rid}").json()
            assert result["status"] == "succeeded"
            assert result["output"]["category"] == "network"
            assert len(result["spans"]) == (4 if enabled else 1)
            if pair >= 5:
                samples[enabled].append(elapsed)
    off, on = median(samples[False]), median(samples[True])
    print(
        f"50 pairs, median worker ms: off={off:.3f}, on={on:.3f}, "
        f"delta={on - off:.3f}, overhead={(on / off - 1):.2%}"
    )
