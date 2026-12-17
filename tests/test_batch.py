"""Isolation of the inputs that make HubSpot reject a whole request."""

from collections.abc import Callable
from random import Random

import httpx
import msgspec
import pytest

from hubwise import APIConnectionError, AsyncClient, BadRequestError, BatchError, Client, Contact, ObjectRef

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


def sizes(hubspot: FakeHubSpot) -> list[int]:
    return [len(hubspot.body(index)["inputs"]) for index in range(len(hubspot.requests))]


def test_invalid_inputs_are_isolated(client: Client, hubspot: FakeHubSpot) -> None:
    objects = contacts(100)
    hubspot.script(*[rejecting("42")] * 10)
    result = client.objects(Contact).update_many(objects)
    assert len(result.succeeded) == 99
    [failure] = result.failed
    assert failure.inputs == (objects[42],)
    assert isinstance(failure.exception, BadRequestError)
    assert [contact.id for contact in objects if contact.changes] == ["42"]


def test_inputs_cleared_by_a_search_fill_the_next_requests(client: Client, hubspot: FakeHubSpot) -> None:
    hubspot.script(*[rejecting("0")] * 11)
    result = client.objects(Contact).update_many(contacts(150))
    assert len(result.succeeded) == 149
    # The culprit is always in the first half. One other input is tried alone, then the 98 others go with the last 50.
    assert sizes(hubspot) == [100, 50, 25, 13, 7, 4, 2, 1, 1, 100, 48]


async def test_async_isolation(aclient: AsyncClient, hubspot: FakeHubSpot) -> None:
    objects = contacts(200)
    hubspot.replies = [rejecting("3", "150")] * 100
    result = await aclient.objects(Contact).update_many(objects)
    hubspot.replies.clear()
    assert len(result.succeeded) == 198
    assert {failure.inputs for failure in result.failed} == {(objects[3],), (objects[150],)}
    assert len(hubspot.requests) <= 20


@pytest.mark.parametrize("seed", range(20))
def test_every_input_is_accounted_for_once(
    client: Client, hubspot: FakeHubSpot, sleeps: list[float], seed: int
) -> None:
    random = Random(seed)
    objects = contacts(random.randint(1, 350))
    bad = {contact.id for contact in objects if random.random() < seed / 100}
    hubspot.replies = [rejecting(*map(str, bad))] * 1000
    result = client.objects(Contact).update_many(objects)
    hubspot.replies.clear()
    assert {failure.inputs[0].id for failure in result.failed if len(failure.inputs) == 1} == bad
    assert len(result.failed) == len(bad)
    assert sorted(contact.id or "" for contact in result.succeeded) == sorted(
        contact.id or "" for contact in objects if contact.id not in bad
    )


def test_stops_when_nothing_passes(client: Client, hubspot: FakeHubSpot) -> None:
    objects = contacts(100)
    hubspot.script(*[rejecting(*map(str, range(100)))] * 11)
    result = client.objects(Contact).update_many(objects)
    assert result.succeeded == []
    assert [len(failure.inputs) for failure in result.failed] == [1, 1, 1, 1, 96]
    assert {contact.id for failure in result.failed for contact in failure.inputs} == {c.id for c in objects}


def test_small_batches_are_always_fully_sorted(client: Client, hubspot: FakeHubSpot) -> None:
    objects = contacts(4)
    hubspot.script(*[rejecting("0", "1", "2", "3")] * 6)
    result = client.objects(Contact).update_many(objects)
    assert [len(failure.inputs) for failure in result.failed] == [1, 1, 1, 1]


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


def test_inputs_without_an_answer_are_failures(client: Client, hubspot: FakeHubSpot) -> None:
    silent, saved, missing = objects = contacts(3)
    error = {"message": "not found", "category": "OBJECT_NOT_FOUND", "context": {"ids": ["2"]}}
    hubspot.script(reply(207, {"results": [record("1", firstname="Jane")], "errors": [error]}))
    result = client.objects(Contact).update_many(objects)
    assert result.succeeded == [saved]
    assert [(failure.inputs, failure.unanswered) for failure in result.failed] == [
        ((missing,), False),
        ((silent,), True),
    ]
    assert result.unanswered == [silent]
    assert silent.changes == {"firstname": "Jane"}
    with pytest.raises(BatchError):
        result.raise_for_failures()


async def test_async_empty_answer_is_a_failure(aclient: AsyncClient, hubspot: FakeHubSpot) -> None:
    objects = contacts(2)
    hubspot.script(reply(json={"status": "COMPLETE", "results": []}))
    result = await aclient.objects(Contact).update_many(objects)
    assert not result.ok
    assert result.unanswered == objects


def test_merged_record_takes_its_new_id(client: Client, hubspot: FakeHubSpot) -> None:
    def follow_merge(request: httpx.Request) -> httpx.Response:
        [item] = msgspec.json.decode(request.content)["inputs"]
        return reply(json={"results": [{**record("9"), "objectWriteTraceId": item["objectWriteTraceId"]}]})

    hubspot.script(follow_merge)
    [contact] = contacts(1)
    result = client.objects(Contact).update_many([contact])
    assert result.ok
    assert contact.id == "9"


def test_reading_a_merged_record_is_not_a_failure(client: Client, hubspot: FakeHubSpot) -> None:
    hubspot.script(reply(json={"results": [record("9")]}))
    result = client.objects(Contact).get_many(["1"])
    assert result.ok
    assert [contact.id for contact in result.succeeded] == ["9"]
