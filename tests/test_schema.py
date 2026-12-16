from typing import Any

import pytest

from hubwise import (
    AsyncClient,
    Client,
    Contact,
    Deal,
    PipelineStage,
    PropertyDefinition,
    PropertyOption,
)

from .conftest import FakeHubSpot, reply

COLOR: dict[str, Any] = {
    "name": "color",
    "label": "Color",
    "type": "enumeration",
    "fieldType": "select",
    "groupName": "info",
    "options": [{"value": "red", "label": "Red", "hidden": False, "displayOrder": 3}],
    "hasUniqueValue": False,
    "hubspotDefined": False,
    "createdAt": "2026-01-01T00:00:00Z",
    "modificationMetadata": {"archivable": True},
}
GROUP = {"name": "info", "label": "Info", "archived": False}
STAGE = {"id": "won", "label": "Won", "displayOrder": 1, "metadata": {"probability": "1.0", "isClosed": "true"}}
PIPELINE = {"id": "sales", "label": "Sales", "displayOrder": 0, "stages": [STAGE], "archived": False}
OWNER = {
    "id": "7",
    "type": "PERSON",
    "email": "jane@b.c",
    "userId": 42,
    "teams": [{"id": "1", "name": "Sales", "primary": True}],
}


def plain(name: str) -> PropertyDefinition:
    return PropertyDefinition(name=name, label=name, type="string", field_type="text", group_name="info")


def test_read_properties(client: Client, hubspot: FakeHubSpot) -> None:
    hubspot.script(reply(json={"results": [COLOR]}), reply(json=COLOR))
    [color] = client.properties.list(Contact)
    assert color.options[0].value == "red"
    assert color.hubspot_defined is False
    assert hubspot.path() == "/crm/properties/2026-09/contacts"
    client.properties.get("2-123", "color", archived=True, data_sensitivity="sensitive")
    assert hubspot.path() == "/crm/properties/2026-09/2-123/color"
    assert dict(hubspot.requests[-1].url.params) == {"archived": "true", "dataSensitivity": "sensitive"}


def test_definition_can_be_copied_to_another_account(client: Client, hubspot: FakeHubSpot) -> None:
    hubspot.script(reply(json=COLOR), reply(201, COLOR))
    client.properties.create(Contact, client.properties.get(Contact, "color"))
    writable = {key: value for key, value in COLOR.items() if key not in {"hubspotDefined", "createdAt"}}
    del writable["modificationMetadata"]
    assert hubspot.body() == writable


def test_options_keep_their_order(client: Client, hubspot: FakeHubSpot) -> None:
    hubspot.script(reply(json=COLOR))
    options = [PropertyOption(value="b", label="B"), PropertyOption(value="a", label="A", description="First")]
    client.properties.update(Contact, "color", label="Colour", field_type="radio", options=options)
    assert hubspot.body() == {
        "label": "Colour",
        "fieldType": "radio",
        "options": [
            {"value": "b", "label": "B", "hidden": False, "displayOrder": 0},
            {"value": "a", "label": "A", "hidden": False, "displayOrder": 1, "description": "First"},
        ],
    }
    with pytest.raises(TypeError, match="nothing to update"):
        client.properties.update(Contact, "color")


def test_create_many_properties(client: Client, hubspot: FakeHubSpot) -> None:
    wire = {**COLOR, "name": "a", "options": []}
    error = {"message": "exists", "category": "CONFLICT", "context": {"name": ["b"]}}
    hubspot.script(reply(207, {"results": [wire], "errors": [error, {"message": "unknown"}]}))
    a, b = plain("a"), plain("b")
    result = client.properties.create_many(Contact, [a, b])
    assert [item.name for item in result.succeeded] == ["a"]
    assert [failure.inputs for failure in result.failed] == [(b,), ()]
    assert "options" not in hubspot.body()["inputs"][0]


def test_groups(client: Client, hubspot: FakeHubSpot) -> None:
    hubspot.script(reply(json={"results": [GROUP]}), reply(201, GROUP), reply(json=GROUP), reply(204), reply(204))
    assert client.properties.list_groups(Contact)[0].name == "info"
    client.properties.create_group(Contact, name="info", label="Info", display_order=2)
    assert hubspot.body() == {"name": "info", "label": "Info", "displayOrder": 2}
    client.properties.update_group(Contact, "info", label="Information")
    client.properties.archive_group(Contact, "info")
    assert hubspot.path() == "/crm/properties/2026-09/contacts/groups/info"
    client.properties.archive(Contact, "color")
    assert hubspot.path() == "/crm/properties/2026-09/contacts/color"


def test_read_pipelines(client: Client, hubspot: FakeHubSpot) -> None:
    hubspot.script(reply(json={"results": [PIPELINE]}), reply(json=PIPELINE))
    assert client.pipelines.list(Deal)[0].id == "sales"
    pipeline = client.pipelines.get(Deal, "sales")
    assert pipeline.stage("Won").probability == 1.0
    assert PipelineStage(label="Open").probability is None
    with pytest.raises(LookupError, match="no stage 'Lost'"):
        pipeline.stage("Lost")


