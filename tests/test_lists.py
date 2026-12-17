"""Lists and their members."""

import pytest

from hubwise import AsyncClient, Client, Contact, NotFoundError

from .conftest import FakeHubSpot, record, reply

VIP = {
    "listId": "12",
    "name": "VIP",
    "objectTypeId": "0-1",
    "processingType": "MANUAL",
    "processingStatus": "COMPLETE",
    "createdAt": "2026-01-01T00:00:00Z",
}


def member(id: str) -> dict[str, str]:
    return {"recordId": id, "membershipTimestamp": "2026-01-01T00:00:00Z"}


def update(*missing: str) -> dict[str, list[str]]:
    """HubSpot leaves out what is empty, and does not mention the records that were already there."""
    return {"recordIdsMissing": list(missing)} if missing else {}


def test_list(client: Client, hubspot: FakeHubSpot) -> None:
    hubspot.script(
        reply(json={"lists": [VIP], "hasMore": True, "offset": 1, "total": 2}),
        reply(json={"lists": [{**VIP, "listId": "13"}], "hasMore": False, "offset": 2, "total": 2}),
    )
    vip, other = client.lists.list(object_type=Contact)
    assert (vip.id, vip.name, vip.object_type_id, vip.processing_type) == ("12", "VIP", "0-1", "MANUAL")
    assert other.id == "13"
    assert hubspot.path() == "/crm/lists/2026-09/search"
    assert hubspot.body(0) == {"count": 500, "offset": 0, "objectTypeId": "contacts"}
    assert hubspot.body(1)["offset"] == 1


def test_get(client: Client, hubspot: FakeHubSpot) -> None:
    hubspot.script(reply(json={"list": VIP}), reply(json={"list": VIP}), reply(404, {"message": "no list"}))
    assert client.lists.get("12").name == "VIP"
    assert hubspot.path() == "/crm/lists/2026-09/12"
    assert client.lists.get_by_name(Contact, "VIP / gold").id == "12"
    assert hubspot.path() == "/crm/lists/2026-09/object-type-id/contacts/name/VIP%20%2F%20gold"
    with pytest.raises(NotFoundError):
        client.lists.get("13")


def test_members(client: Client, hubspot: FakeHubSpot) -> None:
    hubspot.script(
        reply(json={"results": [member("1"), member("2")], "paging": {"next": {"after": "Mg"}}}),
        reply(json={"results": [member("3")]}),
    )
    assert list(client.lists.members("12")) == ["1", "2", "3"]
    assert hubspot.path() == "/crm/lists/2026-09/12/memberships"
    assert hubspot.requests[1].url.params["after"] == "Mg"


def test_add_members(client: Client, hubspot: FakeHubSpot) -> None:
    hubspot.script(reply(json=record("1")), reply(json=update("3")))
    contact = client.objects(Contact).get("1")
    result = client.lists.add_members("12", [contact, "2", "3", "2"])
    assert (hubspot.requests[-1].method, hubspot.path()) == ("PUT", "/crm/lists/2026-09/12/memberships/add")
    assert hubspot.body() == ["1", "2", "3"]
    assert result.succeeded == ["1", "2"]
    [failure] = result.failed
    assert failure.inputs == ("3",)


def test_remove_members_in_batches(client: Client, hubspot: FakeHubSpot) -> None:
    hubspot.script(reply(json=update()), reply(json=update()))
    ids = [str(i) for i in range(1_001)]
    assert client.lists.remove_members("12", ids).succeeded == ids
    assert hubspot.path() == "/crm/lists/2026-09/12/memberships/remove"
    assert hubspot.body() == ["1000"]


def test_members_need_an_id(client: Client) -> None:
    with pytest.raises(ValueError, match="id"):
        client.lists.add_members("12", [Contact(email="a@b.c")])


async def test_async(aclient: AsyncClient, hubspot: FakeHubSpot) -> None:
    hubspot.script(
        reply(json={"lists": [VIP], "hasMore": True, "offset": 1}), reply(json={"lists": []}),
        reply(json={"list": VIP}), reply(json={"list": VIP}),
        reply(json={"results": [member("1")], "paging": {"next": {"after": "MQ"}}}),
        reply(json={"results": [member("2")]}),
        reply(json=update()), reply(json=update("1")),
    )  # fmt: skip
    lists = aclient.lists
    assert [item.id async for item in lists.list()] == ["12"]
    assert (await lists.get("12")).name == "VIP"
    assert (await lists.get_by_name("0-1", "VIP")).id == "12"
    assert [id async for id in lists.members("12")] == ["1", "2"]
    assert (await lists.add_members("12", ["1"])).ok
    assert not (await lists.remove_members("12", ["1"])).ok
