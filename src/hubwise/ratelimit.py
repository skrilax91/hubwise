"""Client-side rate limiting.

The limiter of hubwise never sleeps: it books a slot and returns how long the caller must wait for it.
The same implementation therefore serves both clients. Sharing a quota between processes is left to
other libraries, behind ``reserve`` or ``areserve``: see ``docs/reliability.md``.
"""

import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal, Protocol, Self

__all__ = ["AsyncRateLimiter", "Bucket", "InMemoryRateLimiter", "RateLimiter", "RateLimits"]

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
class RateLimits:
    """HubSpot quotas: requests per 10 seconds, except ``search`` which is per second."""

    default: int = 100
    associations: int = 100
    search: int = 5

    @classmethod
    def professional(cls) -> Self:
        """Quotas of private apps on Professional and Enterprise accounts."""
        return cls(default=190, associations=150)


class InMemoryRateLimiter:
    """Sliding-window limiter, safe to share between threads and clients of a single process."""

    def __init__(self, limits: RateLimits | None = None, *, clock: Callable[[], float] = time.monotonic) -> None:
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
