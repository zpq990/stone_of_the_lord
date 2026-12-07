from __future__ import annotations

import asyncio
import time

from app.main import create_app


async def test_lifespan_shutdown_cancels_hung_generation(settings) -> None:
    app = create_app(settings.model_copy(update={"shutdown_timeout_seconds": 0.5}))

    async with app.router.lifespan_context(app):
        runner = app.state.generation_runner
        task = asyncio.create_task(asyncio.sleep(60))
        runner._tasks.add(task)
        task.add_done_callback(runner._tasks.discard)
        started = time.monotonic()

    elapsed = time.monotonic() - started
    assert elapsed < 2.0
    assert task.done()
    assert runner._tasks == set()
