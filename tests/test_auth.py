from collections.abc import Iterator

import httpx
import pytest

from hubwise import AsyncClient, AuthenticationError, Client, Contact

from .conftest import FakeHubSpot, record, reply


def sent_tokens(hubspot: FakeHubSpot) -> list[str]:
    return [request.headers["Authorization"].removeprefix("Bearer ") for request in hubspot.requests]


@pytest.fixture
def http(hubspot: FakeHubSpot) -> Iterator[httpx.Client]:
    with httpx.Client(transport=httpx.MockTransport(hubspot.handle)) as http:
        yield http


def test_provider_is_asked_before_every_request(http: httpx.Client, hubspot: FakeHubSpot, sleeps: list[float]) -> None:
    tokens = iter(["a", "b", "c"])
    hubspot.script(reply(), reply(503), reply())
    hs = Client(auth=lambda: next(tokens), http_client=http)
    hs.request("GET", "/x")
    hs.request("GET", "/x")
    assert sent_tokens(hubspot) == ["a", "b", "c"]


def test_expired_token_is_replaced_even_for_a_create(http: httpx.Client, hubspot: FakeHubSpot) -> None:
    current = "old"

    def expire(request: httpx.Request) -> httpx.Response:
        nonlocal current
        current = "new"
        return reply(401)

    hubspot.script(expire, reply(201, record("1")))
    hs = Client(auth=lambda: current, http_client=http)
    assert hs.objects(Contact).create(Contact(email="a@b.c")).id == "1"
    assert sent_tokens(hubspot) == ["old", "new"]


def test_unauthorized_is_raised_when_the_token_is_unchanged(client: Client, hubspot: FakeHubSpot) -> None:
    hubspot.script(reply(401))
    with pytest.raises(AuthenticationError):
        client.request("GET", "/x")


def test_unauthorized_is_retried_only_once(http: httpx.Client, hubspot: FakeHubSpot) -> None:
    tokens = iter("abcdef")
    hubspot.script(reply(401), reply(401))
    with pytest.raises(AuthenticationError):
        Client(auth=lambda: next(tokens), http_client=http).request("GET", "/x")


async def test_async_provider(hubspot: FakeHubSpot) -> None:
    current = "old"

    async def provide() -> str:
        return current

    def expire(request: httpx.Request) -> httpx.Response:
        nonlocal current
        current = "new"
        return reply(401)

    hubspot.script(expire, reply(json=1), reply(401))
    async with httpx.AsyncClient(transport=httpx.MockTransport(hubspot.ahandle)) as http:
        hs = AsyncClient(auth=provide, http_client=http)
        assert await hs.request("GET", "/x") == 1
        with pytest.raises(AuthenticationError):
            await hs.request("GET", "/x")
    assert sent_tokens(hubspot) == ["old", "new", "new"]


def test_provider_errors_reach_the_caller() -> None:
    def fail() -> str:
        raise LookupError("no token for this account")

    with Client(auth=fail) as hs, pytest.raises(LookupError, match="no token"):
        hs.request("GET", "/x")
    with Client(auth=lambda: "") as hs, pytest.raises(ValueError, match="empty token"):
        hs.request("GET", "/x")


async def test_provider_errors_are_not_wrapped_in_async_batches() -> None:
    async def fail() -> str:
        raise LookupError("no token for this account")

    async with AsyncClient(auth=fail) as hs:
        with pytest.raises(LookupError, match="no token"):
            await hs.objects(Contact).archive_many([str(i) for i in range(150)])


@pytest.mark.parametrize("client", [Client, AsyncClient])
def test_exactly_one_source_is_required(client: type[Client | AsyncClient]) -> None:
    with pytest.raises(ValueError, match="required"):
        client()
    with pytest.raises(ValueError, match="not both"):
        client("token", auth=lambda: "token")  # type: ignore[arg-type,return-value]
