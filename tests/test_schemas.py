from typing import Any

import pytest

from hubwise import AsyncClient, Client, ConflictError, Contact, CrmObject, PropertyDefinition

from .conftest import FakeHubSpot, reply

SCHEMAS = "/crm-object-schemas/2026-09/schemas"
PLATE = {"name": "plate", "label": "Plate", "type": "string", "fieldType": "text"}
CAR: dict[str, Any] = {
    "name": "car",
    "objectTypeId": "2-123",
    "fullyQualifiedName": "p42_car",
    "labels": {"singular": "Car", "plural": "Cars"},
    "description": None,
    "primaryDisplayProperty": "plate",
    "secondaryDisplayProperties": [],
    "requiredProperties": ["plate"],
    "searchableProperties": ["plate"],
    "properties": [{**PLATE, "groupName": "car_information"}],
    "associations": [
        {"id": "7", "fromObjectTypeId": "2-123", "toObjectTypeId": "0-1", "name": "contact_to_car", "createdAt": None}
    ],
    "archived": False,
    "createdAt": "2026-01-01T00:00:00Z",
    "metaType": "PORTAL_SPECIFIC",
}
NO_SCHEMA: dict[str, Any] = {"results": []}


class Car(CrmObject, object_type="2-123"):
    pass


def plate() -> PropertyDefinition:
    return PropertyDefinition(name="plate", label="Plate", type="string", field_type="text")


def test_read(client: Client, hubspot: FakeHubSpot) -> None:
    hubspot.script(reply(json={"results": [CAR]}), reply(json=CAR))
    [car] = client.schemas.list()
    assert (car.name, car.object_type_id, car.labels.plural) == ("car", "2-123", "Cars")
    assert car.properties[0].group_name == "car_information"
    assert (car.associations[0].id, car.associations[0].to_object_type_id) == ("7", "0-1")
    assert client.schemas.get(Car) == car
    assert hubspot.path() == f"{SCHEMAS}/2-123"


def test_archived_schemas_do_not_contain_active_ones(client: Client, hubspot: FakeHubSpot) -> None:
    hubspot.script(reply(json={"results": [CAR, {**CAR, "name": "old", "archived": True}]}))
    assert [schema.name for schema in client.schemas.list(archived=True)] == ["old"]
    assert hubspot.requests[0].url.params["archived"] == "true"


def test_create(client: Client, hubspot: FakeHubSpot) -> None:
    hubspot.script(reply(json=NO_SCHEMA), reply(201, CAR))
    created = client.schemas.create(
        name="car",
        singular="Car",
        plural="Cars",
        properties=[plate()],
        primary_display_property="plate",
        required_properties=["plate"],
        searchable_properties=(),
        associated_objects=[Contact, "2-9"],
        description="Our cars",
    )
    assert created.object_type_id == "2-123"
    assert hubspot.body() == {
        "name": "car",
        "labels": {"singular": "Car", "plural": "Cars"},
        "properties": [PLATE],
        "primaryDisplayProperty": "plate",
        "requiredProperties": ["plate"],
        "searchableProperties": [],
        "associatedObjects": ["contacts", "2-9"],
        "description": "Our cars",
    }


def test_create_does_not_overwrite_an_existing_object(client: Client, hubspot: FakeHubSpot) -> None:
    # HubSpot would answer 201, and reset the settings of the object.
    hubspot.script(reply(json={"results": [CAR]}))
    with pytest.raises(ConflictError, match="'car' already exists: 2-123"):
        client.schemas.create(
            name="Car", singular="Car", plural="Cars", properties=[plate()], primary_display_property="plate"
        )
    assert [request.method for request in hubspot.requests] == ["GET"]


def test_creation_is_repeated_when_the_answer_is_lost(
    client: Client, hubspot: FakeHubSpot, sleeps: list[float]
) -> None:
    hubspot.script(reply(json=NO_SCHEMA), reply(502), reply(201, CAR))
    client.schemas.create(
        name="car", singular="Car", plural="Cars", properties=[plate()], primary_display_property="plate"
    )
    assert len(sleeps) == 1


def test_update(client: Client, hubspot: FakeHubSpot) -> None:
    updated = {key: value for key, value in CAR.items() if key not in {"properties", "associations"}}
    hubspot.script(reply(json=updated), reply(json=updated))
    client.schemas.update(Car, plural="Autos", description="", required_properties=(name for name in ["plate"]))
    assert hubspot.body() == {"labels": {"plural": "Autos"}, "description": "", "requiredProperties": ["plate"]}
    client.schemas.update("2-123", singular="Auto", plural="Autos", primary_display_property="color")
    assert hubspot.body() == {"labels": {"singular": "Auto", "plural": "Autos"}, "primaryDisplayProperty": "color"}
    with pytest.raises(TypeError, match="nothing to update"):
        client.schemas.update(Car)


def test_relations(client: Client, hubspot: FakeHubSpot) -> None:
    relation = {"id": "7", "fromObjectTypeId": "2-123", "toObjectTypeId": "0-1", "name": "car_to_contact"}
    hubspot.script(reply(201, relation), reply(201, relation), reply(204))
    added = client.schemas.add_association(Car, Contact)
    assert hubspot.path() == f"{SCHEMAS}/2-123/associations"
    assert hubspot.body() == {"fromObjectTypeId": "2-123", "toObjectTypeId": "contacts"}
    client.schemas.add_association(Car, "2-9", name="car_to_garage")
    assert hubspot.body() == {"fromObjectTypeId": "2-123", "toObjectTypeId": "2-9", "name": "car_to_garage"}
    client.schemas.remove_association(Car, added.id)
    assert (hubspot.requests[-1].method, hubspot.path()) == ("DELETE", f"{SCHEMAS}/2-123/associations/7")


def test_delete(client: Client, hubspot: FakeHubSpot) -> None:
    hubspot.script(reply(204), reply(204))
    client.schemas.archive(Car)
    client.schemas.purge(Car)
    assert [(request.method, request.url.params.get("archived")) for request in hubspot.requests] == [
        ("DELETE", None),
        ("DELETE", "true"),
    ]
    assert hubspot.path() == f"{SCHEMAS}/2-123"


async def test_async(aclient: AsyncClient, hubspot: FakeHubSpot) -> None:
    hubspot.script(
        reply(json={"results": [CAR]}), reply(json=CAR), reply(json=NO_SCHEMA), reply(201, CAR), reply(json=CAR),
        reply(201, CAR["associations"][0]), reply(204), reply(204), reply(204), reply(json={"results": [CAR]}),
    )  # fmt: skip
    schemas = aclient.schemas
    [car] = await schemas.list()
    assert await schemas.get(car.object_type_id) == car

    async def create() -> None:
        await schemas.create(
            name="car", singular="Car", plural="Cars", properties=[plate()], primary_display_property="plate"
        )

    await create()
    await schemas.update(Car, singular="Auto")
    relation = await schemas.add_association(Car, Contact)
    await schemas.remove_association(Car, relation.id)
    await schemas.archive(Car)
    await schemas.purge(Car)
    with pytest.raises(ConflictError):
        await create()
