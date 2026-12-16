"""Batch calls: splitting inputs, running the chunks and reporting partial failures."""

import asyncio
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from hubwise._core.operation import Operation
from hubwise._core.transport import AsyncTransport, SyncTransport
from hubwise._core.wire import Batch, ItemError
from hubwise.errors import APIError, BatchError

__all__ = ["BatchFailure", "BatchResult"]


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
    """One request of a batch call, and how to interpret its response."""

    inputs: tuple[I, ...]
    operation: Operation[Batch[W]]
    succeeded: Callable[[Batch[W]], Iterable[T]]
    locate: Callable[[ItemError], Iterable[I]]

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


def run_chunks[W, T, I](transport: SyncTransport, chunks: Iterable[Chunk[W, T, I]]) -> BatchResult[T, I]:
    def run(chunk: Chunk[W, T, I]) -> BatchResult[T, I]:
        try:
            return chunk.resolve(transport.execute(chunk.operation))
        except APIError as error:
            return chunk.reject(error)

    return _merge([run(chunk) for chunk in chunks])


async def arun_chunks[W, T, I](
    transport: AsyncTransport, chunks: Iterable[Chunk[W, T, I]], max_concurrency: int
) -> BatchResult[T, I]:
    semaphore = asyncio.Semaphore(max_concurrency)

    async def run(chunk: Chunk[W, T, I]) -> BatchResult[T, I]:
        async with semaphore:
            try:
                return chunk.resolve(await transport.execute(chunk.operation))
            except APIError as error:
                return chunk.reject(error)

    try:
        async with asyncio.TaskGroup() as group:
            tasks = [group.create_task(run(chunk)) for chunk in chunks]
    except ExceptionGroup as errors:
        # Same exception as the sync client. API errors never get here: they are part of the result.
        raise errors.exceptions[0] from None
    return _merge([task.result() for task in tasks])


def _merge[T, I](results: Sequence[BatchResult[T, I]]) -> BatchResult[T, I]:
    return BatchResult(
        [item for result in results for item in result.succeeded],
        [failure for result in results for failure in result.failed],
    )
