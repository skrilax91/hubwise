"""Tests against a real HubSpot account. They create and delete data: use a test account only."""

import os
import time
from collections.abc import Callable, Iterator
from contextlib import suppress
from uuid import uuid4

import pytest

from hubwise import Client, Company, Contact, CrmObject, Deal, HubwiseError, Ticket

type Retry = Callable[[Callable[[], bool]], None]


@pytest.fixture(scope="session")
def token() -> str:
    """The token of the test account, once we are sure that it is the expected account."""
    token, expected = os.environ.get("HUBSPOT_TOKEN"), os.environ.get("HUBSPOT_TEST_ACCOUNT_ID")
    if not token or not expected:
        pytest.exit("set HUBSPOT_TOKEN and HUBSPOT_TEST_ACCOUNT_ID, see CONTRIBUTING.md", returncode=2)
    with Client(token) as hs:
        actual = str(hs.request("GET", "/account-info/2026-03/details")["portalId"])
    if actual != expected:
        pytest.exit(f"this token opens account {actual}, not the test account {expected}", returncode=2)
    return token


@pytest.fixture(scope="session")
def hs(token: str) -> Iterator[Client]:
    with Client(token) as client:
        yield client


@pytest.fixture
def unique() -> str:
    """A name that no other test uses."""
    return f"hubwise{uuid4().hex[:10]}"


class Trash:
    """Archives what a test created, even when it fails."""

    def __init__(self, hs: Client) -> None:
        self._hs = hs
        self._objects: list[CrmObject] = []
        self._callbacks: list[Callable[[], object]] = []

    def add[M: CrmObject](self, *objects: M) -> M:
        self._objects.extend(objects)
        return objects[0]

    def call(self, callback: Callable[[], object]) -> None:
        self._callbacks.append(callback)

    def empty(self) -> None:
        for model in (Contact, Company, Deal, Ticket):
            ids = [obj.id for obj in self._objects if obj.object_type == model.object_type and obj.id]
            if ids:
                self._hs.objects(model).archive_many(ids)
        for callback in reversed(self._callbacks):
            with suppress(HubwiseError):
                callback()


@pytest.fixture
def trash(hs: Client) -> Iterator[Trash]:
    trash = Trash(hs)
    yield trash
    trash.empty()


@pytest.fixture
def eventually() -> Retry:
    """Wait for a condition, as HubSpot indexes changes with a delay."""

    def wait(condition: Callable[[], bool]) -> None:
        deadline = time.monotonic() + 90
        while not condition():
            assert time.monotonic() < deadline, "the condition was still false after 90 seconds"
            time.sleep(3)

    return wait
