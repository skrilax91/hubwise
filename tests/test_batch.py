"""Isolation of the inputs that make HubSpot reject a whole request."""

from collections.abc import Callable

import httpx
import msgspec
import pytest

from hubwise import APIConnectionError, AsyncClient, BadRequestError, Client, Contact, ObjectRef

from .conftest import FakeHubSpot, record, reply

type Handler = Callable[[httpx.Request], httpx.Response]


def rejecting(*bad_ids: str) -> Handler:
    """Reject the whole request if it holds one of these IDs, as HubSpot does for invalid values."""

    def handle(request: httpx.Request) -> httpx.Response:
        inputs = msgspec.json.decode(request.content)["inputs"]
        if any(item["id"] in bad_ids for item in inputs):
            return reply(400, {"message": "invalid value", "category": "VALIDATION_ERROR"})
        return reply(json={"results": [record(item["id"], **item.get("properties", {})) for item in inputs]})

    return handle


def contacts(count: int) -> list[Contact]:
    return [Contact(id=str(i), firstname="Jane") for i in range(count)]


def test_invalid_inputs_are_isolated(client: Client, hubspot: FakeHubSpot) -> None:
    objects = contacts(100)
    hubspot.script(*[rejecting("42")] * 15)
    result = client.objects(Contact).update_many(objects)
    assert len(result.succeeded) == 99
    [failure] = result.failed
    assert failure.inputs == (objects[42],)
    assert isinstance(failure.exception, BadRequestError)
    assert [contact.id for contact in objects if contact.changes] == ["42"]


async def test_async_isolation(aclient: AsyncClient, hubspot: FakeHubSpot) -> None:
    objects = contacts(200)
    hubspot.script(*[rejecting("3", "150")] * 26)
    result = await aclient.objects(Contact).update_many(objects)
    assert len(result.succeeded) == 198
    assert {failure.inputs for failure in result.failed} == {(objects[3],), (objects[150],)}


def test_stops_when_nothing_passes(client: Client, hubspot: FakeHubSpot) -> None:
    objects = contacts(100)
    hubspot.script(*[rejecting(*map(str, range(100)))] * 15)
    result = client.objects(Contact).update_many(objects)
    assert result.succeeded == []
    assert len(result.failed) == 8
    assert [contact for failure in result.failed for contact in failure.inputs] == objects


def test_small_batches_are_always_fully_sorted(client: Client, hubspot: FakeHubSpot) -> None:
    objects = contacts(3)
    hubspot.script(*[rejecting("0", "1", "2")] * 5)
    result = client.objects(Contact).update_many(objects)
    assert sorted(len(failure.inputs) for failure in result.failed) == [1, 1, 1]


def test_creations_are_never_sent_again(client: Client, hubspot: FakeHubSpot) -> None:
    objects = [Contact(email=f"{i}@b.c") for i in range(4)]
    hubspot.script(reply(400, {"message": "invalid"}))
    result = client.objects(Contact).create_many(objects)
    assert result.failed[0].inputs == tuple(objects)


def test_other_errors_are_not_split(client: Client, hubspot: FakeHubSpot, sleeps: list[float]) -> None:
    objects = contacts(4)
    hubspot.script(rejecting("0"), reply(403, {"message": "missing scope"}), *[httpx.ReadTimeout("slow")] * 5)
    result = client.objects(Contact).update_many(objects)
    assert [failure.inputs for failure in result.failed] == [tuple(objects[:2]), tuple(objects[2:])]
    assert isinstance(result.failed[1].exception, APIConnectionError)


@pytest.mark.parametrize("method", ["get_many", "archive_many"])
def test_reads_and_deletions_are_isolated_too(client: Client, hubspot: FakeHubSpot, method: str) -> None:
    hubspot.script(*[rejecting("x")] * 3)
    result = getattr(client.objects(Contact), method)(["1", "x"])
    assert len(result.succeeded) == 1
    assert result.failed[0].inputs == ("x",)


def test_associations_are_isolated(client: Client, hubspot: FakeHubSpot) -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        inputs = msgspec.json.decode(request.content)["inputs"]
        if any(item["to"]["id"] == "1" for item in inputs):
            return reply(400, {"message": "One or more associations are invalid"})
        return reply(json={"results": inputs})

    pairs = [(ObjectRef("contacts", "7"), ObjectRef("companies", str(i))) for i in range(4)]
    hubspot.script(*[handle] * 5)
    result = client.associations.create_many(pairs)
    assert result.failed[0].inputs == (pairs[1],)
    assert {target.id for _, target in result.succeeded} == {"0", "2", "3"}
