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
    },
}


def test_history(client: Client, hubspot: FakeHubSpot) -> None:
    people = client.objects(Person)
    hubspot.script(*[reply(json=FOUND) for _ in range(3)])
    latest, first = people.history("1", Person.age)
    assert hubspot.path() == "/crm/objects/2026-09/contacts/1"
    assert hubspot.requests[0].url.params["propertiesWithHistory"] == "age"
    assert (latest.value, first.value) == (None, 42)
    assert first.user_id == 8
    assert first.changed_at == datetime(2026, 1, 2, tzinfo=UTC)
    assert (latest.source, latest.source_id, latest.source_label, latest.user_id) == ("CRM_UI", "userId:7", "Jane", 7)

    assert [version.value for version in people.history(Person(id="1"), "age")] == [None, "42"]
    assert people.history("1", "unknown") == ()


def test_a_value_that_does_not_fit_any_more_hides_nothing(client: Client, hubspot: FakeHubSpot) -> None:
    hubspot.script(reply(json=FOUND))
    current, old = client.objects(Person).history("1", Person.color)
    assert current.value is Color.RED
    assert old.raw == "blue"
    with pytest.raises(PropertyDecodeError, match="Person: cannot read property 'color'"):
        _ = old.value


def test_history_many(client: Client, hubspot: FakeHubSpot) -> None:
    missing = {"message": "not found", "context": {"ids": ["2"]}}
    hubspot.script(reply(207, {"results": [FOUND], "errors": [missing]}), reply(json={"results": []}))
    result = client.objects(Person).history_many([Person(id="1"), *map(str, range(2, 61))], Person.age)
    [(id, versions)] = result.succeeded
    assert (id, [version.value for version in versions]) == ("1", [None, 42])
    assert result.failed[0].inputs == ("2",)
    assert [len(hubspot.body(index)["inputs"]) for index in (0, 1)] == [50, 10]
    assert hubspot.body()["propertiesWithHistory"] == ["age"]


async def test_async(aclient: AsyncClient, hubspot: FakeHubSpot) -> None:
    people = aclient.objects(Person)
    hubspot.script(reply(json=FOUND), reply(json={"results": [FOUND]}))
    assert [version.value for version in await people.history("1", Person.age)] == [None, 42]
    [(_, versions)] = (await people.history_many(["1"], Person.age)).succeeded
    assert [version.value for version in versions] == [None, 42]
