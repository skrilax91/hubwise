from hubwise import AssociationType, AsyncClient, Client, Company, Contact, ObjectRef

from .conftest import FakeHubSpot, reply

JANE, ACME = Contact(id="1"), Company(id="9")
MANAGER = AssociationType(36, "USER_DEFINED", "Manager")
LINKED = {"toObjectId": 9, "associationTypes": [{"typeId": 36, "category": "USER_DEFINED", "label": "Manager"}]}


def test_create_and_delete(client: Client, hubspot: FakeHubSpot) -> None:
    hubspot.script(reply(), reply(), reply(204))
    client.associations.create(JANE, ACME)
    assert hubspot.path() == "/crm/objects/2026-09/contacts/1/associations/default/companies/9"
    client.associations.create(JANE, ACME, types=[MANAGER])
    assert hubspot.path() == "/crm/objects/2026-09/contacts/1/associations/companies/9"
    assert hubspot.body() == [{"associationCategory": "USER_DEFINED", "associationTypeId": 36}]
    client.associations.delete(JANE, ObjectRef("companies", "9"))
    assert hubspot.requests[-1].method == "DELETE"


def test_list(client: Client, hubspot: FakeHubSpot) -> None:
    hubspot.script(
        reply(json={"results": [LINKED], "paging": {"next": {"after": "a"}}}), reply(json={"results": [LINKED]})
    )
    links = list(client.associations.list(JANE, Company))
    assert len(links) == 2
    assert links[0].to == ObjectRef("companies", "9")
    assert links[0].types == (MANAGER,)
    assert hubspot.requests[1].url.params["after"] == "a"


def test_types(client: Client, hubspot: FakeHubSpot) -> None:
    hubspot.script(reply(json={"results": LINKED["associationTypes"]}))
    assert client.associations.types(Contact, "companies") == [MANAGER]


def test_create_many_groups_by_object_types(client: Client, hubspot: FakeHubSpot) -> None:
    deal = ObjectRef("deals", "5")
    hubspot.script(
        reply(json={"results": [{"from": {"id": "1"}, "to": {"id": "9"}}, {"from": {"id": "9"}, "to": {"id": "1"}}]}),
        reply(207, {
            "results": [],
            "errors": [{"message": "gone", "context": {"fromObjectId": ["1"], "toObjectId": ["5"]}}],
        }),
    )  # fmt: skip
    result = client.associations.create_many([(JANE, ACME), (JANE, deal)])
    assert result.succeeded == [(JANE, ACME)]
    assert result.failed[0].inputs == ((JANE, deal),)
    assert hubspot.path(0) == "/crm/associations/2026-09/contacts/companies/batch/associate/default"
    assert hubspot.path(1) == "/crm/associations/2026-09/contacts/deals/batch/associate/default"


def test_lone_error_without_ids_is_about_the_missing_pairs(client: Client, hubspot: FakeHubSpot) -> None:
    unknown = ObjectRef("companies", "1")
    linked = {"fromObjectId": 1, "toObjectId": 9, "labels": []}
    error = {"message": "COMPANY=1 is not valid"}
    hubspot.script(reply(207, {"results": [linked], "errors": [error]}), reply(207, {"errors": [error, error]}))
    result = client.associations.create_many([(JANE, ACME), (JANE, unknown)], types=[MANAGER])
    assert result.succeeded == [(JANE, ACME)]
    assert result.failed[0].inputs == ((JANE, unknown),)
    ambiguous = client.associations.create_many([(JANE, ACME), (JANE, unknown)], types=[MANAGER])
    assert [failure.inputs for failure in ambiguous.failed] == [(), (), ((JANE, ACME), (JANE, unknown))]
    assert ambiguous.unanswered == [(JANE, ACME), (JANE, unknown)]


def test_link_confirmed_under_another_id_is_reported(client: Client, hubspot: FakeHubSpot) -> None:
    merged = ObjectRef("contacts", "2")
    results: list[dict[str, object]] = [{"fromObjectId": id, "toObjectId": 9, "labels": []} for id in (1, 3)]
    hubspot.script(reply(201, {"results": results}))
    result = client.associations.create_many([(JANE, ACME), (JANE, ACME), (merged, ACME)], types=[MANAGER])
    assert result.succeeded == [(JANE, ACME)]
    assert result.unanswered == [(merged, ACME)]


async def test_async(aclient: AsyncClient, hubspot: FakeHubSpot) -> None:
    hubspot.script(
        reply(), reply(204),
        reply(json={"results": [LINKED], "paging": {"next": {"after": "a"}}}), reply(json={"results": []}),
        reply(json={"results": []}),
        reply(201, {"results": [{"fromObjectId": 1, "toObjectId": 9, "labels": ["Manager"]}]}),
    )  # fmt: skip
    links = aclient.associations
    await links.create(JANE, ACME)
    await links.delete(JANE, ACME)
    assert len([link async for link in links.list(JANE, Company)]) == 1
    assert await links.types(Contact, Company) == []
    result = await links.create_many([(JANE, ACME)], types=[MANAGER])
    assert result.ok
    assert result.succeeded == [(JANE, ACME)]
    assert hubspot.body()["inputs"][0]["types"] == [{"associationCategory": "USER_DEFINED", "associationTypeId": 36}]
