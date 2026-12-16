import importlib.util
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from hubwise import Client, Contact, PropertyDefinition, PropertyOption, cli

from .conftest import Trash

LABEL = 'A "quoted" label\n with a new line'


def generate(path: Path, *arguments: str) -> Any:
    assert cli.main(["models", *arguments, "--output", str(path)]) == 0
    spec = importlib.util.spec_from_file_location("generated", path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_generated_model(hs: Client, unique: str, trash: Trash, tmp_path: Path) -> None:
    def create(name: str, type: str, field_type: str, *options: PropertyOption) -> str:
        name = f"{unique}_{name}"
        definition = PropertyDefinition(
            name=name, label=LABEL, type=type, field_type=field_type, group_name="contactinformation", options=options
        )
        trash.call(lambda: hs.properties.archive(Contact, name))
        hs.properties.create(Contact, definition)
        return name

    colors = [PropertyOption(value="dark blue", label="Bleu nuit"), PropertyOption(value="42", label="Réséda")]
    color = create("color", "enumeration", "select", *colors)
    tags = create("tags", "enumeration", "checkbox", *colors)
    size = create("size", "number", "number")
    day = create("day", "date", "date")

    module = generate(tmp_path / "models.py", "contacts", "-i", "hs_lead_status")
    tag = getattr(module, f"Contact{unique.capitalize()}Tags")
    values = {
        color: getattr(module, f"Contact{unique.capitalize()}Color").DARK_BLUE,
        tags: [tag.DARK_BLUE, tag.RESEDA],
        size: Decimal("1.5"),
        day: date(2026, 2, 3),
        "hs_lead_status": module.ContactHsLeadStatus.OPEN_DEAL,
    }
    contact = hs.objects(module.Contact).create(module.Contact(email=f"{unique}@example.com", **values))
    trash.add(contact)
    stored = hs.objects(module.Contact).get(contact.id)
    assert {name: getattr(stored, name) for name in values} == values


def test_custom_object(hs: Client, unique: str, trash: Trash, tmp_path: Path) -> None:
    schemas = "/crm-object-schemas/2026-09/schemas"
    plate = {"name": "plate", "label": "Plate", "type": "string", "fieldType": "text", "hasUniqueValue": True}
    definition = {
        "name": unique,
        "labels": {"singular": "Company car", "plural": "Company cars"},
        "primaryDisplayProperty": "plate",
        "requiredProperties": ["plate"],
        "properties": [plate],
        "associatedObjects": ["CONTACT"],
    }
    object_id = hs.request("POST", schemas, json=definition)["objectTypeId"]
    trash.call(lambda: hs.request("DELETE", f"{schemas}/{object_id}", params={"archived": "true"}))
    trash.call(lambda: hs.request("DELETE", f"{schemas}/{object_id}"))

    model = generate(tmp_path / "models.py", f"Car={object_id}").Car
    assert model.object_type == object_id
    cars = hs.objects(model)
    created = cars.create_many([model(plate="A"), model(plate="B")])
    trash.call(lambda: cars.archive_many(created.succeeded))
    created.raise_for_failures()
    assert cars.get("A", key=model.plate).plate == "A"

    contact = hs.objects(Contact).create(Contact(email=f"{unique}@example.com"))
    trash.add(contact)
    hs.associations.create_many([(contact, car) for car in created.succeeded]).raise_for_failures()
    assert {link.to for link in hs.associations.list(contact, model)} == {car.ref for car in created.succeeded}


@pytest.mark.parametrize("object_type", ["contacts", "companies", "deals"])
def test_every_hubspot_property_can_be_read(
    hs: Client, object_type: str, unique: str, trash: Trash, tmp_path: Path
) -> None:
    module = generate(tmp_path / "models.py", f"Generated={object_type}", "--all")
    created = hs.request(
        "POST",
        f"/crm/objects/2026-09/{object_type}",
        json={"properties": SAMPLES[object_type] | {NAMES[object_type]: unique}},
    )
    trash.call(lambda: hs.objects(module.Generated).archive(created["id"]))
    result = hs.objects(module.Generated).get_many([created["id"]])
    result.raise_for_failures()
    [record] = result.succeeded
    read = {name: getattr(record, name) for name in module.Generated._props}
    known = {name: value for name, value in read.items() if value is not None}
    assert len(known) > 5
    assert any(isinstance(value, datetime) and value.tzinfo is UTC for value in known.values())


NAMES = {"contacts": "lastname", "companies": "name", "deals": "dealname"}
SAMPLES: dict[str, dict[str, str]] = {
    "contacts": {"hs_lead_status": "NEW"},
    "companies": {"industry": "BANKING"},
    "deals": {"pipeline": "default", "dealstage": "appointmentscheduled", "amount": "12.5"},
}
