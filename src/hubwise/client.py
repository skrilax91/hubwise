"""Entry points of the library."""

from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from types import TracebackType
from typing import Any, Self

import httpx

from hubwise._core.operation import Operation, Request, decode_json, upload
from hubwise._core.transport import AsyncTransport, SyncTransport
from hubwise._core.version import BASE_URL, DEFAULT_API_VERSION, check_version
from hubwise.auth import AsyncTokenProvider, TokenProvider, async_token_provider, token_provider
from hubwise.crm.associations import Associations, AsyncAssociations, DefaultLinkTypes
from hubwise.crm.exports import AsyncExports, Exports
from hubwise.crm.imports import AsyncImports, Imports
from hubwise.crm.lists import AsyncLists, Lists
from hubwise.crm.objects import AsyncObjects, Objects
from hubwise.crm.owners import AsyncOwners, Owners
from hubwise.crm.pipelines import AsyncPipelines, Pipelines
from hubwise.crm.properties import AsyncProperties, Properties
from hubwise.crm.schemas import AsyncSchemas, Schemas
from hubwise.email import AsyncEmail, Email
from hubwise.files import AsyncFiles, Files
from hubwise.models.base import CrmObject, Prop
from hubwise.ratelimit import AsyncRateLimiter, Bucket, InMemoryRateLimiter, RateLimiter
from hubwise.retry import RetryPolicy
from hubwise.users import AsyncUsers, Users

__all__ = ["DEFAULT_API_VERSION", "AsyncClient", "Client"]


class Client:
    """Synchronous HubSpot client. Reuse one instance: it holds the connections and the quotas.

    Pass a ``token``, or a function that returns a valid one as ``auth``.
    """

    def __init__(
        self,
        token: str | None = None,
        *,
        auth: TokenProvider | None = None,
        api_version: str = DEFAULT_API_VERSION,
        base_url: str = BASE_URL,
        timeout: float = 30.0,
        retry: RetryPolicy | None = None,
        rate_limiter: RateLimiter | None = None,
        http_client: httpx.Client | None = None,
    ) -> None:
        self.api_version = check_version(api_version)
        self._transport = SyncTransport(
            auth=token_provider(token, auth),
            base_url=base_url,
            timeout=timeout,
            retry=retry or RetryPolicy(),
            limiter=rate_limiter or InMemoryRateLimiter(),
            http_client=http_client,
        )
        self._link_types = DefaultLinkTypes(api_version)
        self.associations = Associations(self._transport, api_version)
        self.properties = Properties(self._transport, api_version)
        self.pipelines = Pipelines(self._transport, api_version)
        self.owners = Owners(self._transport, api_version)
        self.users = Users(self._transport, api_version)
        self.schemas = Schemas(self._transport, api_version)
        self.lists = Lists(self._transport, api_version)
        self.files = Files(self._transport, api_version)
        self.imports = Imports(self._transport, api_version)
        self.exports = Exports(self._transport, api_version)
        self.email = Email(self._transport, api_version)

    def objects[M: CrmObject](
        self, model: type[M], *, properties: Iterable[Prop[Any] | str] | None = None
    ) -> Objects[M]:
        """Access the records described by ``model``.

        Reads request the properties of the model, unless you choose others with ``properties``.
        """
        return Objects(self._transport, model, self.api_version, properties, self._link_types)

    def request(
        self,
        method: str,
        path: str,
        *,
        params: Mapping[str, str] | None = None,
        json: Any = None,
        form: Mapping[str, str] | None = None,
        files: Sequence[tuple[str, str | Path]] = (),
        bucket: Bucket = "default",
        idempotent: bool | None = None,
    ) -> Any:
        """Call any endpoint and return its decoded JSON, with the usual retries and rate limiting.

        POST requests are not retried after a server error unless ``idempotent`` is ``True``.
        ``files`` are pairs of a field name and a path, sent as multipart with the fields of ``form``.
        """
        return self._transport.execute(_raw(method, path, params, json, form, files, bucket, idempotent))

    def close(self) -> None:
        """Close the connections. A client passed as ``http_client`` is left open."""
        self._transport.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self, exc_type: type[BaseException] | None, exc: BaseException | None, traceback: TracebackType | None
    ) -> None:
        self.close()


