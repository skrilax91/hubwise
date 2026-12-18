import inspect
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest

from hubwise import (
    APIConnectionError,
    AsyncClient,
    AsyncOAuthApp,
    BadRequestError,
    BatchError,
    Client,
    Contact,
    CrmObject,
    OAuthApp,
    ObjectRef,
    ServerError,
)
from hubwise.crm import (
    Associations,
    AsyncAssociations,
    AsyncExports,
    AsyncImports,
    AsyncLists,
    AsyncObjects,
    AsyncOwners,
    AsyncPipelines,
    AsyncProperties,
    AsyncSchemas,
    Exports,
    Imports,
    Lists,
    Objects,
    Owners,
    Pipelines,
    Properties,
    Schemas,
)
from hubwise.email import AsyncEmailSubscriptions, EmailSubscriptions
from hubwise.files import AsyncFiles, Files
from hubwise.users import AsyncUsers, Users

from .conftest import FakeHubSpot, record, reply


def echo(request: httpx.Request) -> httpx.Response:
    """Accept every input of a batch write, the way HubSpot does."""
    import msgspec

    inputs = msgspec.json.decode(request.content)["inputs"]
    results = [
        {**record(str(i), **item["properties"]), "objectWriteTraceId": item["objectWriteTraceId"]}
        for i, item in enumerate(inputs)
    ]
    return reply(json={"status": "COMPLETE", "results": results[::-1]})


@pytest.mark.parametrize(
    ("sync", "async_"),
    [
        (Objects, AsyncObjects),
        (Associations, AsyncAssociations),
        (Client, AsyncClient),
        (Lists, AsyncLists),
        (Files, AsyncFiles),
        (Imports, AsyncImports),
        (Exports, AsyncExports),
        (EmailSubscriptions, AsyncEmailSubscriptions),
        (Owners, AsyncOwners),
        (Users, AsyncUsers),
        (Pipelines, AsyncPipelines),
        (Properties, AsyncProperties),
        (Schemas, AsyncSchemas),
        (OAuthApp, AsyncOAuthApp),
    ],
)
def test_both_clients_expose_the_same_api(sync: type, async_: type) -> None:
    def api(cls: type) -> dict[str, list[str]]:
        return {
            name: list(inspect.signature(member).parameters)
            for name, member in vars(cls).items()
            if callable(member) and not name.startswith("_")
        }

    assert api(sync) == api(async_)


def test_get(client: Client, hubspot: FakeHubSpot) -> None:
    hubspot.script(reply(json=record("1", email="a@b.c")))
    contact = client.objects(Contact).get("a/b@c", key=Contact.email)
    assert (contact.id, contact.email) == ("1", "a@b.c")
    assert contact.created_at is not None
    assert not contact.changes
    assert hubspot.path() == "/crm/objects/2026-09/contacts/a%2Fb%40c"
    assert hubspot.requests[0].url.params["idProperty"] == "email"
    assert "hubspot_owner_id" in hubspot.requests[0].url.params["properties"].split(",")
    assert hubspot.requests[0].headers["Authorization"] == "Bearer token"


def test_list(client: Client, hubspot: FakeHubSpot) -> None:
    hubspot.script(
        reply(json={"results": [record("1")], "paging": {"next": {"after": "x"}}}),
        reply(json={"results": [record("2")]}),
    )
    assert [c.id for c in client.objects(Contact).list()] == ["1", "2"]
    assert hubspot.requests[1].url.params["after"] == "x"


def test_create_then_update_sends_only_changes(client: Client, hubspot: FakeHubSpot) -> None:
    contacts = client.objects(Contact)
    hubspot.script(reply(201, record("1", email="a@b.c")), reply(json=record("1", firstname="Jane")))
    contact = Contact(email="a@b.c")
    assert contacts.create(contact) is contact
    assert contact.id == "1"
    contact.firstname = "Jane"
    contact.phone = None
    contacts.update(contact)
    assert hubspot.body() == {"properties": {"firstname": "Jane", "phone": ""}}
    assert not contact.changes
    contacts.update(contact)  # nothing left to send
    with pytest.raises(ValueError, match="already has an id"):
        contacts.create(contact)


def test_failed_update_keeps_changes(client: Client, hubspot: FakeHubSpot) -> None:
    hubspot.script(reply(400, {"message": "bad email", "category": "VALIDATION_ERROR", "correlationId": "c-1"}))
    contact = Contact(id="1", email="nope")
    with pytest.raises(BadRequestError, match=r"bad email \(HTTP 400, VALIDATION_ERROR, correlation id c-1\)"):
        client.objects(Contact).update(contact)
    assert contact.changes == {"email": "nope"}


