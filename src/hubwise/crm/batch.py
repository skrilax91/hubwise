"""Batch calls: splitting inputs, running the requests and reporting partial failures."""

import asyncio
from collections import deque
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from itertools import chain, count, islice
from operator import itemgetter
from typing import Any

from hubwise._core.operation import Operation
from hubwise._core.transport import AsyncTransport, SyncTransport
from hubwise._core.wire import Batch, ItemError
from hubwise.errors import APIError, BadRequestError, BatchError

__all__ = ["BatchFailure", "BatchResult"]

# When nothing is accepted while looking for a culprit, number of other inputs to try alone before giving up.
_PROBES = 3
_UNANSWERED = "HubSpot accepted the request but said nothing about these inputs, their records may have been merged"


@dataclass(frozen=True, slots=True, kw_only=True)
class BatchFailure[I]:
    """One error of a batch call.

    ``inputs`` holds what failed. It is empty when HubSpot does not tell which input is concerned.
    ``exception`` is set when a whole chunk failed. If it is an ``APIConnectionError``, the chunk
    may have been processed anyway. ``unanswered`` is set when HubSpot accepted the request, but
    said nothing about these inputs.
    """

    message: str
    inputs: tuple[I, ...] = ()
    category: str | None = None
    context: Mapping[str, Any] = field(default_factory=dict)
    exception: APIError | None = None
    unanswered: bool = False


@dataclass(slots=True)
class BatchResult[T, I]:
    """Outcome of a batch call. API errors are reported in ``failed``, never raised."""

    succeeded: list[T] = field(default_factory=list)
    failed: list[BatchFailure[I]] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        """``True`` when nothing failed."""
        return not self.failed

    @property
    def unanswered(self) -> list[I]:
        """The inputs HubSpot said nothing about. They are in ``failed`` too."""
        return [item for failure in self.failed if failure.unanswered for item in failure.inputs]

    def raise_for_failures(self) -> None:
        """Raise :class:`BatchError` if anything failed."""
        if self.failed:
            first = self.failed[0]
            raise BatchError(f"{len(self.failed)} error(s) in batch, first one: {first.message}") from first.exception


@dataclass(frozen=True, slots=True, kw_only=True)
class Chunk[W, T, I]:
    """One request of a batch call, and how to interpret its response.

    ``input_of`` gives the input of a success, so that an input without an answer can be noticed.
    """

    inputs: tuple[I, ...]
    operation: Operation[Batch[W]]
    succeeded: Callable[[Batch[W]], Iterable[T]]
    locate: Callable[[ItemError], Iterable[I]]
    input_of: Callable[[T], I | None] | None = None

    def resolve(self, batch: Batch[W]) -> BatchResult[T, I]:
        succeeded = list(self.succeeded(batch))
        located = [tuple(self.locate(error)) for error in batch.errors]
        missing: tuple[I, ...] = ()
        if self.input_of is not None:
            answered = {id(item) for item in chain(map(self.input_of, succeeded), *located)}
            missing = tuple(item for item in self.inputs if id(item) not in answered)
        if located == [()]:
            # HubSpot often omits the IDs. A lone error can only be about the inputs that did not succeed.
            located, missing = [missing], ()
        failed = [
            BatchFailure(message=error.message, inputs=inputs, category=error.category, context=error.context)
            for error, inputs in zip(batch.errors, located, strict=True)
        ]
        if missing:
            failed.append(BatchFailure(message=_UNANSWERED, inputs=missing, unanswered=True))
        return BatchResult(succeeded, failed)

    def reject(self, error: APIError) -> BatchResult[T, I]:
        return BatchResult([], [_failure(self.inputs, error)])


def rejected[T, I](inputs: Iterable[I], error: APIError) -> BatchResult[T, I]:
    """The result of a batch that failed before anything was sent."""
    return BatchResult([], [_failure(tuple(inputs), error)])


def _failure[I](inputs: tuple[I, ...], error: APIError) -> BatchFailure[I]:
    return BatchFailure(message=str(error), inputs=inputs, category=getattr(error, "category", None), exception=error)


@dataclass(frozen=True, slots=True, kw_only=True)
class BatchPlan[W, T, I]:
    """Inputs to send to one endpoint, and how to make a request from up to ``size`` of them.

    ``splittable`` tells that inputs can be sent again after HubSpot rejected their request.
    """

    inputs: Iterable[I]
    size: int
    build: Callable[[tuple[I, ...]], Chunk[W, T, I]]
    splittable: bool = True


@dataclass(slots=True, eq=False)
class _Search[I]:
    """Looks for an input that makes HubSpot reject a request, by halving the suspects.

    One half is sent. If it is accepted, the culprit is in the other half, which needs no request
    to know it. If it is rejected, nothing is known about the other half: it is not suspect any more.
    """

    suspects: tuple[I, ...]
    error: BadRequestError
    # Inputs that are not suspect any more, kept until one input at least is accepted.
    cleared: list[I] = field(default_factory=list)
    # Whether HubSpot accepted anything, or failed for a reason unrelated to the inputs.
    accepted: bool = False
    probes: int = 0


