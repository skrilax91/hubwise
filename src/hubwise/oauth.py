"""OAuth: install an app in HubSpot accounts, and keep their access tokens valid."""

import asyncio
import threading
from collections.abc import Awaitable, Callable, Iterable, Mapping
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from types import TracebackType
from typing import Literal, Self, override
from urllib.parse import quote, urlencode

import httpx
import msgspec

from hubwise._core.operation import Operation, Request, decoder, discard
from hubwise._core.transport import AsyncTransport, SyncTransport
from hubwise._core.version import BASE_URL, DEFAULT_API_VERSION, check_version
from hubwise.auth import Renewable
from hubwise.errors import AuthenticationError, BadRequestError
from hubwise.retry import RetryPolicy

__all__ = ["AsyncOAuthApp", "OAuthApp", "OAuthTokens", "TokenInfo"]

_AUTHORIZE_URL = "https://app.hubspot.com/oauth/authorize"
# Renew a little before the end, so that a token does not expire between this check and HubSpot's.
_MARGIN = timedelta(seconds=60)
_EXPIRED = datetime.min.replace(tzinfo=UTC)


@dataclass(frozen=True, slots=True, kw_only=True)
class OAuthTokens:
    """Tokens of one HubSpot account. Store ``refresh_token``: it is what gives the next ones."""

    access_token: str = field(repr=False)
    refresh_token: str = field(repr=False)
    expires_at: datetime
    """When the access token expires, in UTC."""
    account_id: str | None = None
    user_id: str | None = None
    scopes: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True, kw_only=True)
class TokenInfo:
    """What HubSpot knows about a token. Only ``active`` is set when the token is not valid."""

    active: bool
    account_id: str | None = None
    account_domain: str | None = None
    app_id: str | None = None
    user_id: str | None = None
    user_email: str | None = None
    scopes: tuple[str, ...] = ()
    expires_at: datetime | None = None


class _Tokens(msgspec.Struct, kw_only=True):
    access_token: str
    expires_in: int
    refresh_token: str | None = None
    hub_id: int | None = None
    user_id: int | None = None
    scopes: tuple[str, ...] | None = None


class _Info(msgspec.Struct, kw_only=True):
    active: bool
    hub_id: int | None = None
    hub_domain: str | None = None
    app_id: int | None = None
    user_id: int | None = None
    user: str | None = None
    scopes: tuple[str, ...] | None = None
    expires_in: int | None = None


_decode_tokens = decoder(_Tokens)
_decode_info = decoder(_Info)


class _Operations:
    def __init__(self, client_id: str, client_secret: str, redirect_uri: str, api_version: str) -> None:
        if not client_id or not client_secret:
            raise ValueError("the client ID and the client secret of the app are required")
        self._client_id = client_id
        self._credentials = {"client_id": client_id, "client_secret": client_secret}
        self._redirect_uri = redirect_uri
        self._path = f"/oauth/{check_version(api_version)}/token"

    def authorization_url(self, scopes: Iterable[str], optional_scopes: Iterable[str], state: str) -> str:
        if not state:
            raise ValueError("state is required: it proves that the answer comes from the user you sent to HubSpot")
        query = {
            "client_id": self._client_id,
            "redirect_uri": self._redirect_uri,
            "scope": _join(scopes),
            "optional_scope": _join(optional_scopes),
            "state": state,
        }
        return f"{_AUTHORIZE_URL}?{urlencode({k: v for k, v in query.items() if v}, quote_via=quote)}"

    def exchange(self, code: str) -> Operation[OAuthTokens]:
        form = {"grant_type": "authorization_code", "code": code, "redirect_uri": self._redirect_uri}
        # A code only works once, so an attempt that may have reached HubSpot is not repeated.
        return Operation(self._post("", form, idempotent=False), _read_tokens)

    def refresh(self, refresh_token: str) -> Operation[OAuthTokens]:
        form = {"grant_type": "refresh_token", "refresh_token": refresh_token}
        return Operation(self._post("", form), lambda content: _read_tokens(content, refresh_token))

    def introspect(self, token: str, kind: TokenKind) -> Operation[TokenInfo]:
        return Operation(self._post("/introspect", {"token": token, "token_type_hint": kind}), _read_info)

    def revoke(self, refresh_token: str) -> Operation[None]:
        return Operation(self._post("/revoke", {"token": refresh_token, "token_type_hint": "refresh_token"}), discard)

    def _post(self, path: str, form: Mapping[str, str], *, idempotent: bool = True) -> Request:
        return Request(method="POST", path=self._path + path, form={**form, **self._credentials}, idempotent=idempotent)


type TokenKind = Literal["access_token", "refresh_token"]


