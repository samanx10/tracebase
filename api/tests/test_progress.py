import asyncio
import json
from collections.abc import AsyncGenerator
from contextlib import aclosing
from typing import cast

import pytest

from app import progress, queue, worker
from app.runtime.spans import SpanWriter
from tests.test_durability import start
from tests.test_release_api import BETTER_PROMPT, new_version, setup


@pytest.mark.parametrize("kind", ["runs", "evals"])
def test_scoped_stream_notifies_and_reconnects_to_terminal_snapshot(client, caller, kind):
    aid = setup(client)["id"]
    if kind == "runs":
        key = start(client, aid)
        query = progress.RUN
    else:
        candidate = new_version(client, aid, BETTER_PROMPT)
        key = client.post(
            f"/agents/{aid}/evals", json={"candidate_version_id": candidate["id"]}
        ).json()["id"]
        query = progress.EVAL
    state = client.app.state

    async def scenario():
        await asyncio.wait_for(state.progress.ready.wait(), 2)
        response = await progress.stream(
            state.progress, state.pool, caller.principal.workspace, key, query
        )
        async with aclosing(cast(AsyncGenerator[str, None], response.body_iterator)) as events:
            assert '"queued"' in await anext(events)
            assert await worker.drain(state.pool, state.models) == 1
            frame = await asyncio.wait_for(anext(events), 2)
            assert frame.startswith("event: done")
            return frame

    frame = client.portal.call(scenario)
    assert not state.progress.waiters
    url = f"/{kind}/{key}/events"
    res = client.get(url)
    assert res.headers["content-type"].startswith("text/event-stream")
    # The first frame of a stream also carries the reconnect delay.
    assert res.text == frame.replace("\n\n", f"\nretry: {progress.RETRY_MS}\n\n")
    data = json.loads(frame.split("data: ")[1])
    assert data == (
        {"status": "succeeded", "spans": 4, "finished": 4}
        if kind == "runs"
        else {"status": "done", "scored": 18}
    )
    caller.act_as(project="prj_another")
    assert client.get(url).status_code == 404


def test_span_changes_wake_both_clients_and_disconnect_cleans_up(client, caller):
    state = client.app.state
    rid = start(client, setup(client)["id"])

    async def scenario():
        await asyncio.wait_for(state.progress.ready.wait(), 2)

        async def subscribe():
            response = await progress.stream(
                state.progress, state.pool, caller.principal.workspace, rid, progress.RUN
            )
            return cast(AsyncGenerator[str, None], response.body_iterator)

        lease = await queue.claim(state.pool, owner="test", lease_seconds=30)
        assert lease
        writer = await SpanWriter.resume(state.pool, rid, lease, None)
        async with aclosing(await subscribe()) as a, aclosing(await subscribe()) as b:
            assert await anext(a) == await anext(b)
            root = await writer.start(kind="agent", name="test")
            for stream in (a, b):
                assert '"spans": 1' in await asyncio.wait_for(anext(stream), 2)
            await writer.finish(root)
            assert '"finished": 1' in await asyncio.wait_for(anext(a), 2)
        assert not state.progress.waiters

    client.portal.call(scenario)
