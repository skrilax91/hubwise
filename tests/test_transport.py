import asyncio
from collections.abc import Callable
from datetime import datetime, tzinfo
from pathlib import Path
from typing import override

import httpx
import pytest

from hubwise import (
    APIConnectionError,
    APIStatusError,
    AsyncClient,
    AsyncQuotaObserver,
    Bucket,
    Client,
    Contact,
    InMemoryRateLimiter,
    Quota,
    QuotaObserver,
    RateLimitError,
    RateLimits,
    ResponseDecodeError,
    ServerError,
)

from .conftest import FakeHubSpot, record, reply


def test_retry_after_is_honored(client: Client, hubspot: FakeHubSpot, sleeps: list[float]) -> None:
    hubspot.script(reply(429, {"policyName": "TEN_SECONDLY_ROLLING"}, Retry_After="3"), reply(json={"ok": True}))
    assert client.request("POST", "/x", json={}) == {"ok": True}
    assert sleeps == [3.0]


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("Thu, 17 Dec 2026 12:00:07 GMT", 7.0),
        ("Thu, 17 Dec 2026 12:00:07 -0000", 7.0),
        ("Thu, 17 Dec 2026 11:00:00 GMT", 0.0),
        ("soon", None),
    ],
)
def test_retry_after_as_a_date(
    client: Client, hubspot: FakeHubSpot, monkeypatch: pytest.MonkeyPatch, value: str, expected: float | None
) -> None:
    class Clock(datetime):
        @classmethod
        @override
        def now(cls, tz: tzinfo | None = None) -> Clock:
            return cls(2026, 12, 17, 12, tzinfo=tz)

    monkeypatch.setattr("hubwise._core.transport.datetime", Clock)
    hubspot.script(reply(429, {"policyName": "DAILY"}, Retry_After=value))
    with pytest.raises(RateLimitError) as caught:
        client.request("GET", "/x")
    assert caught.value.retry_after == expected


def test_errors_keep_the_whole_answer(client: Client, hubspot: FakeHubSpot) -> None:
    answer = {"message": "no", "context": {"id": ["7"]}, "validationResults": [{"name": "color"}]}
    hubspot.script(reply(409, answer), httpx.Response(404, text="<html>"), httpx.Response(400))
    for body in (answer, "<html>", ""):
        with pytest.raises(APIStatusError) as caught:
            client.request("GET", "/x")
        assert caught.value.body == body


def test_locked_record_waits_at_least_two_seconds(client: Client, hubspot: FakeHubSpot, sleeps: list[float]) -> None:
    hubspot.script(reply(423), reply())
    assert client.request("patch", "/x", json={}) is None
    assert sleeps == [2.0]


@pytest.mark.parametrize(
    "answer",
    [
        reply(429, {"message": "daily limit", "policyName": "DAILY"}),
        reply(429, {"message": "later"}, Retry_After="86400"),
    ],
)
def test_long_waits_fail_fast(
    client: Client, hubspot: FakeHubSpot, sleeps: list[float], answer: httpx.Response
) -> None:
    hubspot.script(answer)
    with pytest.raises(RateLimitError):
        client.request("GET", "/x")
    assert sleeps == []


def test_create_is_never_sent_twice_when_the_outcome_is_unknown(
    client: Client, hubspot: FakeHubSpot, sleeps: list[float]
) -> None:
    contacts = client.objects(Contact)
    hubspot.script(reply(502), httpx.ReadTimeout("timeout"))
    with pytest.raises(ServerError, match="Bad Gateway"):
        contacts.create(Contact(email="a@b.c"))
    with pytest.raises(APIConnectionError, match="timeout"):
        contacts.create(Contact(email="a@b.c"))
    assert len(hubspot.requests) == 2


def test_create_is_retried_when_nothing_was_sent(client: Client, hubspot: FakeHubSpot, sleeps: list[float]) -> None:
    hubspot.script(httpx.ConnectError("refused"), reply(201, record("1")))
    assert client.objects(Contact).create(Contact(email="a@b.c")).id == "1"


def test_gives_up_after_max_retries(client: Client, hubspot: FakeHubSpot, sleeps: list[float]) -> None:
    hubspot.script(*[reply(503)] * 5)
    with pytest.raises(ServerError):
        client.request("GET", "/x")
    assert len(sleeps) == 4


async def test_async_retries(aclient: AsyncClient, hubspot: FakeHubSpot, sleeps: list[float]) -> None:
    hubspot.script(reply(500), httpx.ReadError("reset"), reply(json=[1]))
    assert await aclient.request("GET", "/x") == [1]
    assert len(sleeps) == 2


