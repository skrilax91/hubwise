"""Exceptions raised by hubwise. Everything derives from :class:`HubwiseError`."""

from collections.abc import Mapping, Sequence
from typing import Any, override

__all__ = [
    "APIConnectionError",
    "APIError",
    "APIStatusError",
    "AuthenticationError",
    "BadRequestError",
    "BatchError",
    "ConflictError",
    "HubwiseError",
    "InvalidSignatureError",
    "NotFoundError",
    "PermissionDeniedError",
    "PropertyDecodeError",
    "RateLimitError",
    "ResponseDecodeError",
    "SearchLimitError",
    "ServerError",
    "WebhookDecodeError",
]


class HubwiseError(Exception):
    """Base class of every error raised by this library."""


class PropertyDecodeError(HubwiseError, ValueError):
    """A property value returned by HubSpot does not match the type declared on the model."""


class SearchLimitError(HubwiseError):
    """A search reached HubSpot's 10,000 result cap and could not be continued."""


class BatchError(HubwiseError):
    """Raised by ``BatchResult.raise_for_failures()`` when some inputs failed."""


class InvalidSignatureError(HubwiseError):
    """A request does not come from HubSpot, or is too old. Do not process it."""


class WebhookDecodeError(HubwiseError):
    """A webhook comes from HubSpot, but its body does not have the expected shape."""


class APIError(HubwiseError):
    """A request to HubSpot failed."""


class APIConnectionError(APIError):
    """No usable response was received: network failure or timeout.

    For non-idempotent calls such as ``create``, HubSpot may still have processed the request.
    """


class ResponseDecodeError(APIError):
    """HubSpot answered successfully, but the body does not have the expected shape."""


class APIStatusError(APIError):
    """HubSpot answered with an error status code.

    ``body`` is the whole answer: the decoded JSON, or the text if it is not JSON.
    """

    def __init__(
        self,
        message: str,
        *,
        status_code: int,
        category: str | None = None,
        correlation_id: str | None = None,
        errors: Sequence[Mapping[str, Any]] = (),
        body: Any = None,
        policy_name: str | None = None,
        retry_after: float | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.category = category
        self.correlation_id = correlation_id
        self.errors = tuple(errors)
        self.body = body
        self.policy_name = policy_name
        self.retry_after = retry_after

    @override
    def __str__(self) -> str:
        details = [f"HTTP {self.status_code}"]
        if self.category:
            details.append(self.category)
        if self.correlation_id:
            details.append(f"correlation id {self.correlation_id}")
        return f"{self.message} ({', '.join(details)})"


class BadRequestError(APIStatusError):
    """400: the request is invalid."""


class AuthenticationError(APIStatusError):
    """401: the access token is missing, invalid or expired."""


class PermissionDeniedError(APIStatusError):
    """403: the access token lacks a required scope."""


class NotFoundError(APIStatusError):
    """404: the resource does not exist."""


class ConflictError(APIStatusError):
    """409: the resource already exists or was modified concurrently."""


class RateLimitError(APIStatusError):
    """429: a HubSpot quota is exhausted. ``policy_name`` tells which one."""


class ServerError(APIStatusError):
    """5xx: HubSpot failed to process the request."""
