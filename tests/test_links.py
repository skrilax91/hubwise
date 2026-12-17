"""Records created with their links."""

import pytest

from hubwise import (
    Association,
    AssociationType,
    AsyncClient,
    Client,
    Company,
    Contact,
    ObjectRef,
    PermissionDeniedError,
)

from .conftest import FakeHubSpot, record, reply

ACME = Company(id="9")
DEFAULT = {"typeId": 279, "category": "HUBSPOT_DEFINED", "label": None}
PRIMARY = {"typeId": 1, "category": "HUBSPOT_DEFINED", "label": "Primary"}
TYPES = {"results": [PRIMARY, DEFAULT]}
MANAGER = AssociationType(36, "USER_DEFINED", "Manager")
TO_ACME = {"to": {"id": "9"}, "types": [{"associationCategory": "HUBSPOT_DEFINED", "associationTypeId": 279}]}


def test_default_type_is_looked_up_once(client: Client, hubspot: FakeHubSpot) -> None:
    hubspot.script(reply(json=TYPES), reply(201, record("1")), reply(201, record("2")))
    client.objects(Contact).create(Contact(email="a@b.c"), links=[ACME])
    assert hubspot.path(0) == "/crm/associations/2026-09/contacts/companies/labels"
    assert hubspot.body() == {"properties": {"email": "a@b.c"}, "associations": [TO_ACME]}

    client.objects(Contact).create(Contact(email="d@e.f"), links=[ObjectRef("companies", "9")])
    assert hubspot.body()["associations"] == [TO_ACME]


def test_chosen_types_need_no_lookup(client: Client, hubspot: FakeHubSpot) -> None:
    hubspot.script(reply(201, record("1")))
    client.objects(Contact).create(Contact(), links=[Association(ACME.ref, (MANAGER,))])
    [link] = hubspot.body()["associations"]
    assert link["types"] == [{"associationCategory": "USER_DEFINED", "associationTypeId": 36}]


def test_nothing_is_created_without_a_default_type(client: Client, hubspot: FakeHubSpot) -> None:
    hubspot.script(reply(json={"results": [PRIMARY]}))
    with pytest.raises(ValueError, match="no default link from contacts to companies"):
        client.objects(Contact).create(Contact(), links=[ACME])


def test_create_many(client: Client, hubspot: FakeHubSpot) -> None:
    jane, joe = Contact(email="jane@b.c"), Contact(email="joe@b.c")
    hubspot.script(reply(json=TYPES), reply(201, {"results": []}))
    client.objects(Contact).create_many([jane, joe], links={jane: [ACME]})
    assert [item["associations"] for item in hubspot.body()["inputs"]] == [[TO_ACME], []]


def test_links_of_an_object_left_out_are_refused(client: Client) -> None:
    with pytest.raises(ValueError, match="not to be created"):
        client.objects(Contact).create_many([Contact()], links={Contact(): [ACME]})


def test_create_many_reports_a_failed_lookup(client: Client, hubspot: FakeHubSpot) -> None:
    jane, joe = Contact(email="jane@b.c"), Contact(email="joe@b.c")
    hubspot.script(reply(403, {"message": "missing scope"}))
    result = client.objects(Contact).create_many([jane, joe], links={jane: [ACME]})
    assert not result.succeeded
    [failure] = result.failed
    assert failure.inputs == (jane, joe)
    assert isinstance(failure.exception, PermissionDeniedError)


async def test_async(aclient: AsyncClient, hubspot: FakeHubSpot) -> None:
    contacts, jane = aclient.objects(Contact), Contact(email="jane@b.c")
    hubspot.script(reply(403, {"message": "missing scope"}), reply(json=TYPES), reply(201, {"results": []}))
    assert (await contacts.create_many([jane], links={jane: [ACME]})).failed[0].inputs == (jane,)
    await contacts.create_many([jane], links={jane: [ACME]})
    assert hubspot.body()["inputs"][0]["associations"] == [TO_ACME]

    hubspot.script(reply(201, record("1")))
    await contacts.create(jane, links=[ACME])
    assert hubspot.body()["associations"] == [TO_ACME]
