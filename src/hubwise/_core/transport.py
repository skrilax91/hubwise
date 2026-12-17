"""Executes operations. This is the only module that talks to the network."""

import asyncio
import time
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from http import HTTPStatus
from importlib.metadata import version
from typing import Any, BinaryIO
from urllib.parse import urlencode

import httpx
import msgspec

from hubwise._core.operation import Operation, Request
from hubwise.auth import AsyncTokenProvider, Renewable, TokenProvider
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
from hubwise.ratelimit import AsyncQuotaObserver, AsyncRateLimiter, Quota, QuotaObserver, RateLimiter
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


@dataclass(slots=True)
class _Slot:
    """One attempt, booked in the limiter."""

    quota: Quota | None = None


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
            "url": request.path if request.signed_url else self._base_url + request.path,
            "params": request.params,
            "headers": self._headers,
            "timeout": self._timeout,
        }
        if request.json is not None:
            arguments["content"] = msgspec.json.encode(request.json)
            arguments["headers"] = {**self._headers, "Content-Type": "application/json"}
        elif request.files:
            arguments["data"] = request.form
        elif request.form is not None:
            arguments["content"] = urlencode(request.form).encode()
            arguments["headers"] = {**self._headers, "Content-Type": "application/x-www-form-urlencoded"}
        return arguments

    @contextmanager
    def _prepare(self, request: Request, arguments: dict[str, Any], token: str | None) -> Iterator[dict[str, Any]]:
        """Give the arguments of one attempt. Files are opened each time, to be sent from the start."""
        arguments = self._authorize(arguments, token)
        opened: list[BinaryIO] = []
        try:
            if request.files:
                files: list[tuple[str, tuple[str, bytes | BinaryIO]]] = []
                for upload in request.files:
                    content: bytes | BinaryIO
                    if isinstance(upload.content, bytes):
                        content = upload.content
                    else:
                        content = upload.content.open("rb")
                        opened.append(content)
                    files.append((upload.field, (upload.name, content)))
                arguments = {**arguments, "files": files}
            yield arguments
        finally:
            for file in opened:
                file.close()

    def _authorize(self, arguments: dict[str, Any], token: str | None) -> dict[str, Any]:
        if token is None:
            return arguments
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
            # A signed URL gives access to the file: keep it out of the logs.
            path = "signed URL" if request.signed_url else request.path
            raise APIConnectionError(f"{request.method} {path} failed: {reason}") from exc
        return delay