def test_unusual_responses(client: Client, hubspot: FakeHubSpot) -> None:
    hubspot.script(reply(418, ["not", "an", "object"]), httpx.Response(499, content=b"<html>"), reply(json={"id": 1}))
    with pytest.raises(APIStatusError, match="HTTP 418"):
        client.request("GET", "/x")
    with pytest.raises(APIStatusError, match="unexpected response"):
        client.request("GET", "/x")
    with pytest.raises(ResponseDecodeError):
        client.objects(Contact).get("1")


def test_invalid_arguments() -> None:
    with pytest.raises(ValueError, match="token"):
        Client("")
    with Client("t") as hs, pytest.raises(ValueError, match="start with"):
        hs.request("GET", "https://example.com")
    with pytest.raises(ValueError, match="max_concurrency"):
        AsyncClient("t", max_concurrency=0)
    with pytest.raises(ValueError, match="at least 1"):
        InMemoryRateLimiter(RateLimits(search=0))


async def test_async_client_closes_its_connections() -> None:
    async with AsyncClient("t") as hs:
        pass
    assert hs._transport._http.is_closed


def test_sliding_window() -> None:
    now = 0.0
    limiter = InMemoryRateLimiter(RateLimits(default=2), clock=lambda: now)
    assert [limiter.reserve("default") for _ in range(5)] == [0.0, 0.0, 10.0, 10.0, 20.0]
    assert limiter.reserve("search") == 0.0
    now = 25.0
    assert limiter.reserve("default") == 0.0


def test_limiter_adjusts_to_the_account() -> None:
    now = 0.0
    limiter = InMemoryRateLimiter(clock=lambda: now)
    assert [limiter.reserve("default") for _ in range(101)][-2:] == [0.0, 10.0]
    limiter.completed("default", Quota(limit=190, remaining=0, interval=10.0))
    # 90 more requests fit in the window.
    assert [limiter.reserve("default") for _ in range(91)][-2:] == [0.0, 10.0]
    now = 100.0
    limiter.completed("default", Quota(limit=2, interval=5.0))
    assert [limiter.reserve("default") for _ in range(3)] == [0.0, 0.0, 5.0]


def test_limiter_ignores_what_is_not_the_general_limit() -> None:
    limiter = InMemoryRateLimiter(clock=lambda: 0.0)
    limiter.completed("associations", Quota(limit=1, interval=10.0))
    for quota in (None, Quota(daily_limit=1, daily_remaining=0), Quota(limit=0, interval=10.0)):
        limiter.completed("default", quota)
    assert limiter.reserve("associations") == limiter.reserve("associations") == 0.0
    assert limiter.reserve("default") == limiter.reserve("default") == 0.0


async def test_chosen_limits_are_kept() -> None:
    limiter = InMemoryRateLimiter(RateLimits(default=1), clock=lambda: 0.0)
    await limiter.acompleted("default", Quota(limit=190, interval=10.0))
    assert [await limiter.areserve("default") for _ in range(2)] == [0.0, 10.0]


def test_limiter_delays_requests(hubspot: FakeHubSpot, sleeps: list[float]) -> None:
    hubspot.script(reply(), reply())
    limiter = InMemoryRateLimiter(RateLimits(default=1), clock=lambda: 0.0)
    with (
        httpx.Client(transport=httpx.MockTransport(hubspot.handle)) as http,
        Client("t", http_client=http, rate_limiter=limiter) as hs,
    ):
        hs.request("GET", "/x")
        hs.request("GET", "/x")
    assert sleeps == [10.0]
    assert RateLimits.professional().default == 190


def test_files_are_sent_whole_at_every_attempt(
    client: Client, hubspot: FakeHubSpot, sleeps: list[float], tmp_path: Path
) -> None:
    file = tmp_path / "cat.txt"
    file.write_bytes(b"meow")
    bodies: list[bytes] = []

    def keep(status: int) -> Callable[[httpx.Request], httpx.Response]:
        def answer(request: httpx.Request) -> httpx.Response:
            bodies.append(request.read())
            return reply(status)

        return answer

    hubspot.script(keep(429), keep(201))
    client.request("POST", "/files", form={"folderPath": "/pets"}, files=[("file", file)])
    assert hubspot.requests[0].headers["Content-Type"].startswith("multipart/form-data")
    for body in bodies:
        assert b"meow" in body
        assert b'filename="cat.txt"' in body
        assert b"/pets" in body
    assert len(bodies) == 2


