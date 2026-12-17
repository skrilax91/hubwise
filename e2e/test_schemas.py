import time

import pytest

from hubwise import BadRequestError, Client, Company, ConflictError, Contact, CrmObject, Deal, PropertyDefinition

from .conftest import Retry, Trash


def text(name: str) -> PropertyDefinition:
    return PropertyDefinition(name=name, label=name.title(), type="string", field_type="text")


def test_life_of_a_custom_object(hs: Client, unique: str, trash: Trash, eventually: Retry) -> None:
    def create() -> str:
        schema = hs.schemas.create(
            name=unique,
            singular=unique,
            plural=f"{unique}s",
            properties=[text("plate"), text("color")],
            primary_display_property="plate",
            secondary_display_properties=["color"],
            associated_objects=[Contact, Company],
            description="Temporary",
        )
        object_id = schema.object_type_id
        trash.call(lambda: hs.schemas.purge(object_id))
        trash.call(lambda: hs.schemas.archive(object_id))
        assert {item.name for item in schema.properties} == {"plate", "color"}
        assert {"0-1", "0-2"} <= {link.to_object_type_id for link in schema.associations}
        return object_id

    def ids(*, archived: bool = False) -> set[str]:
        return {schema.object_type_id for schema in hs.schemas.list(archived=archived)}

    object_id = create()
    # Lists are late by a few seconds, and go back and forth in the meantime.
    time.sleep(10)
    eventually(lambda: object_id in ids())
    with pytest.raises(ConflictError, match=object_id):
        create()

    updated = hs.schemas.update(object_id, plural=f"{unique}z", description="", required_properties=[])
    time.sleep(10)
    [listed] = [schema for schema in hs.schemas.list() if schema.name == unique]
    for schema in (updated, listed):
        assert (schema.labels.singular, schema.labels.plural) == (unique, f"{unique}z")
        assert not schema.description
        assert schema.required_properties == ()
        assert schema.secondary_display_properties == ("color",)

    class Car(CrmObject, object_type=object_id):
        pass

    car = hs.objects(Car).create(Car())
    trash.call(lambda: hs.objects(Car).archive(car))
    with pytest.raises(BadRequestError, match="records"):
        hs.schemas.archive(Car)
    hs.objects(Car).archive(car)
    hs.schemas.archive(Car)
    eventually(lambda: object_id not in ids() and object_id in ids(archived=True))
    hs.schemas.purge(Car)
    eventually(lambda: object_id not in ids(archived=True))


@pytest.mark.parametrize("model", [Contact, Company, Deal])
def test_standard_objects_have_a_schema_too(hs: Client, model: type[CrmObject]) -> None:
    schema = hs.schemas.get(model)
    assert schema.object_type_id.startswith("0-")
    assert len(schema.properties) > 50
