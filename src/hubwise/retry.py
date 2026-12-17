"""Retry policy: decides, without doing any I/O, whether a failed request can be sent again."""

import random
from dataclasses import dataclass

from hubwise.errors import APIStatusError

__all__ = ["RetryPolicy"]

# HubSpot rejected these requests without processing them, so even a create can be sent again.
_REJECTED = frozenset({423, 429, 477})
# The request may have been processed: only idempotent ones are sent again.
_TRANSIENT = frozenset({500, 502, 503, 504, 521, 523, 524})
# HubSpot documents that a lock lasts two seconds.
_LOCK_SECONDS = 2.0


@dataclass(frozen=True, slots=True, kw_only=True)
class RetryPolicy:
    """Exponential backoff with jitter.

    A request is never retried when HubSpot asks to wait longer than ``max_delay``, nor when the
    daily quota is exhausted: failing fast is more useful than blocking for hours.
    """

    max_retries: int = 4
    base_delay: float = 0.5
    max_delay: float = 30.0

    def after_status(
        self, attempt: int, error: APIStatusError, *, idempotent: bool, busy: bool = False
    ) -> float | None:
        """Return the delay before the next attempt, or ``None`` to give up.

        ``busy`` tells that a conflict (409) only means that HubSpot is not ready yet.
        """
        status = error.status_code
        retryable = status in _REJECTED or (idempotent and status in _TRANSIENT) or (busy and status == 409)
        if not retryable or attempt >= self.max_retries or error.policy_name == "DAILY":
            return None
        if error.retry_after is not None:
            return error.retry_after if error.retry_after <= self.max_delay else None
        delay = self._backoff(attempt)
        return max(delay, _LOCK_SECONDS) if status in {409, 423} else delay

    def after_connection_error(self, attempt: int, *, idempotent: bool, sent: bool) -> float | None:
        """Return the delay before the next attempt, or ``None`` to give up."""
        if attempt >= self.max_retries or (sent and not idempotent):
            return None
        return self._backoff(attempt)

    def _backoff(self, attempt: int) -> float:
        ceiling = min(self.max_delay, self.base_delay * 2.0**attempt)
        return ceiling * random.uniform(0.5, 1.0)