@dataclass(slots=True, eq=False)
class _Request[W, T, I]:
    queue: _Queue[W, T, I]
    order: int
    chunk: Chunk[W, T, I]
    search: _Search[I] | None
    # Suspects that were not sent.
    rest: tuple[I, ...] = ()


class _Queue[W, T, I]:
    """Inputs of a plan that are still to be sent."""

    def __init__(self, plan: BatchPlan[W, T, I]) -> None:
        self.plan = plan
        self.searches: deque[_Search[I]] = deque()
        # Inputs to send again, in full requests. They come last, when there are the most of them.
        self.returned: deque[I] = deque()
        self._inputs = iter(plan.inputs)

    def take(self) -> tuple[I, ...]:
        size = self.plan.size
        taken = list(islice(self._inputs, size))
        while self.returned and len(taken) < size:
            taken.append(self.returned.popleft())
        return tuple(taken)


class _Scheduler[W, T, I]:
    """Decides what to send next. It does no I/O, so that both clients share the logic."""

    def __init__(self, plans: Iterable[BatchPlan[W, T, I]]) -> None:
        self._queues = [_Queue(plan) for plan in plans]
        self._order = count()
        self._results: list[tuple[int, BatchResult[T, I]]] = []

    def next(self) -> _Request[W, T, I] | None:
        """Return the next request, or ``None`` if there is nothing to send for now."""
        for queue in self._queues:
            search: _Search[I] | None = None
            rest: tuple[I, ...] = ()
            if queue.searches:
                search = queue.searches.popleft()
                middle = (len(search.suspects) + 1) // 2
                inputs, rest = search.suspects[:middle], search.suspects[middle:]
            else:
                inputs = queue.take()
            if inputs:
                return _Request(queue, next(self._order), queue.plan.build(inputs), search, rest)
        return None

    def record(self, request: _Request[W, T, I], outcome: Batch[W] | APIError) -> None:
        """Take the outcome of a request into account."""
        queue, chunk, search = request.queue, request.chunk, request.search
        if isinstance(outcome, BadRequestError) and len(chunk.inputs) > 1 and queue.plan.splittable:
            if search is None:
                search = _Search(chunk.inputs, outcome)
            else:
                search.suspects = chunk.inputs
                search.cleared += request.rest
            queue.searches.append(search)
            return

        result = chunk.reject(outcome) if isinstance(outcome, APIError) else chunk.resolve(outcome)
        self._results.append((request.order, result))
        if search is None:
            return
        if isinstance(outcome, APIError):
            # Either the culprit is found, or the error has nothing to do with the inputs.
            search.suspects = ()
            search.cleared += request.rest
            search.accepted |= not isinstance(outcome, BadRequestError)
        else:
            search.suspects = request.rest
            search.accepted = True
        self._continue(request, search)

    def _continue(self, request: _Request[W, T, I], search: _Search[I]) -> None:
        if search.accepted:
            request.queue.returned += search.cleared
            search.cleared = []
        elif search.cleared and search.probes == _PROBES:
            # Nothing is accepted, even alone: the cause is most likely common to all inputs.
            failure = _failure(tuple(search.cleared), search.error)
            self._results.append((request.order, BatchResult([], [failure])))
        elif search.cleared:
            search.suspects = (search.cleared.pop(),)
            search.probes += 1
        if search.suspects:
            request.queue.searches.append(search)

    def result(self) -> BatchResult[T, I]:
        results = [result for _, result in sorted(self._results, key=itemgetter(0))]
        return BatchResult(
            [item for result in results for item in result.succeeded],
            [failure for result in results for failure in result.failed],
        )


def run_batches[W, T, I](transport: SyncTransport, plans: Iterable[BatchPlan[W, T, I]]) -> BatchResult[T, I]:
    scheduler = _Scheduler(plans)
    while (request := scheduler.next()) is not None:
        try:
            outcome: Batch[W] | APIError = transport.execute(request.chunk.operation)
        except APIError as error:
            outcome = error
        scheduler.record(request, outcome)
    return scheduler.result()


async def arun_batches[W, T, I](
    transport: AsyncTransport, plans: Iterable[BatchPlan[W, T, I]], max_concurrency: int
) -> BatchResult[T, I]:
    scheduler = _Scheduler(plans)
    running = 0

    async def send(request: _Request[W, T, I]) -> None:
        nonlocal running
        try:
            outcome: Batch[W] | APIError = await transport.execute(request.chunk.operation)
        except APIError as error:
            outcome = error
        running -= 1
        scheduler.record(request, outcome)
        launch()

    def launch() -> None:
        nonlocal running
        while running < max_concurrency and (request := scheduler.next()) is not None:
            running += 1
            group.create_task(send(request))

    try:
        async with asyncio.TaskGroup() as group:
            launch()
    except ExceptionGroup as errors:
        # API errors never get here: they are part of the result. Raise as is, like the sync client.
        raise errors.exceptions[0] from None
    return scheduler.result()