class OAuthApp:
    """A HubSpot app that accounts install with OAuth. One instance serves all of them."""

    def __init__(
        self,
        client_id: str,
        client_secret: str,
        *,
        redirect_uri: str,
        api_version: str = DEFAULT_API_VERSION,
        base_url: str = BASE_URL,
        timeout: float = 30.0,
        retry: RetryPolicy | None = None,
        http_client: httpx.Client | None = None,
    ) -> None:
        self._ops = _Operations(client_id, client_secret, redirect_uri, api_version)
        self._transport = SyncTransport(
            auth=None,
            base_url=base_url,
            timeout=timeout,
            retry=retry or RetryPolicy(),
            limiter=None,
            http_client=http_client,
        )

    def authorization_url(self, scopes: Iterable[str], *, state: str, optional_scopes: Iterable[str] = ()) -> str:
        """Return the page where a user accepts to install the app.

        HubSpot then redirects to ``redirect_uri`` with a ``code`` and the same ``state``. Use a random
        ``state``, and refuse the answer if it is not the one you gave to this user.
        """
        return self._ops.authorization_url(scopes, optional_scopes, state)

    def exchange(self, code: str) -> OAuthTokens:
        """Turn the ``code`` received on ``redirect_uri`` into tokens. A code only works once."""
        return self._transport.execute(self._ops.exchange(code))

    def refresh(self, refresh_token: str) -> OAuthTokens:
        """Get a new access token. You do not need it for the clients that use :meth:`auth`."""
        return self._transport.execute(self._ops.refresh(refresh_token))

    def introspect(self, token: str, *, kind: TokenKind = "access_token") -> TokenInfo:
        """Tell whether a token is valid, and for which account, user and scopes."""
        return self._transport.execute(self._ops.introspect(token, kind))

    def revoke(self, refresh_token: str) -> None:
        """Make a refresh token unusable."""
        self._transport.execute(self._ops.revoke(refresh_token))

    def auth(
        self, tokens: OAuthTokens | str, *, on_refresh: Callable[[OAuthTokens], object] | None = None
    ) -> OAuthSession:
        """Return what ``Client(auth=...)`` needs to access one account.

        Pass the tokens of the account, or just its refresh token. ``on_refresh`` receives the new
        tokens each time they change, to store them.
        """
        return OAuthSession(self.refresh, tokens, on_refresh)

    def close(self) -> None:
        """Close the connections. A client passed as ``http_client`` is left open."""
        self._transport.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self, exc_type: type[BaseException] | None, exc: BaseException | None, traceback: TracebackType | None
    ) -> None:
        self.close()