def test_write_pipelines(client: Client, hubspot: FakeHubSpot) -> None:
    hubspot.script(reply(201, PIPELINE), reply(json=PIPELINE))
    stages = [
        PipelineStage(label="Open", metadata={"probability": "0.2"}),
        PipelineStage(id="won", label="Won", metadata={"probability": "1.0"}, display_order=9),
    ]
    client.pipelines.create(Deal, label="Sales", stages=stages, id="sales")
    assert hubspot.body() == {
        "label": "Sales",
        "displayOrder": 0,
        "pipelineId": "sales",
        "stages": [
            {"label": "Open", "metadata": {"probability": "0.2"}, "displayOrder": 0},
            {"label": "Won", "metadata": {"probability": "1.0"}, "displayOrder": 9, "stageId": "won"},
        ],
    }
    client.pipelines.update(Deal, "sales", display_order=3)
    assert hubspot.body() == {"displayOrder": 3}


def test_write_stages(client: Client, hubspot: FakeHubSpot) -> None:
    hubspot.script(reply(201, STAGE), reply(json=STAGE))
    client.pipelines.create_stage(Deal, "sales", PipelineStage(label="Won", display_order=1))
    assert hubspot.path() == "/crm/pipelines/2026-09/deals/sales/stages"
    client.pipelines.update_stage(Deal, "sales", "won", label="Signed", metadata={"probability": "1.0"})
    assert hubspot.body() == {"label": "Signed", "metadata": {"probability": "1.0"}}
    with pytest.raises(ValueError, match="display_order"):
        client.pipelines.create_stage(Deal, "sales", PipelineStage(label="Won"))


@pytest.mark.parametrize(("force", "check"), [(False, "true"), (True, "false")])
def test_deletions_always_tell_whether_to_check_usage(
    client: Client, hubspot: FakeHubSpot, force: bool, check: str
) -> None:
    hubspot.script(reply(204), reply(204))
    client.pipelines.archive(Deal, "sales", force=force)
    client.pipelines.archive_stage("tickets", "support", "new", force=force)
    for request in hubspot.requests:
        assert dict(request.url.params) == {
            "validateReferencesBeforeDelete": check,
            "validateDealStageUsagesBeforeDelete": check,
        }


def test_owners(client: Client, hubspot: FakeHubSpot) -> None:
    hubspot.script(
        reply(json={"results": [OWNER], "paging": {"next": {"after": "7"}}}),
        reply(json={"results": []}),
        reply(json=OWNER),
    )
    [jane] = client.owners.list(email="jane@b.c")
    assert (jane.id, jane.user_id, jane.teams[0].name) == ("7", 42, "Sales")
    assert hubspot.requests[0].url.params["email"] == "jane@b.c"
    assert hubspot.requests[1].url.params["after"] == "7"
    client.owners.get("7", archived=True)
    assert hubspot.path() == "/crm/owners/2026-09/7"
    assert hubspot.requests[-1].url.params["archived"] == "true"


async def test_async(aclient: AsyncClient, hubspot: FakeHubSpot) -> None:
    results = {"results": [COLOR]}
    hubspot.script(
        reply(json=results), reply(json=COLOR), reply(201, COLOR), reply(201, results), reply(json=COLOR), reply(204),
        reply(json={"results": [GROUP]}), reply(201, GROUP), reply(json=GROUP), reply(204),
        reply(json={"results": [PIPELINE]}), reply(json=PIPELINE), reply(201, PIPELINE), reply(json=PIPELINE),
        reply(201, STAGE), reply(json=STAGE), reply(204), reply(204),
        reply(json={"results": [OWNER], "paging": {"next": {"after": "7"}}}), reply(json={"results": []}),
        reply(json=OWNER),
    )  # fmt: skip
    properties, pipelines = aclient.properties, aclient.pipelines
    assert [item.name for item in await properties.list(Contact)] == ["color"]
    await properties.create(Contact, await properties.get(Contact, "color"))
    assert (await properties.create_many(Contact, [plain("color")])).ok
    await properties.update(Contact, "color", hidden=True)
    await properties.archive(Contact, "color")
    assert len(await properties.list_groups(Contact)) == 1
    await properties.create_group(Contact, name="info", label="Info")
    await properties.update_group(Contact, "info", display_order=1)
    await properties.archive_group(Contact, "info")
    assert len(await pipelines.list(Deal)) == 1
    stages = (await pipelines.get(Deal, "sales")).stages
    await pipelines.create(Deal, label="Sales", stages=stages)
    await pipelines.update(Deal, "sales", label="Sales")
    await pipelines.create_stage(Deal, "sales", stages[0])
    await pipelines.update_stage(Deal, "sales", "won", metadata={})
    await pipelines.archive_stage(Deal, "sales", "won")
    await pipelines.archive(Deal, "sales")
    assert [owner.id async for owner in aclient.owners.list()] == ["7"]
    assert (await aclient.owners.get("7")).email == "jane@b.c"
