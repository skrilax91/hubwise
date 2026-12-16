import asyncio
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import parse_qsl, urlsplit

import httpx
import pytest

from hubwise import (
    APIConnectionError,
    AsyncClient,
    AsyncOAuthApp,
    AuthenticationError,
    BadRequestError,
    Client,
    Contact,
    OAuthApp,
    OAuthTokens,
    RetryPolicy,
    TokenInfo,
)

from .conftest import FakeHubSpot, reply

REDIRECT = "https://example.com/callback"
CREDENTIALS = {"client_id": "id", "client_secret": "s&cret"}
REFUSED = {"error": "invalid_grant", "status": "BAD_REFRESH_TOKEN", "message": "refresh token is invalid"}


@pytest.fixture
def http(hubspot: FakeHubSpot) -> Iterator[httpx.Client]:
    with httpx.Client(transport=httpx.MockTransport(hubspot.handle)) as http:
        yield http


@pytest.fixture
def app(http: httpx.Client) -> OAuthApp:
    return OAuthApp("id", "s&cret", redirect_uri=REDIRECT, http_client=http)


@pytest.fixture
def ahttp(hubspot: FakeHubSpot) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(hubspot.ahandle))


@pytest.fixture
def aapp(ahttp: httpx.AsyncClient) -> AsyncOAuthApp:
    return AsyncOAuthApp("id", "s&cret", redirect_uri=REDIRECT, http_client=ahttp, retry=RetryPolicy(base_delay=0))


def granted(access_token: str = "new", **fields: Any) -> httpx.Response:
    return reply(json={"access_token": access_token, "expires_in": 1800, "token_type": "bearer", **fields})


def tokens(lifetime: float, access_token: str = "old") -> OAuthTokens:
    expires_at = datetime.now(UTC) + timedelta(seconds=lifetime)
    return OAuthTokens(access_token=access_token, refresh_token="refresh", expires_at=expires_at)


def form(hubspot: FakeHubSpot, index: int = -1) -> dict[str, str]:
    request = hubspot.requests[index]
    assert request.headers["Content-Type"] == "application/x-www-form-urlencoded"
    assert "Authorization" not in request.headers
    assert not request.url.query, "secrets must not be in the URL"
    return dict(parse_qsl(request.content.decode()))


def bearers(hubspot: FakeHubSpot) -> list[str]:
    headers = [request.headers.get("Authorization") for request in hubspot.requests]
    return [header.removeprefix("Bearer ") for header in headers if header]


def test_authorization_url(app: OAuthApp) -> None:
    url = app.authorization_url(["oauth", "crm.objects.contacts.read"], optional_scopes=["tickets"], state="a b&c")
    assert url.startswith("https://app.hubspot.com/oauth/authorize?")
    assert "+" not in url
    assert dict(parse_qsl(urlsplit(url).query)) == {
        "client_id": "id",
        "redirect_uri": REDIRECT,
        "scope": "oauth crm.objects.contacts.read",
        "optional_scope": "tickets",
        "state": "a b&c",
    }
    assert "optional_scope" not in app.authorization_url(["oauth"], state="x")


def test_authorization_url_refuses_mistakes(app: OAuthApp) -> None:
    with pytest.raises(ValueError, match="state"):
        app.authorization_url(["oauth"], state="")
    with pytest.raises(TypeError, match="list"):
        app.authorization_url("oauth", state="x")


def test_exchange(app: OAuthApp, hubspot: FakeHubSpot) -> None:
    hubspot.script(granted("access", refresh_token="refresh", hub_id=12, user_id=3, scopes=["oauth"]))
    result = app.exchange("code")
    assert hubspot.path() == "/oauth/2026-09/token"
    assert form(hubspot) == {
        "grant_type": "authorization_code",
        "code": "code",
        "redirect_uri": REDIRECT,
        **CREDENTIALS,
    }
    assert (result.access_token, result.refresh_token) == ("access", "refresh")
    assert (result.account_id, result.user_id, result.scopes) == ("12", "3", ("oauth",))
    assert timedelta(minutes=29) < result.expires_at - datetime.now(UTC) <= timedelta(minutes=30)
    assert "access" not in repr(result)
    assert "refresh" not in repr(result)


def test_exchange_is_not_repeated_when_the_outcome_is_unknown(app: OAuthApp, hubspot: FakeHubSpot) -> None:
    hubspot.script(httpx.ReadTimeout("slow"))
    with pytest.raises(APIConnectionError):
        app.exchange("code")


def test_refresh_keeps_the_refresh_token_when_there_is_no_new_one(app: OAuthApp, hubspot: FakeHubSpot) -> None:
    hubspot.script(granted(), granted(refresh_token="other"))
    assert app.refresh("refresh").refresh_token == "refresh"
    assert form(hubspot) == {"grant_type": "refresh_token", "refresh_token": "refresh", **CREDENTIALS}
    assert app.refresh("refresh").refresh_token == "other"


def test_errors_have_the_oauth_category(app: OAuthApp, hubspot: FakeHubSpot) -> None:
    hubspot.script(reply(400, REFUSED))
    with pytest.raises(BadRequestError) as caught:
        app.refresh("refresh")
    assert caught.value.category == "invalid_grant"


def test_introspect(app: OAuthApp, hubspot: FakeHubSpot) -> None:
    answer = {"active": True, "hub_id": 12, "hub_domain": "a.com", "app_id": 4, "user_id": 3, "user": "a@b.c"}
    hubspot.script(reply(json={**answer, "scopes": ["oauth"], "expires_in": 60}), reply(json={"active": False}))
    info = app.introspect("access")
    assert hubspot.path() == "/oauth/2026-09/token/introspect"
    assert form(hubspot) == {"token": "access", "token_type_hint": "access_token", **CREDENTIALS}
    assert info.active
    assert (info.account_id, info.account_domain, info.app_id) == ("12", "a.com", "4")
    assert (info.user_id, info.user_email, info.scopes) == ("3", "a@b.c", ("oauth",))
    assert info.expires_at is not None
    assert app.introspect("refresh", kind="refresh_token") == TokenInfo(active=False)
    assert form(hubspot)["token_type_hint"] == "refresh_token"