class AsyncOAuthApp:
    """A HubSpot app that accounts install with OAuth. One instance serves all of them."""

    def __init__(
        self,
        client_id: str,
        client_secret: str,
        *,
        redirect_uri: str,
        api_version: str = DEFAULT_API_VERSION,
        base_url: str = BASE_URL,
        timeout: float = 30.0,
        retry: RetryPolicy | None = None,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._ops = _Operations(client_id, client_secret, redirect_uri, api_version)
        self._transport = AsyncTransport(
            auth=None,
            base_url=base_url,
            timeout=timeout,
            retry=retry or RetryPolicy(),
            limiter=None,
            http_client=http_client,
        )

    def authorization_url(self, scopes: Iterable[str], *, state: str, optional_scopes: Iterable[str] = ()) -> str:
        """Return the page where a user accepts to install the app.

        HubSpot then redirects to ``redirect_uri`` with a ``code`` and the same ``state``. Use a random
        ``state``, and refuse the answer if it is not the one you gave to this user.
        """
        return self._ops.authorization_url(scopes, optional_scopes, state)

    async def exchange(self, code: str) -> OAuthTokens:
        """Turn the ``code`` received on ``redirect_uri`` into tokens. A code only works once."""
        return await self._transport.execute(self._ops.exchange(code))

    async def refresh(self, refresh_token: str) -> OAuthTokens:
        """Get a new access token. You do not need it for the clients that use :meth:`auth`."""
        return await self._transport.execute(self._ops.refresh(refresh_token))

    async def introspect(self, token: str, *, kind: TokenKind = "access_token") -> TokenInfo:
        """Tell whether a token is valid, and for which account, user and scopes."""
        return await self._transport.execute(self._ops.introspect(token, kind))

    async def revoke(self, refresh_token: str) -> None:
        """Make a refresh token unusable."""
        await self._transport.execute(self._ops.revoke(refresh_token))

    def auth(
        self, tokens: OAuthTokens | str, *, on_refresh: Callable[[OAuthTokens], Awaitable[object]] | None = None
    ) -> AsyncOAuthSession:
        """Return what ``AsyncClient(auth=...)`` needs to access one account.

        Pass the tokens of the account, or just its refresh token. ``on_refresh`` receives the new
        tokens each time they change, to store them.
        """
        return AsyncOAuthSession(self.refresh, tokens, on_refresh)

    async def close(self) -> None:
        """Close the connections. A client passed as ``http_client`` is left open."""
        await self._transport.close()

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(
        self, exc_type: type[BaseException] | None, exc: BaseException | None, traceback: TracebackType | None
    ) -> None:
        await self.close()


class OAuthSession(Renewable):
    """Token provider of one account. It can be shared between threads."""

    def __init__(
        self,
        refresh: Callable[[str], OAuthTokens],
        tokens: OAuthTokens | str,
        on_refresh: Callable[[OAuthTokens], object] | None,
    ) -> None:
        self._refresh = refresh
        self._tokens = _initial(tokens)
        self._on_refresh = on_refresh
        self._lock = threading.Lock()

    def __call__(self) -> str:
        if _is_fresh(tokens := self._tokens):
            return tokens.access_token
        with self._lock:
            # Another thread may have renewed it while this one was waiting.
            if not _is_fresh(self._tokens):
                try:
                    self._tokens = self._refresh(self._tokens.refresh_token)
                except BadRequestError as error:
                    raise _refused(error) from error
                if self._on_refresh is not None:
                    self._on_refresh(self._tokens)
            return self._tokens.access_token

    @override
    def invalidate(self, token: str) -> None:
        with self._lock:
            self._tokens = _invalidated(self._tokens, token)


class AsyncOAuthSession(Renewable):
    """Token provider of one account. It can be shared between tasks."""

    def __init__(
        self,
        refresh: Callable[[str], Awaitable[OAuthTokens]],
        tokens: OAuthTokens | str,
        on_refresh: Callable[[OAuthTokens], Awaitable[object]] | None,
    ) -> None:
        self._refresh = refresh
        self._tokens = _initial(tokens)
        self._on_refresh = on_refresh
        self._lock = asyncio.Lock()

    async def __call__(self) -> str:
        if _is_fresh(tokens := self._tokens):
            return tokens.access_token
        async with self._lock:
            # Another task may have renewed it while this one was waiting.
            if not _is_fresh(self._tokens):
                try:
                    self._tokens = await self._refresh(self._tokens.refresh_token)
                except BadRequestError as error:
                    raise _refused(error) from error
                if self._on_refresh is not None:
                    await self._on_refresh(self._tokens)
            return self._tokens.access_token

    @override
    def invalidate(self, token: str) -> None:
        self._tokens = _invalidated(self._tokens, token)


def _join(scopes: Iterable[str]) -> str:
    if isinstance(scopes, str):
        raise TypeError("scopes must be a list of strings, not a single string")
    return " ".join(scopes)


def _initial(tokens: OAuthTokens | str) -> OAuthTokens:
    if isinstance(tokens, str):
        tokens = OAuthTokens(access_token="", refresh_token=tokens, expires_at=_EXPIRED)
    if not tokens.refresh_token:
        raise ValueError("a refresh token is required")
    return tokens


def _is_fresh(tokens: OAuthTokens) -> bool:
    return tokens.expires_at - datetime.now(UTC) > _MARGIN


def _invalidated(tokens: OAuthTokens, refused: str) -> OAuthTokens:
    # Several requests may be refused with the same token: do not give up the one that replaced it.
    return replace(tokens, expires_at=_EXPIRED) if tokens.access_token == refused else tokens


def _refused(error: BadRequestError) -> AuthenticationError:
    """Tell a refused renewal apart from an invalid request, which batches handle differently."""
    return AuthenticationError(
        f"the access token could not be renewed: {error.message}",
        status_code=error.status_code,
        category=error.category,
        correlation_id=error.correlation_id,
    )


def _read_tokens(content: bytes, refresh_token: str = "") -> OAuthTokens:
    tokens = _decode_tokens(content)
    return OAuthTokens(
        access_token=tokens.access_token,
        refresh_token=tokens.refresh_token or refresh_token,
        expires_at=_after(tokens.expires_in),
        account_id=_id(tokens.hub_id),
        user_id=_id(tokens.user_id),
        scopes=tokens.scopes or (),
    )


def _read_info(content: bytes) -> TokenInfo:
    info = _decode_info(content)
    return TokenInfo(
        active=info.active,
        account_id=_id(info.hub_id),
        account_domain=info.hub_domain,
        app_id=_id(info.app_id),
        user_id=_id(info.user_id),
        user_email=info.user,
        scopes=info.scopes or (),
        expires_at=None if info.expires_in is None else _after(info.expires_in),
    )


def _after(seconds: int) -> datetime:
    return datetime.now(UTC) + timedelta(seconds=seconds)


def _id(value: int | None) -> str | None:
    return None if value is None else str(value)
