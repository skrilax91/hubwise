"""Shared fixtures: a scripted HubSpot server that runs in memory."""

import asyncio
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from typing import Any

import httpx
import msgspec
import pytest

from hubwise import AsyncClient, Client, RetryPolicy

type Reply = httpx.Response | Exception | Callable[[httpx.Request], httpx.Response]


def reply(status: int = 200, json: Any = None, **headers: str) -> httpx.Response:
    content = b"" if json is None else msgspec.json.encode(json)
    return httpx.Response(status, content=content, headers={k.replace("_", "-"): v for k, v in headers.items()})


def record(id: str, **properties: str | None) -> dict[str, Any]:
    return {
        "id": id,
        "properties": properties,
        "createdAt": "2026-01-01T00:00:00Z",
        "updatedAt": "2026-01-02T00:00:00Z",
        "archived": False,
    }


@dataclass
class FakeHubSpot:
    """Answers with the scripted replies, in order, and records what it receives."""

    replies: list[Reply] = field(default_factory=list)
    requests: list[httpx.Request] = field(default_factory=list)

    def script(self, *replies: Reply) -> None:
        self.replies.extend(replies)

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        assert self.replies, f"unexpected request: {request.method} {request.url}"
        answer = self.replies.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer(request) if callable(answer) else answer

    async def ahandle(self, request: httpx.Request) -> httpx.Response:
        return self.handle(request)

    def body(self, index: int = -1) -> Any:
        return msgspec.json.decode(self.requests[index].content)

    def path(self, index: int = -1) -> str:
        return self.requests[index].url.raw_path.decode().partition("?")[0]


@pytest.fixture
def hubspot() -> Iterator[FakeHubSpot]:
    fake = FakeHubSpot()
    yield fake
    assert not fake.replies, "some scripted replies were never requested"


@pytest.fixture
def client(hubspot: FakeHubSpot) -> Iterator[Client]:
    with httpx.Client(transport=httpx.MockTransport(hubspot.handle)) as http, Client("token", http_client=http) as hs:
        yield hs


@pytest.fixture
def aclient(hubspot: FakeHubSpot) -> AsyncClient:
    http = httpx.AsyncClient(transport=httpx.MockTransport(hubspot.ahandle))
    return AsyncClient("token", http_client=http, retry=RetryPolicy(base_delay=0))


@pytest.fixture
def sleeps(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """Record the delays instead of waiting."""
    recorded: list[float] = []

    async def asleep(delay: float) -> None:
        recorded.append(delay)

    monkeypatch.setattr(time, "sleep", recorded.append)
    monkeypatch.setattr(asyncio, "sleep", asleep)
    return recorded
