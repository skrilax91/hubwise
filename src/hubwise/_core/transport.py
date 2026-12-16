"""Executes operations. This is the only module that talks to the network."""

import asyncio
import time
from http import HTTPStatus
from importlib.metadata import version
from typing import Any

import httpx
import msgspec

from hubwise._core.operation import Operation, Request
from hubwise.auth import AsyncTokenProvider, TokenProvider
from hubwise.errors import (
    APIConnectionError,
    APIStatusError,
    AuthenticationError,
    BadRequestError,
    ConflictError,
    NotFoundError,
    PermissionDeniedError,
    RateLimitError,
    ServerError,
)
from hubwise.ratelimit import AsyncRateLimiter, RateLimiter
from hubwise.retry import RetryPolicy

__all__ = ["AsyncTransport", "SyncTransport"]

_ERRORS: dict[int, type[APIStatusError]] = {
    400: BadRequestError,
    401: AuthenticationError,
    403: PermissionDeniedError,
    404: NotFoundError,
    409: ConflictError,
    429: RateLimitError,
}
# These failures happen before anything is sent, so repeating the request is always safe.
_NOT_SENT = (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout)


class _Transport:
    def __init__(self, *, base_url: str, timeout: float, retry: RetryPolicy) -> None:
        self._headers = {
            "Accept": "application/json",
            "User-Agent": f"hubwise/{version('hubwise')}",
        }
        self._base_url = base_url.rstrip("/")
        self._timeout = timeout
        self._retry = retry

    def _arguments(self, request: Request) -> dict[str, Any]:
        arguments: dict[str, Any] = {
            "method": request.method,
            "url": self._base_url + request.path,
            "params": request.params,
            "headers": self._headers,
            "timeout": self._timeout,
        }
        if request.json is not None:
            arguments["content"] = msgspec.json.encode(request.json)
            arguments["headers"] = {**self._headers, "Content-Type": "application/json"}
        return arguments

    def _authorize(self, arguments: dict[str, Any], token: str) -> dict[str, Any]:
        if not token:
            raise ValueError("the token provider returned an empty token")
        return {**arguments, "headers": {**arguments["headers"], "Authorization": f"Bearer {token}"}}

    def _on_status(self, attempt: int, request: Request, response: httpx.Response) -> float:
        """Return the delay before the next attempt, or raise."""
        error = _status_error(response)
        delay = self._retry.after_status(attempt, error, idempotent=request.can_repeat)
        if delay is None:
            raise error
        return delay

    def _on_failure(self, attempt: int, request: Request, exc: httpx.RequestError) -> float:
        """Return the delay before the next attempt, or raise."""
        sent = not isinstance(exc, _NOT_SENT)
        delay = self._retry.after_connection_error(attempt, idempotent=request.can_repeat, sent=sent)
        if delay is None:
            reason = str(exc) or type(exc).__name__
            raise APIConnectionError(f"{request.method} {request.path} failed: {reason}") from exc
        return delay


class SyncTransport(_Transport):
    def __init__(
        self,
        *,
        auth: TokenProvider,
        base_url: str,
        timeout: float,
        retry: RetryPolicy,
        limiter: RateLimiter,
        http_client: httpx.Client | None,
    ) -> None:
        super().__init__(base_url=base_url, timeout=timeout, retry=retry)
        self._auth = auth
        self._limiter = limiter
        self._owns_http = http_client is None
        self._http = http_client or httpx.Client()

    def execute[T](self, operation: Operation[T]) -> T:
        request = operation.request
        arguments = self._arguments(request)
        attempt = 0
        renewed = False
        while True:
            if wait := self._limiter.reserve(request.bucket):
                time.sleep(wait)
            token = self._auth()
            try:
                response = self._http.request(**self._authorize(arguments, token))
            except httpx.RequestError as exc:
                delay = self._on_failure(attempt, request, exc)
            else:
                if response.is_success:
                    return operation.decode(response.content)
                # The token may have expired on the way: try once more if the provider has another one.
                if response.status_code == 401 and not renewed and self._auth() != token:
                    renewed = True
                    continue
                delay = self._on_status(attempt, request, response)
            time.sleep(delay)
            attempt += 1

    def close(self) -> None:
        if self._owns_http:
            self._http.close()


class AsyncTransport(_Transport):
    def __init__(
        self,
        *,
        auth: AsyncTokenProvider,
        base_url: str,
        timeout: float,
        retry: RetryPolicy,
        limiter: AsyncRateLimiter,
        http_client: httpx.AsyncClient | None,
    ) -> None:
        super().__init__(base_url=base_url, timeout=timeout, retry=retry)
        self._auth = auth
        self._limiter = limiter
        self._owns_http = http_client is None
        self._http = http_client or httpx.AsyncClient()

    async def execute[T](self, operation: Operation[T]) -> T:
        request = operation.request
        arguments = self._arguments(request)
        attempt = 0
        renewed = False
        while True:
            if wait := await self._limiter.areserve(request.bucket):
                await asyncio.sleep(wait)
            token = await self._auth()
            try:
                response = await self._http.request(**self._authorize(arguments, token))
            except httpx.RequestError as exc:
                delay = self._on_failure(attempt, request, exc)
            else:
                if response.is_success:
                    return operation.decode(response.content)
                # The token may have expired on the way: try once more if the provider has another one.
                if response.status_code == 401 and not renewed and await self._auth() != token:
                    renewed = True
                    continue
                delay = self._on_status(attempt, request, response)
            await asyncio.sleep(delay)
            attempt += 1

    async def close(self) -> None:
        if self._owns_http:
            await self._http.aclose()


def _status_error(response: httpx.Response) -> APIStatusError:
    status = response.status_code
    body: dict[str, Any] = {}
    try:
        decoded = msgspec.json.decode(response.content)
    except msgspec.DecodeError, UnicodeDecodeError:
        decoded = None
    if isinstance(decoded, dict):
        body = decoded
    errors = body.get("errors")
    error_type = _ERRORS.get(status, ServerError if status >= 500 else APIStatusError)
    return error_type(
        str(body.get("message") or _phrase(status)),
        status_code=status,
        category=body.get("category") or body.get("errorType"),
        correlation_id=body.get("correlationId"),
        errors=[error for error in errors if isinstance(error, dict)] if isinstance(errors, list) else (),
        policy_name=body.get("policyName"),
        retry_after=_retry_after(response),
    )


def _phrase(status: int) -> str:
    try:
        return HTTPStatus(status).phrase
    except ValueError:
        return "unexpected response"


def _retry_after(response: httpx.Response) -> float | None:
    try:
        return max(0.0, float(response.headers["Retry-After"]))
    except KeyError, ValueError:
        return None