async def test_changes_made_during_an_update_are_kept(aclient: AsyncClient, hubspot: FakeHubSpot) -> None:
    contact = Contact(id="1", firstname="Jane")

    def change_meanwhile(request: httpx.Request) -> httpx.Response:
        contact.firstname = "Joan"
        return reply(json=record("1", firstname="Jane"))

    hubspot.script(change_meanwhile)
    await aclient.objects(Contact).update(contact)
    assert contact.firstname == "Joan"
    assert contact.changes == {"firstname": "Joan"}


def test_archive(client: Client, hubspot: FakeHubSpot) -> None:
    hubspot.script(reply(204), reply(204))
    client.objects(Contact).archive("1")
    client.objects(Contact).archive(Contact(id="2"))
    assert [r.method for r in hubspot.requests] == ["DELETE", "DELETE"]


def test_merge(client: Client, hubspot: FakeHubSpot) -> None:
    jane = Contact(id="1")
    hubspot.script(reply(json=record("3", email="a@b.c")))
    merged = client.objects(Contact).merge("2", into=jane)
    assert hubspot.path() == "/crm/objects/2026-09/contacts/merge"
    assert hubspot.body() == {"primaryObjectId": "1", "objectIdToMerge": "2"}
    assert merged == ObjectRef("contacts", "3")
    assert jane.id == "1"


async def test_async_merge(aclient: AsyncClient, hubspot: FakeHubSpot) -> None:
    hubspot.script(reply(500), reply(json=record("3")))
    contacts = aclient.objects(Contact)
    with pytest.raises(ServerError):  # never sent twice
        await contacts.merge(Contact(id="2"), into="1")
    assert (await contacts.merge(Contact(id="2"), into="1")).id == "3"


def test_create_many_matches_results_and_errors_to_inputs(client: Client, hubspot: FakeHubSpot) -> None:
    good, bad = Contact(email="good@b.c"), Contact(email="bad")

    def partial(request: httpx.Request) -> httpx.Response:
        first, second = hubspot.body()["inputs"]
        error = {
            "message": "bad email",
            "category": "VALIDATION_ERROR",
            "context": {"objectWriteTraceId": [second["objectWriteTraceId"]]},
        }
        result = {**record("1", email="good@b.c"), "objectWriteTraceId": first["objectWriteTraceId"]}
        return reply(207, {"results": [result], "numErrors": 1, "errors": [error]})

    hubspot.script(partial)
    result = client.objects(Contact).create_many([good, bad])
    assert result.succeeded == [good]
    assert good.id == "1"
    assert not result.ok
    assert result.failed[0].inputs == (bad,)
    assert result.failed[0].category == "VALIDATION_ERROR"
    with pytest.raises(BatchError, match="bad email"):
        result.raise_for_failures()


def test_rejected_chunk_does_not_hide_the_others(client: Client, hubspot: FakeHubSpot) -> None:
    contacts = [Contact(email=f"{i}@b.c") for i in range(250)]
    hubspot.script(echo, reply(400, {"message": "invalid"}), echo)
    result = client.objects(Contact).create_many(contacts)
    assert len(result.succeeded) == 150
    assert result.failed[0].inputs == tuple(contacts[100:200])
    assert isinstance(result.failed[0].exception, BadRequestError)
    assert all(obj.id is not None for obj in result.succeeded)


def test_update_many_skips_unchanged(client: Client, hubspot: FakeHubSpot) -> None:
    changed, unchanged = Contact(id="1", firstname="Jane"), Contact(id="2")
    hubspot.script(reply(json={"results": [record("1", firstname="Jane")]}))
    result = client.objects(Contact).update_many([changed, unchanged])
    assert result.succeeded == [changed, unchanged]
    assert [item["id"] for item in hubspot.body()["inputs"]] == ["1"]
    assert not changed.changes


async def test_upsert_many(aclient: AsyncClient, hubspot: FakeHubSpot) -> None:
    contacts = [Contact(email=f"{i}@b.c") for i in range(101)]
    hubspot.script(echo, echo)
    result = await aclient.objects(Contact).upsert_many(contacts, key=Contact.email)
    result.raise_for_failures()
    assert len(result.succeeded) == 101
    assert hubspot.body(0)["inputs"][0]["idProperty"] == "email"
    with pytest.raises(ValueError, match="no value for the key"):
        await aclient.objects(Contact).upsert_many([Contact(firstname="x")], key="email")


def test_get_many_reports_missing_records(client: Client, hubspot: FakeHubSpot) -> None:
    error = {"message": "not found", "category": "OBJECT_NOT_FOUND", "context": {"ids": ["2"]}}
    hubspot.script(reply(207, {"results": [record("1")], "errors": [error]}))
    result = client.objects(Contact).get_many(["1", "2", "1"], key=Contact.email)
    assert [c.id for c in result.succeeded] == ["1"]
    assert result.failed[0].inputs == ("2",)
    assert len(hubspot.body()["inputs"]) == 2


