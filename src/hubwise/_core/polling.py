"""Waiting for the work HubSpot does in the background."""

import asyncio
import time
from collections.abc import Awaitable, Callable, Iterator
from inspect import isawaitable

__all__ = ["apoll", "poll"]


def _delays(timeout: float | None) -> Iterator[float]:
    """Space out the requests as time goes by, from 1 to 10 seconds."""
    start = time.monotonic()
    while True:
        elapsed = time.monotonic() - start
        delay = min(max(1.0, elapsed / 4), 10.0)
        if timeout is not None:
            if elapsed >= timeout:
                raise TimeoutError(f"HubSpot is still working after {timeout:g} seconds. It was not stopped")
            delay = min(delay, timeout - elapsed)
        yield delay


def poll[T](
    fetch: Callable[[], T],
    finished: Callable[[T], bool],
    on_update: Callable[[T], object] | None,
    timeout: float | None,
) -> T:
    """Call ``fetch`` until it gives a finished state, and ``on_update`` each time the state changes."""
    previous: T | None = None
    for delay in _delays(timeout):
        state = fetch()
        if on_update is not None and state != previous:
            on_update(state)
            previous = state
        if finished(state):
            return state
        time.sleep(delay)
    raise AssertionError("unreachable")


async def apoll[T](
    fetch: Callable[[], Awaitable[T]],
    finished: Callable[[T], bool],
    on_update: Callable[[T], object] | None,
    timeout: float | None,
) -> T:
    """Same as :func:`poll`. ``on_update`` may be a coroutine function."""
    previous: T | None = None
    for delay in _delays(timeout):
        state = await fetch()
        if on_update is not None and state != previous:
            outcome = on_update(state)
            if isawaitable(outcome):
                await outcome
            previous = state
        if finished(state):
            return state
        await asyncio.sleep(delay)
    raise AssertionError("unreachable")
