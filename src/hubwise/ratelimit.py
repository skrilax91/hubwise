"""Client-side rate limiting.

The limiter of hubwise never sleeps: it books a slot and returns how long the caller must wait for it.
The same implementation therefore serves both clients. Sharing a quota between processes is left to
other libraries, behind ``reserve`` or ``areserve``: see
https://skrilax91.github.io/hubwise/docs/reliability#several-processes.
"""

import threading
import time
from abc import ABC, abstractmethod
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal, Protocol, Self, override

__all__ = [
    "AsyncQuotaObserver",
    "AsyncRateLimiter",
    "Bucket",
    "InMemoryRateLimiter",
    "Quota",
    "QuotaObserver",
    "RateLimiter",
    "RateLimits",
]

type Bucket = Literal["default", "search", "associations"]


class RateLimiter(Protocol):
    """Limiter used by :class:`hubwise.Client`."""

    def reserve(self, bucket: Bucket) -> float:
        """Book one request in ``bucket`` and return the number of seconds to wait before sending it.

        A limiter that waits by itself returns 0.
        """
        ...


class AsyncRateLimiter(Protocol):
    """Limiter used by :class:`hubwise.AsyncClient`."""

    async def areserve(self, bucket: Bucket) -> float:
        """Book one request in ``bucket`` and return the number of seconds to wait before sending it.

        A limiter that waits by itself returns 0.
        """
        ...


@dataclass(frozen=True, slots=True, kw_only=True)
class Quota:
    """What HubSpot says about the quotas of the account, calls of other apps included.

    A field is ``None`` when the response does not give it: searches, for example, only give the daily quota.
    """

    limit: int | None = None
    remaining: int | None = None
    # Seconds covered by ``limit``.
    interval: float | None = None
    daily_limit: int | None = None
    daily_remaining: int | None = None


class QuotaObserver(ABC):
    """A limiter of :class:`hubwise.Client` that is told when each request ends, and what remains."""

    @abstractmethod
    def completed(self, bucket: Bucket, quota: Quota | None) -> None:
        """Take the end of a request into account.

        Called once for each ``reserve`` that returned, even if the request failed or was never sent.
        ``quota`` is ``None`` when there is no response, or when it says nothing about quotas.
        """


class AsyncQuotaObserver(ABC):
    """A limiter of :class:`hubwise.AsyncClient` that is told when each request ends, and what remains."""

    @abstractmethod
    async def acompleted(self, bucket: Bucket, quota: Quota | None) -> None:
        """Take the end of a request into account.

        Called once for each ``areserve`` that returned, even if the request failed or was cancelled.
        ``quota`` is ``None`` when there is no response, or when it says nothing about quotas.
        """


@dataclass(frozen=True, slots=True, kw_only=True)
class RateLimits:
    """HubSpot quotas: requests per 10 seconds, except ``search`` which is per second."""

    default: int = 100
    associations: int = 100
    search: int = 5

    @classmethod
    def professional(cls) -> Self:
        """Quotas of private apps on Professional and Enterprise accounts."""
        return cls(default=190, associations=150)


class InMemoryRateLimiter(QuotaObserver, AsyncQuotaObserver):
    """Sliding-window limiter, safe to share between threads and clients of a single process.

    Without ``limits``, the ``default`` one follows what HubSpot announces for the account.
    """

    def __init__(self, limits: RateLimits | None = None, *, clock: Callable[[], float] = time.monotonic) -> None:
        self._adjusts = limits is None
        limits = limits or RateLimits()
        self._clock = clock
        self._lock = threading.Lock()
        self._periods: dict[Bucket, float] = {"default": 10.0, "associations": 10.0, "search": 1.0}
        self._slots: dict[Bucket, deque[float]] = {
            "default": deque(maxlen=limits.default),
            "associations": deque(maxlen=limits.associations),
            "search": deque(maxlen=limits.search),
        }
        if any(not slots.maxlen for slots in self._slots.values()):
            raise ValueError("rate limits must be at least 1")

    def reserve(self, bucket: Bucket) -> float:
        with self._lock:
            now = self._clock()
            slots = self._slots[bucket]
            slot = now if len(slots) < (slots.maxlen or 0) else max(now, slots[0] + self._periods[bucket])
            slots.append(slot)
            return slot - now

    async def areserve(self, bucket: Bucket) -> float:
        return self.reserve(bucket)

    @override
    def completed(self, bucket: Bucket, quota: Quota | None) -> None:
        # Some association calls announce the general limit instead of their own. And ``remaining`` is
        # left out: with concurrent requests, it is already outdated when it arrives.
        if not self._adjusts or bucket != "default" or quota is None or not quota.limit or not quota.interval:
            return
        with self._lock:
            self._periods[bucket] = quota.interval
            if quota.limit != self._slots[bucket].maxlen:
                self._slots[bucket] = deque(self._slots[bucket], maxlen=quota.limit)

    @override
    async def acompleted(self, bucket: Bucket, quota: Quota | None) -> None:
        self.completed(bucket, quota)