def test_json_and_files_are_exclusive(client: Client, tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="either"):
        client.request("POST", "/files", json={}, files=[("file", tmp_path / "cat.txt")])


async def test_async_files(sleeps: list[float], tmp_path: Path) -> None:
    file = tmp_path / "cat.txt"
    file.write_bytes(b"meow")
    bodies: list[bytes] = []

    async def handle(request: httpx.Request) -> httpx.Response:
        bodies.append(await request.aread())
        return reply(429 if len(bodies) == 1 else 201)

    http = httpx.AsyncClient(transport=httpx.MockTransport(handle))
    async with AsyncClient("token", http_client=http) as hs:
        await hs.request("POST", "/files", files=[("file", file)])
    assert [b"meow" in body for body in bodies] == [True, True]


class Recorder(QuotaObserver, AsyncQuotaObserver):
    """Counts the running requests, and keeps what HubSpot says."""

    def __init__(self, wait: float = 0.0) -> None:
        self.wait = wait
        self.running = 0
        self.seen: list[tuple[Bucket, Quota | None]] = []

    def reserve(self, bucket: Bucket) -> float:
        self.running += 1
        return self.wait

    async def areserve(self, bucket: Bucket) -> float:
        return self.reserve(bucket)

    @override
    def completed(self, bucket: Bucket, quota: Quota | None) -> None:
        self.running -= 1
        self.seen.append((bucket, quota))

    @override
    async def acompleted(self, bucket: Bucket, quota: Quota | None) -> None:
        await asyncio.sleep(0)
        self.completed(bucket, quota)


DAY = {"X_HubSpot_RateLimit_Daily": "1000", "X_HubSpot_RateLimit_Daily_Remaining": "900"}
WINDOW = {
    "X_HubSpot_RateLimit_Max": "190",
    "X_HubSpot_RateLimit_Remaining": "188",
    "X_HubSpot_RateLimit_Interval_Milliseconds": "10000",
}


def answers() -> list[httpx.Response | Exception]:
    return [
        reply(503, **DAY, **WINDOW),
        httpx.ReadTimeout("slow"),
        reply(429, **DAY),
        reply(200, X_HubSpot_RateLimit_Max="many"),
    ]


SEEN = [
    ("default", Quota(limit=190, remaining=188, interval=10.0, daily_limit=1000, daily_remaining=900)),
    ("default", None),
    ("default", Quota(daily_limit=1000, daily_remaining=900)),
    ("default", None),
]


def test_limiter_is_told_the_end_of_each_attempt(hubspot: FakeHubSpot, sleeps: list[float]) -> None:
    limiter = Recorder()
    hubspot.script(*answers())
    http = httpx.Client(transport=httpx.MockTransport(hubspot.handle))
    with http, Client("t", http_client=http, rate_limiter=limiter) as hs:
        hs.request("GET", "/x")
    assert limiter.seen == SEEN
    assert limiter.running == 0


async def test_async_limiter_is_told_the_end_of_each_attempt(hubspot: FakeHubSpot, sleeps: list[float]) -> None:
    limiter = Recorder()
    hubspot.script(*answers())
    http = httpx.AsyncClient(transport=httpx.MockTransport(hubspot.ahandle))
    async with http, AsyncClient("t", http_client=http, rate_limiter=limiter) as hs:
        await hs.request("GET", "/x")
    assert limiter.seen == SEEN
    assert limiter.running == 0


def test_limiter_is_told_when_nothing_was_sent(hubspot: FakeHubSpot) -> None:
    def no_token() -> str:
        raise LookupError

    limiter = Recorder()
    with Client(auth=no_token, rate_limiter=limiter) as hs, pytest.raises(LookupError):
        hs.request("GET", "/x")
    assert limiter.seen == [("default", None)]


@pytest.mark.parametrize("wait", [0.0, 60.0])
async def test_limiter_is_told_when_a_request_is_cancelled(wait: float) -> None:
    async def never(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(60)
        return reply()

    limiter = Recorder(wait)
    http = httpx.AsyncClient(transport=httpx.MockTransport(never))
    async with http, AsyncClient("t", http_client=http, rate_limiter=limiter) as hs:
        task = asyncio.create_task(hs.request("GET", "/x"))
        await asyncio.sleep(0.01)
        assert limiter.running == 1
        task.cancel()
        await asyncio.sleep(0)
        task.cancel()  # A second cancellation must not interrupt the limiter.
        with pytest.raises(asyncio.CancelledError):
            await task
        await asyncio.sleep(0.01)
    assert limiter.seen == [("default", None)]
