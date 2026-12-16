"""Batch calls: splitting inputs, running the chunks and reporting partial failures."""

import asyncio
from collections.abc import Callable, Coroutine, Generator, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from itertools import count
from typing import Any, cast

from hubwise._core.operation import Operation
from hubwise._core.transport import AsyncTransport, SyncTransport
from hubwise._core.wire import Batch, ItemError
from hubwise.errors import APIError, BadRequestError, BatchError

__all__ = ["BatchFailure", "BatchResult"]

# Number of successive splits, all rejected, after which looking for the culprit is abandoned.
_HOPELESS_AFTER = 3


@dataclass(frozen=True, slots=True, kw_only=True)
class BatchFailure[I]:
    """One error of a batch call.

    ``inputs`` holds what failed. It is empty when HubSpot does not tell which input is concerned.
    ``exception`` is set when a whole chunk failed. If it is an ``APIConnectionError``, the chunk
    may have been processed anyway.
    """

    message: str
    inputs: tuple[I, ...] = ()
    category: str | None = None
    context: Mapping[str, Any] = field(default_factory=dict)
    exception: APIError | None = None


@dataclass(slots=True)
class BatchResult[T, I]:
    """Outcome of a batch call. API errors are reported in ``failed``, never raised."""

    succeeded: list[T] = field(default_factory=list)
    failed: list[BatchFailure[I]] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        """``True`` when nothing failed."""
        return not self.failed

    def raise_for_failures(self) -> None:
        """Raise :class:`BatchError` if anything failed."""
        if self.failed:
            first = self.failed[0]
            raise BatchError(f"{len(self.failed)} error(s) in batch, first one: {first.message}") from first.exception


@dataclass(frozen=True, slots=True, kw_only=True)
class Chunk[W, T, I]:
    """One request of a batch call, and how to interpret its response.

    ``rebuild`` makes the same request for fewer inputs. It is only set when HubSpot saves nothing
    from a request it rejects, so that its parts can be sent again.
    """

    inputs: tuple[I, ...]
    operation: Operation[Batch[W]]
    succeeded: Callable[[Batch[W]], Iterable[T]]
    locate: Callable[[ItemError], Iterable[I]]
    rebuild: Callable[[tuple[I, ...]], Chunk[W, T, I]] | None = None

    def halves(self) -> list[Chunk[W, T, I]]:
        """Split the request in two, or return nothing if that is not possible."""
        if self.rebuild is None or len(self.inputs) < 2:
            return []
        middle = len(self.inputs) // 2
        return [self.rebuild(self.inputs[:middle]), self.rebuild(self.inputs[middle:])]

    def resolve(self, batch: Batch[W]) -> BatchResult[T, I]:
        succeeded = list(self.succeeded(batch))
        failed = [
            BatchFailure(
                message=error.message, inputs=tuple(self.locate(error)), category=error.category, context=error.context
            )
            for error in batch.errors
        ]
        return BatchResult(succeeded, failed)

    def reject(self, error: APIError) -> BatchResult[T, I]:
        category = getattr(error, "category", None)
        return BatchResult(
            [], [BatchFailure(message=str(error), inputs=self.inputs, category=category, exception=error)]
        )


def _isolate[W, T, I](
    chunk: Chunk[W, T, I],
) -> Generator[list[Chunk[W, T, I]], list[Batch[W] | APIError], BatchResult[T, I]]:
    """Split a rejected request until the inputs that cause the rejection are alone.

    Yields the requests to send and receives their outcomes, so that both clients share the logic.
    """
    results: list[BatchResult[T, I]] = []
    parts = [chunk]
    for splits in count():
        outcomes = yield parts
        rejected: list[tuple[Chunk[W, T, I], BadRequestError]] = []
        for part, outcome in zip(parts, outcomes, strict=True):
            if isinstance(outcome, BadRequestError):
                rejected.append((part, outcome))
            elif isinstance(outcome, APIError):
                results.append(part.reject(outcome))
            else:
                results.append(part.resolve(outcome))
        # When every part is rejected, the cause is most likely common to all inputs: stop there.
        hopeless = splits == _HOPELESS_AFTER and not any(result.succeeded for result in results)
        parts = []
        for part, error in rejected:
            halves = [] if hopeless else part.halves()
            parts += halves
            if not halves:
                results.append(part.reject(error))
        if not parts:
            break
    return _merge(results)


def run_chunks[W, T, I](transport: SyncTransport, chunks: Iterable[Chunk[W, T, I]]) -> BatchResult[T, I]:
    def send(chunk: Chunk[W, T, I]) -> Batch[W] | APIError:
        try:
            return transport.execute(chunk.operation)
        except APIError as error:
            return error

    def run(chunk: Chunk[W, T, I]) -> BatchResult[T, I]:
        steps = _isolate(chunk)
        parts = next(steps)
        while True:
            try:
                parts = steps.send([send(part) for part in parts])
            except StopIteration as done:
                return cast("BatchResult[T, I]", done.value)

    return _merge([run(chunk) for chunk in chunks])


async def arun_chunks[W, T, I](
    transport: AsyncTransport, chunks: Iterable[Chunk[W, T, I]], max_concurrency: int
) -> BatchResult[T, I]:
    semaphore = asyncio.Semaphore(max_concurrency)

    async def send(chunk: Chunk[W, T, I]) -> Batch[W] | APIError:
        async with semaphore:
            try:
                return await transport.execute(chunk.operation)
            except APIError as error:
                return error

    async def run(chunk: Chunk[W, T, I]) -> BatchResult[T, I]:
        steps = _isolate(chunk)
        parts = next(steps)
        while True:
            outcomes = await _gather(send(part) for part in parts)
            try:
                parts = steps.send(outcomes)
            except StopIteration as done:
                return cast("BatchResult[T, I]", done.value)

    return _merge(await _gather(run(chunk) for chunk in chunks))


async def _gather[R](coroutines: Iterable[Coroutine[Any, Any, R]]) -> list[R]:
    """Run everything, and raise the first exception as is, like the sync client."""
    try:
        async with asyncio.TaskGroup() as group:
            tasks = [group.create_task(coroutine) for coroutine in coroutines]
    except ExceptionGroup as errors:
        # API errors never get here: they are part of the result.
        raise errors.exceptions[0] from None
    return [task.result() for task in tasks]


def _merge[T, I](results: Sequence[BatchResult[T, I]]) -> BatchResult[T, I]:
    return BatchResult(
        [item for result in results for item in result.succeeded],
        [failure for result in results for failure in result.failed],
    )
