import time
from datetime import UTC, date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

import pytest

from hubwise import (
    BadRequestError,
    Client,
    Contact,
    CrmObject,
    Deal,
    PipelineStage,
    Prop,
    PropertyDefinition,
    PropertyOption,
)

from .conftest import Retry, Trash


class Color(StrEnum):
    RED = "red"
    BLUE = "blue"


@pytest.fixture
def group(hs: Client, trash: Trash, unique: str) -> str:
    hs.properties.create_group(Contact, name=unique, label=unique)
    trash.call(lambda: hs.properties.archive_group(Contact, unique))
    return unique


def define(group: str, suffix: str, type_: str, field_type: str, *options: str) -> PropertyDefinition:
    name = f"{group}_{suffix}"
    choices = tuple(PropertyOption(value=value, label=value.title()) for value in options)
    return PropertyDefinition(
        name=name, label=name, type=type_, field_type=field_type, group_name=group, options=choices
    )


def test_every_type_survives_a_round_trip(hs: Client, trash: Trash, group: str, eventually: Retry) -> None:
    definitions = [
        define(group, "number", "number", "number"),
        define(group, "flag", "bool", "booleancheckbox", "true", "false"),
        define(group, "day", "date", "date"),
        define(group, "moment", "datetime", "date"),
        define(group, "color", "enumeration", "select", *Color),
        define(group, "colors", "enumeration", "checkbox", *Color),
    ]
    for definition in definitions:
        trash.call(lambda name=definition.name: hs.properties.archive(Contact, name))  # type: ignore[misc]
    hs.properties.create_many(Contact, definitions).raise_for_failures()

    class Typed(CrmObject, object_type="contacts"):
        number: Prop[Decimal] = Prop(f"{group}_number")
        flag: Prop[bool] = Prop(f"{group}_flag")
        day: Prop[date] = Prop(f"{group}_day")
        moment: Prop[datetime] = Prop(f"{group}_moment")
        color: Prop[Color] = Prop(f"{group}_color")
        colors: Prop[list[Color]] = Prop(f"{group}_colors")

    values: dict[str, Any] = {
        "number": Decimal("19.9"),
        "flag": True,
        "day": date(2026, 3, 1),
        "moment": datetime(2026, 3, 1, 12, 30, tzinfo=UTC),
        "color": Color.RED,
        "colors": [Color.RED, Color.BLUE],
    }
    created = trash.add(Typed(**values))
    hs.objects(Typed).create(created)
    stored = hs.objects(Typed).get(str(created.id))
    assert {name: getattr(stored, name) for name in values} == values

    stored.day, stored.moment = values["day"], values["moment"]
    assert not stored.changes

    matches = [
        Typed.number == values["number"],
        Typed.flag == values["flag"],
        Typed.day == values["day"],
        Typed.moment.between(values["moment"], values["moment"]),
        Typed.color.in_([Color.RED]),
    ]
    for condition in matches:
        eventually(lambda condition=condition: hs.objects(Typed).count(condition) == 1)  # type: ignore[misc]


def test_options_left_out_of_an_update(hs: Client, trash: Trash, group: str) -> None:
    definition = define(group, "color", "enumeration", "select", *Color)
    trash.call(lambda: hs.properties.archive(Contact, definition.name))
    hs.properties.create(Contact, definition)
    updated = hs.properties.update(Contact, definition.name, options=[PropertyOption(value="red", label="Red")])
    assert [option.value for option in updated.options] == ["red"]


def test_create_many_properties_tells_which_one_failed(hs: Client, trash: Trash, group: str) -> None:
    good = define(group, "good", "string", "text")
    taken = PropertyDefinition(name="email", label="Email", type="string", field_type="text", group_name=group)
    invalid = define(group, "invalid", "string", "select")
    trash.call(lambda: hs.properties.archive(Contact, good.name))

    refused = hs.properties.create_many(Contact, [good, invalid])
    assert refused.succeeded == []
    assert [failure.inputs for failure in refused.failed] == [(good, invalid)]

    partial = hs.properties.create_many(Contact, [good, taken])
    assert [item.name for item in partial.succeeded] == [good.name]
    assert [failure.inputs for failure in partial.failed] == [(taken,)]


def test_pipeline_in_use_is_protected(hs: Client, trash: Trash, unique: str, eventually: Retry) -> None:
    pipeline = hs.pipelines.create(
        Deal,
        label=unique,
        stages=[
            PipelineStage(label="Open", metadata={"probability": "0.2"}),
            PipelineStage(label="Won", metadata={"probability": "1.0"}),
        ],
    )
    trash.call(lambda: hs.pipelines.archive(Deal, pipeline.id, force=True))
    assert [stage.label for stage in pipeline.stages] == ["Open", "Won"]

    added = hs.pipelines.create_stage(
        Deal, pipeline.id, PipelineStage(label="Lost", display_order=2, metadata={"probability": "0.0"})
    )
    renamed = hs.pipelines.update_stage(
        Deal, pipeline.id, str(added.id), label="Dropped", metadata={"probability": "0.0"}
    )
    assert renamed.label == "Dropped"

    stage = pipeline.stage("Open")
    hs.objects(Deal).create(trash.add(Deal(name=unique, pipeline=pipeline.id, stage=stage.id)))
    in_stage = Deal.stage == str(stage.id)
    # HubSpot only protects the pipeline once it has indexed the deal, which the search tells us.
    eventually(lambda: all(hs.objects(Deal).count(in_stage) == 1 for _ in range(3)))
    time.sleep(10)
    with pytest.raises(BadRequestError):
        hs.pipelines.archive_stage(Deal, pipeline.id, str(stage.id))
    with pytest.raises(BadRequestError):
        hs.pipelines.archive(Deal, pipeline.id)
    hs.pipelines.archive_stage(Deal, pipeline.id, str(added.id))


def test_owners(hs: Client) -> None:
    owner = next(hs.owners.list())
    assert hs.owners.get(owner.id) == owner
    assert owner in list(hs.owners.list(email=owner.email))