class AsyncClient:
    """Asynchronous HubSpot client. Reuse one instance: it holds the connections and the quotas.

    Pass a ``token``, or a function that returns a valid one as ``auth``.
    """

    def __init__(
        self,
        token: str | None = None,
        *,
        auth: AsyncTokenProvider | None = None,
        api_version: str = DEFAULT_API_VERSION,
        base_url: str = BASE_URL,
        timeout: float = 30.0,
        retry: RetryPolicy | None = None,
        rate_limiter: AsyncRateLimiter | None = None,
        http_client: httpx.AsyncClient | None = None,
        max_concurrency: int = 5,
    ) -> None:
        if max_concurrency < 1:
            raise ValueError("max_concurrency must be at least 1")
        self.api_version = check_version(api_version)
        self._max_concurrency = max_concurrency
        self._transport = AsyncTransport(
            auth=async_token_provider(token, auth),
            base_url=base_url,
            timeout=timeout,
            retry=retry or RetryPolicy(),
            limiter=rate_limiter or InMemoryRateLimiter(),
            http_client=http_client,
        )
        self._link_types = DefaultLinkTypes(api_version)
        self.associations = AsyncAssociations(self._transport, api_version, max_concurrency)
        self.properties = AsyncProperties(self._transport, api_version, max_concurrency)
        self.pipelines = AsyncPipelines(self._transport, api_version)
        self.owners = AsyncOwners(self._transport, api_version)
        self.users = AsyncUsers(self._transport, api_version)
        self.schemas = AsyncSchemas(self._transport, api_version)
        self.lists = AsyncLists(self._transport, api_version, max_concurrency)
        self.files = AsyncFiles(self._transport, api_version)
        self.imports = AsyncImports(self._transport, api_version)
        self.exports = AsyncExports(self._transport, api_version)
        self.email = AsyncEmail(self._transport, api_version, max_concurrency)

    def objects[M: CrmObject](
        self, model: type[M], *, properties: Iterable[Prop[Any] | str] | None = None
    ) -> AsyncObjects[M]:
        """Access the records described by ``model``.

        Reads request the properties of the model, unless you choose others with ``properties``.
        """
        return AsyncObjects(
            self._transport, model, self.api_version, properties, self._link_types, self._max_concurrency
        )

    async def request(
        self,
        method: str,
        path: str,
        *,
        params: Mapping[str, str] | None = None,
        json: Any = None,
        form: Mapping[str, str] | None = None,
        files: Sequence[tuple[str, str | Path]] = (),
        bucket: Bucket = "default",
        idempotent: bool | None = None,
    ) -> Any:
        """Call any endpoint and return its decoded JSON, with the usual retries and rate limiting.

        POST requests are not retried after a server error unless ``idempotent`` is ``True``.
        ``files`` are pairs of a field name and a path, sent as multipart with the fields of ``form``.
        """
        return await self._transport.execute(_raw(method, path, params, json, form, files, bucket, idempotent))

    async def close(self) -> None:
        """Close the connections. A client passed as ``http_client`` is left open."""
        await self._transport.close()

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(
        self, exc_type: type[BaseException] | None, exc: BaseException | None, traceback: TracebackType | None
    ) -> None:
        await self.close()


def _raw(
    method: str,
    path: str,
    params: Mapping[str, str] | None,
    json: Any,
    form: Mapping[str, str] | None,
    files: Sequence[tuple[str, str | Path]],
    bucket: Bucket,
    idempotent: bool | None,
) -> Operation[Any]:
    # The path is appended to the base URL: this keeps the token from being sent to another host.
    if not path.startswith("/"):
        raise ValueError("path must start with '/'")
    if json is not None and (form is not None or files):
        raise ValueError("pass either json, or form and files")
    request = Request(
        method=method.upper(),
        path=path,
        params=params,
        json=json,
        form=form,
        files=[upload(field, file, None) for field, file in files],
        bucket=bucket,
        idempotent=idempotent,
    )
    return Operation(request, decode_json)
