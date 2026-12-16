"""The full flow needs a person in a browser: these tests only check how HubSpot's endpoints answer."""

from collections.abc import Iterator

import pytest

from hubwise import BadRequestError, OAuthApp, TokenInfo


@pytest.fixture
def app() -> Iterator[OAuthApp]:
    unknown = "00000000-0000-0000-0000-000000000000"
    with OAuthApp(unknown, unknown, redirect_uri="https://example.com/callback") as app:
        yield app


def test_unknown_tokens_are_refused(app: OAuthApp) -> None:
    with pytest.raises(BadRequestError) as caught:
        app.refresh("unknown")
    assert caught.value.category
    with pytest.raises(BadRequestError):
        app.exchange("unknown")


def test_unknown_token_is_inactive(app: OAuthApp) -> None:
    assert app.introspect("unknown") == TokenInfo(active=False)