class SyncTransport(_Transport):
    def __init__(
        self,
        *,
        auth: TokenProvider | None,
        base_url: str,
        timeout: float,
        retry: RetryPolicy,
        limiter: RateLimiter | None,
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
            response: httpx.Response | None = None
            with self._slot(request) as slot:
                token = self._auth() if self._auth and not request.signed_url else None
                try:
                    with self._prepare(request, arguments, token) as prepared:
                        response = self._http.request(**prepared)
                    slot.quota = _quota(response)
                except httpx.RequestError as exc:
                    delay = self._on_failure(attempt, request, exc)
            if response is not None:
                if response.is_success:
                    return operation.decode(response.content)
                # The token may have expired on the way: try once more if the provider has another one.
                if response.status_code == 401 and self._auth and token and not renewed:
                    if isinstance(self._auth, Renewable):
                        self._auth.invalidate(token)
                    if self._auth() != token:
                        renewed = True
                        continue
                delay = self._on_status(attempt, request, response)
            time.sleep(delay)
            attempt += 1

    @contextmanager
    def _slot(self, request: Request) -> Iterator[_Slot]:
        """Wait for the turn of one attempt, and tell the limiter when it ends."""
        slot = _Slot()
        limiter = None if request.signed_url else self._limiter
        if limiter is None:
            yield slot
            return
        wait = limiter.reserve(request.bucket)
        try:
            if wait:
                time.sleep(wait)
            yield slot
        finally:
            if isinstance(limiter, QuotaObserver):
                limiter.completed(request.bucket, slot.quota)

    def close(self) -> None:
        if self._owns_http:
            self._http.close()


class AsyncTransport(_Transport):
    def __init__(
        self,
        *,
        auth: AsyncTokenProvider | None,
        base_url: str,
        timeout: float,
        retry: RetryPolicy,
        limiter: AsyncRateLimiter | None,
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
            response: httpx.Response | None = None
            async with self._slot(request) as slot:
                token = await self._auth() if self._auth and not request.signed_url else None
                try:
                    with self._prepare(request, arguments, token) as prepared:
                        response = await self._http.request(**prepared)
                    slot.quota = _quota(response)
                except httpx.RequestError as exc:
                    delay = self._on_failure(attempt, request, exc)
            if response is not None:
                if response.is_success:
                    return operation.decode(response.content)
                # The token may have expired on the way: try once more if the provider has another one.
                if response.status_code == 401 and self._auth and token and not renewed:
                    if isinstance(self._auth, Renewable):
                        self._auth.invalidate(token)
                    if await self._auth() != token:
                        renewed = True
                        continue
                delay = self._on_status(attempt, request, response)
            await asyncio.sleep(delay)
            attempt += 1

    @asynccontextmanager
    async def _slot(self, request: Request) -> AsyncIterator[_Slot]:
        """Wait for the turn of one attempt, and tell the limiter when it ends."""
        slot = _Slot()
        limiter = None if request.signed_url else self._limiter
        if limiter is None:
            yield slot
            return
        wait = await limiter.areserve(request.bucket)
        try:
            if wait:
                await asyncio.sleep(wait)
            yield slot
        finally:
            if isinstance(limiter, AsyncQuotaObserver):
                # Shielded, so that a limiter that counts running requests never misses the end of one.
                await asyncio.shield(limiter.acompleted(request.bucket, slot.quota))

    async def close(self) -> None:
        if self._owns_http:
            await self._http.aclose()


def _status_error(response: httpx.Response) -> APIStatusError:
    status = response.status_code
    try:
        decoded = msgspec.json.decode(response.content)
    except msgspec.DecodeError, UnicodeDecodeError:
        decoded = response.text
    body: dict[str, Any] = decoded if isinstance(decoded, dict) else {}
    errors = body.get("errors")
    error_type = _ERRORS.get(status, ServerError if status >= 500 else APIStatusError)
    return error_type(
        str(body.get("message") or _phrase(status)),
        status_code=status,
        # The OAuth endpoints use the "error" of RFC 6749.
        category=body.get("category") or body.get("errorType") or body.get("error"),
        correlation_id=body.get("correlationId"),
        errors=[error for error in errors if isinstance(error, dict)] if isinstance(errors, list) else (),
        body=decoded,
        policy_name=body.get("policyName"),
        retry_after=_retry_after(response),
    )


def _quota(response: httpx.Response) -> Quota | None:
    def read(name: str) -> int | None:
        try:
            return int(response.headers[f"X-HubSpot-RateLimit-{name}"])
        except KeyError, ValueError:
            return None

    interval = read("Interval-Milliseconds")
    quota = Quota(
        limit=read("Max"),
        remaining=read("Remaining"),
        interval=None if interval is None else interval / 1000,
        daily_limit=read("Daily"),
        daily_remaining=read("Daily-Remaining"),
    )
    return None if quota == Quota() else quota


def _phrase(status: int) -> str:
    try:
        return HTTPStatus(status).phrase
    except ValueError:
        return "unexpected response"


def _retry_after(response: httpx.Response) -> float | None:
    """Read the delay, given in seconds or as a date."""
    value = response.headers.get("Retry-After", "")
    try:
        return max(0.0, float(value))
    except ValueError:
        pass
    try:
        date = parsedate_to_datetime(value)
    except ValueError:
        return None
    # HTTP dates are in UTC, even when they do not say it.
    date = date if date.tzinfo else date.replace(tzinfo=UTC)
    return max(0.0, (date - datetime.now(UTC)).total_seconds())
