"""Where access tokens come from."""

from collections.abc import Awaitable, Callable

__all__ = ["AsyncTokenProvider", "TokenProvider", "async_token_provider", "token_provider"]

# Called before every request, so implementations should cache the token until it is about to expire.
type TokenProvider = Callable[[], str]
type AsyncTokenProvider = Callable[[], Awaitable[str]]


def token_provider(token: str | None, auth: TokenProvider | None) -> TokenProvider:
    """Return ``auth``, or a provider that always gives ``token``."""
    if auth is not None and token is None:
        return auth
    fixed = _fixed(token, auth)
    return lambda: fixed


def async_token_provider(token: str | None, auth: AsyncTokenProvider | None) -> AsyncTokenProvider:
    """Return ``auth``, or a provider that always gives ``token``."""
    if auth is not None and token is None:
        return auth
    fixed = _fixed(token, auth)

    async def provide() -> str:
        return fixed

    return provide


def _fixed(token: str | None, auth: object) -> str:
    if auth is not None:
        raise ValueError("pass either a token or auth, not both")
    if not token:
        raise ValueError("an access token is required")
    return token