async def test_async_single_calls(aclient: AsyncClient, hubspot: FakeHubSpot) -> None:
    contacts = aclient.objects(Contact)
    hubspot.script(
        reply(201, record("1")), reply(json=record("1")), reply(json={"results": [record("1")]}), reply(204),
        reply(json={"results": [record("1")]}), echo, reply(204), reply(json={"results": [record("1")]}),
    )  # fmt: skip
    contact = await contacts.create(Contact(email="a@b.c"))
    assert (await contacts.get("1")).id == "1"
    assert [c.id async for c in contacts.list()] == ["1"]
    await contacts.archive(contact)
    assert (await contacts.get_many(["1"])).ok
    assert (await contacts.create_many([Contact(email="x@b.c")])).ok
    assert (await contacts.archive_many([contact])).succeeded == ["1"]
    contact.firstname = "Jane"
    assert (await contacts.update_many([contact])).ok


def test_archive_many(client: Client, hubspot: FakeHubSpot) -> None:
    hubspot.script(reply(204), httpx.ConnectError("down"))
    object.__setattr__(client._transport._retry, "max_retries", 0)
    result = client.objects(Contact).archive_many([str(i) for i in range(101)])
    assert len(result.succeeded) == 100
    assert isinstance(result.failed[0].exception, APIConnectionError)


def test_model_without_object_type(client: Client) -> None:
    class Nameless(CrmObject):
        pass

    with pytest.raises(TypeError, match="object_type"):
        client.objects(Nameless)


def test_other_api_version(hubspot: FakeHubSpot) -> None:
    hubspot.script(reply(json=record("1")))
    http: Any = httpx.Client(transport=httpx.MockTransport(hubspot.handle))
    with http, Client("t", api_version="2027-03-beta", http_client=http) as hs:
        hs.objects(Contact).get("1")
    assert hubspot.path() == "/crm/objects/2027-03-beta/contacts/1"
    with pytest.raises(ValueError, match="invalid API version"):
        Client("t", api_version="v3")


def test_properties_chosen_at_runtime(client: Client, hubspot: FakeHubSpot) -> None:
    contacts = client.objects(Contact, properties=[Contact.email, "favorite_color", "email"])
    found = record("1", email="a@b.c", favorite_color="blue")
    page = {"results": [found], "total": 1}
    hubspot.script(reply(json=found), *[reply(json=page)] * 3)
    assert contacts.get("1")["favorite_color"] == "blue"
    list(contacts.list())
    for request in hubspot.requests:
        assert request.url.params["properties"] == "email,favorite_color"
    list(contacts.search())
    assert hubspot.body()["properties"] == ["email", "favorite_color"]
    contacts.get_many(["1"])
    assert hubspot.body()["properties"] == ["email", "favorite_color"]


async def test_async_properties_chosen_at_runtime(aclient: AsyncClient, hubspot: FakeHubSpot) -> None:
    hubspot.script(reply(json=record("1")))
    await aclient.objects(Contact, properties=(name for name in ["favorite_color"])).get("1")
    assert hubspot.requests[0].url.params["properties"] == "favorite_color"


def test_a_single_property_name_is_refused(client: Client) -> None:
    with pytest.raises(TypeError, match="list of names"):
        client.objects(Contact, properties="email")


ARCHIVED = {**record("1", email="a@b.c"), "archived": True, "archivedAt": "2026-01-03T00:00:00Z"}


def test_archived_records(client: Client, hubspot: FakeHubSpot) -> None:
    contacts = client.objects(Contact)
    page = {"results": [ARCHIVED], "paging": {"next": {"after": "x"}}}
    hubspot.script(
        reply(json=ARCHIVED), reply(json=page), reply(json={"results": []}), reply(json={"results": [ARCHIVED]})
    )
    contact = contacts.get("1", archived=True)
    assert contact.archived
    assert contact.archived_at == datetime(2026, 1, 3, tzinfo=UTC)
    assert [c.id for c in contacts.list(archived=True)] == ["1"]
    assert [c.archived for c in contacts.get_many(["1"], archived=True).succeeded] == [True]
    assert [request.url.params["archived"] for request in hubspot.requests] == ["true"] * 4


async def test_async_archived_records(aclient: AsyncClient, hubspot: FakeHubSpot) -> None:
    contacts = aclient.objects(Contact)
    hubspot.script(reply(json=ARCHIVED), *[reply(json={"results": [ARCHIVED]}) for _ in range(2)])
    assert (await contacts.get("1", archived=True)).archived
    assert [c.id async for c in contacts.list(archived=True)] == ["1"]
    assert (await contacts.get_many(["1"], archived=True)).ok
    assert [request.url.params["archived"] for request in hubspot.requests] == ["true"] * 3


def test_archived_records_have_no_key(client: Client) -> None:
    contacts = client.objects(Contact)
    with pytest.raises(ValueError, match="only finds archived records by ID"):
        contacts.get("a@b.c", key=Contact.email, archived=True)
    with pytest.raises(ValueError, match="only finds archived records by ID"):
        contacts.get_many(["a@b.c"], key=Contact.email, archived=True)
