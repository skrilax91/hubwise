"""Past values of properties."""

from datetime import UTC, datetime
from enum import StrEnum

import pytest

from hubwise import AsyncClient, Client, Contact, Prop, PropertyDecodeError

from .conftest import FakeHubSpot, record, reply


class Color(StrEnum):
    RED = "red"


class Person(Contact):
    age: Prop[int]
    color: Prop[Color]


def version(value: str, day: int, **details: object) -> dict[str, object]:
    return {"value": value, "timestamp": f"2026-01-0{day}T00:00:00Z", **details}


FOUND = {
    **record("1", age="", color="red"),
    "propertiesWithHistory": {
        "age": [
            version("", 3, sourceType="CRM_UI", sourceId="userId:7", sourceLabel="Jane", updatedByUserId=7),
            version("42", 2, sourceType="INTEGRATION", updatedByUserId="8"),
        ],
        "color": [version("red", 2), version("blue", 1)],
        "unknown": [],
    },
}


def test_history(client: Client, hubspot: FakeHubSpot) -> None:
    people = client.objects(Person, history=[Person.age, Person.color, "unknown"])
    hubspot.script(reply(json=FOUND))
    person = people.get("1")
    assert hubspot.requests[0].url.params["propertiesWithHistory"] == "age,color,unknown"

    latest, first = person.history(Person.age)
    assert (latest.value, first.value) == (None, 42)
    assert first.user_id == 8
    assert first.changed_at == datetime(2026, 1, 2, tzinfo=UTC)
    assert (latest.source, latest.source_id, latest.source_label, latest.user_id) == ("CRM_UI", "userId:7", "Jane", 7)
    assert [item.value for item in person.history("age")] == [None, "42"]
    assert person.history("unknown") == ()


def test_a_value_that_does_not_fit_any_more_hides_nothing(client: Client, hubspot: FakeHubSpot) -> None:
    hubspot.script(reply(json=FOUND))
    current, old = client.objects(Person, history=[Person.color]).get("1").history(Person.color)
    assert current.value is Color.RED
    assert old.raw == "blue"
    with pytest.raises(PropertyDecodeError, match="Person: cannot read property 'color'"):
        _ = old.value


def test_history_must_be_requested_and_is_dropped_by_an_update(client: Client, hubspot: FakeHubSpot) -> None:
    people = client.objects(Person, history=[Person.age])
    hubspot.script(reply(json=FOUND), reply(json=record("1", age="43")))
    person = people.get("1")
    with pytest.raises(ValueError, match="history of 'firstname' was not read"):
        person.history(Person.firstname)
    person.age = 43
    people.update(person)
    with pytest.raises(ValueError, match="history of 'age' was not read"):
        person.history(Person.age)


def test_reads_are_smaller_with_history(client: Client, hubspot: FakeHubSpot) -> None:
    people = client.objects(Person, history=[Person.age])
    hubspot.script(*[reply(json={"results": []}) for _ in range(3)])
    people.get_many(str(i) for i in range(1, 61))
    assert [len(hubspot.body(index)["inputs"]) for index in (0, 1)] == [50, 10]
    assert hubspot.body()["propertiesWithHistory"] == ["age"]
    list(people.list())
    assert hubspot.requests[2].url.params["limit"] == "50"


async def test_async(aclient: AsyncClient, hubspot: FakeHubSpot) -> None:
    hubspot.script(reply(json={"results": [FOUND]}))
    [person] = [person async for person in aclient.objects(Person, history=[Person.age]).list()]
    assert [item.value for item in person.history(Person.age)] == [None, 42]
    assert hubspot.requests[0].url.params["limit"] == "50"
