"""Where access tokens come from."""

from abc import ABC, abstractmethod
from collections.abc import Awaitable, Callable

__all__ = ["AsyncTokenProvider", "Renewable", "TokenProvider", "async_token_provider", "token_provider"]

# Called before every request, so implementations should cache the token until it is about to expire.
type TokenProvider = Callable[[], str]
type AsyncTokenProvider = Callable[[], Awaitable[str]]


class Renewable(ABC):
    """A token provider that can get another token before the end of the current one."""

    @abstractmethod
    def invalidate(self, token: str) -> None:
        """Forget ``token``, which HubSpot refused, if it is still the current one."""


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