def test_revoke(app: OAuthApp, hubspot: FakeHubSpot) -> None:
    hubspot.script(reply())
    app.revoke("refresh")
    assert hubspot.path() == "/oauth/2026-09/token/revoke"
    assert form(hubspot) == {"token": "refresh", "token_type_hint": "refresh_token", **CREDENTIALS}


def test_client_renews_its_token_only_when_needed(app: OAuthApp, http: httpx.Client, hubspot: FakeHubSpot) -> None:
    saved: list[OAuthTokens] = []
    hubspot.script(granted(), reply(), reply())
    hs = Client(auth=app.auth("refresh", on_refresh=saved.append), http_client=http)
    hs.request("GET", "/x")
    hs.request("GET", "/x")
    assert bearers(hubspot) == ["new", "new"]
    assert [item.access_token for item in saved] == ["new"]


def test_valid_token_is_used_and_renewed_before_the_end(
    app: OAuthApp, http: httpx.Client, hubspot: FakeHubSpot
) -> None:
    hubspot.script(reply(), granted(), reply())
    Client(auth=app.auth(tokens(90)), http_client=http).request("GET", "/x")
    Client(auth=app.auth(tokens(30)), http_client=http).request("GET", "/x")
    assert bearers(hubspot) == ["old", "new"]


def test_token_refused_by_hubspot_is_renewed(app: OAuthApp, http: httpx.Client, hubspot: FakeHubSpot) -> None:
    hubspot.script(reply(401), granted(), reply(), reply(401), granted("newer"), reply(401))
    hs = Client(auth=app.auth(tokens(1800)), http_client=http)
    hs.request("GET", "/x")
    with pytest.raises(AuthenticationError):
        hs.request("GET", "/x")
    assert bearers(hubspot) == ["old", "new", "new", "newer"]


def test_late_refusal_does_not_drop_the_new_token(app: OAuthApp, hubspot: FakeHubSpot) -> None:
    hubspot.script(granted())
    session = app.auth(tokens(1800))
    session.invalidate("old")
    assert session() == "new"
    session.invalidate("old")
    assert session() == "new"


def test_refused_renewal_is_an_authentication_error(app: OAuthApp, http: httpx.Client, hubspot: FakeHubSpot) -> None:
    hubspot.script(reply(400, REFUSED), reply(400, REFUSED))
    hs = Client(auth=app.auth("refresh"), http_client=http)
    with pytest.raises(AuthenticationError, match="could not be renewed: refresh token is invalid") as caught:
        hs.request("GET", "/x")
    assert caught.value.category == "invalid_grant"
    # In a batch, it must not look like an invalid input.
    result = hs.objects(Contact).archive_many(["1", "2"])
    assert [failure.inputs for failure in result.failed] == [("1", "2")]


def test_failure_to_save_reaches_the_caller(app: OAuthApp, http: httpx.Client, hubspot: FakeHubSpot) -> None:
    def fail(_: OAuthTokens) -> None:
        raise OSError("disk full")

    hubspot.script(granted())
    with pytest.raises(OSError, match="disk full"):
        Client(auth=app.auth("refresh", on_refresh=fail), http_client=http).request("GET", "/x")


def test_threads_share_one_renewal(app: OAuthApp, hubspot: FakeHubSpot) -> None:
    hubspot.script(granted())
    session = app.auth("refresh")
    with ThreadPoolExecutor(8) as pool:
        assert set(pool.map(lambda _: session(), range(50))) == {"new"}


async def test_async_flow(aapp: AsyncOAuthApp, ahttp: httpx.AsyncClient, hubspot: FakeHubSpot) -> None:
    saved: list[OAuthTokens] = []

    async def save(item: OAuthTokens) -> None:
        saved.append(item)

    assert "state=x" in aapp.authorization_url(["oauth"], state="x")
    hubspot.script(granted("a", refresh_token="refresh"), reply(json={"active": True}), reply())
    first = await aapp.exchange("code")
    assert (await aapp.introspect("a")).active
    await aapp.revoke("other")

    hubspot.script(reply(401), granted("b"), reply())
    hs = AsyncClient(auth=aapp.auth(first, on_refresh=save), http_client=ahttp)
    await hs.request("GET", "/x")
    assert bearers(hubspot) == ["a", "b"]
    assert [item.access_token for item in saved] == ["b"]


async def test_tasks_share_one_renewal(aapp: AsyncOAuthApp, hubspot: FakeHubSpot) -> None:
    hubspot.script(granted(), reply(400, REFUSED))
    session = aapp.auth("refresh")
    assert set(await asyncio.gather(*(session() for _ in range(50)))) == {"new"}
    session.invalidate("new")
    with pytest.raises(AuthenticationError):
        await session()


async def test_apps_close_their_own_connections() -> None:
    with OAuthApp("id", "secret", redirect_uri=REDIRECT):
        pass
    async with AsyncOAuthApp("id", "secret", redirect_uri=REDIRECT):
        pass


def test_missing_settings_are_refused(app: OAuthApp) -> None:
    with pytest.raises(ValueError, match="client secret"):
        OAuthApp("id", "", redirect_uri=REDIRECT)
    with pytest.raises(ValueError, match="API version"):
        OAuthApp("id", "secret", redirect_uri=REDIRECT, api_version="v1")
    with pytest.raises(ValueError, match="refresh token"):
        app.auth("")
