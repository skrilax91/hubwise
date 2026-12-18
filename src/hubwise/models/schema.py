"""Settings of a HubSpot account: properties, custom objects, pipelines, owners and lists."""

from collections.abc import Iterable
from datetime import datetime
from typing import Any, Required, TypedDict, cast

import msgspec

__all__ = [
    "ObjectSchema",
    "Owner",
    "Pipeline",
    "PipelineChanges",
    "PipelineStage",
    "PropertyChanges",
    "PropertyDefinition",
    "PropertyGroup",
    "PropertyGroupChanges",
    "PropertyOption",
    "RecordList",
    "SchemaAssociation",
    "SchemaChanges",
    "SchemaLabels",
    "StageChanges",
    "Team",
]


class PropertyOption(msgspec.Struct, rename="camel", kw_only=True, frozen=True):
    """A choice of an enumeration property. ``value`` is stored, ``label`` is displayed."""

    value: str
    label: str
    description: str | None = None
    display_order: int | None = None
    hidden: bool = False


class PropertyDefinition(msgspec.Struct, rename="camel", kw_only=True, frozen=True):
    """A property as configured in HubSpot."""

    name: str
    label: str
    type: str
    field_type: str
    group_name: str = ""
    """Can only be left empty when creating a custom object, which has its own group."""
    description: str | None = None
    options: tuple[PropertyOption, ...] = ()
    display_order: int | None = None
    has_unique_value: bool | None = None
    hidden: bool | None = None
    form_field: bool | None = None
    calculation_formula: str | None = None
    data_sensitivity: str | None = None
    external_options: bool | None = None
    referenced_object_type: str | None = None
    show_currency_symbol: bool | None = None
    currency_property_name: str | None = None
    number_display_hint: str | None = None

    # Set by HubSpot, and never sent back.
    hubspot_defined: bool | None = None
    calculated: bool | None = None
    archived: bool | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None
    archived_at: datetime | None = None

    def to_wire(self) -> dict[str, Any]:
        body = {
            _camel(name): value
            for name in self.__struct_fields__
            if name not in _READ_ONLY and (value := getattr(self, name)) is not None
        }
        body.pop("options")
        if not self.group_name:
            del body["groupName"]
        return {**body, "options": _options(self.options)} if self.options else body


_READ_ONLY = frozenset({"hubspot_defined", "calculated", "archived", "created_at", "updated_at", "archived_at"})


class PropertyChanges(TypedDict, total=False):
    """What can be changed on an existing property."""

    label: str
    type: str
    field_type: str
    group_name: str
    description: str
    options: Iterable[PropertyOption]
    display_order: int
    hidden: bool
    form_field: bool
    calculation_formula: str
    show_currency_symbol: bool
    currency_property_name: str
    number_display_hint: str


class PropertyGroup(msgspec.Struct, rename="camel", kw_only=True, frozen=True):
    """A group of properties in the HubSpot interface."""

    name: str
    label: str
    display_order: int | None = None
    archived: bool = False


class PropertyGroupChanges(TypedDict, total=False):
    """What can be changed on an existing property group."""

    label: str
    display_order: int


class SchemaLabels(msgspec.Struct, kw_only=True, frozen=True):
    """Names of a custom object in the HubSpot interface."""

    singular: str = ""
    plural: str = ""


class SchemaAssociation(msgspec.Struct, rename="camel", kw_only=True, frozen=True):
    """A link that records of two types can have. ``id`` is the ID of the association type."""

    id: str
    from_object_type_id: str
    to_object_type_id: str
    name: str | None = None


class ObjectSchema(msgspec.Struct, rename="camel", kw_only=True, frozen=True):
    """A custom object as configured in HubSpot."""

    name: str
    object_type_id: str
    """Identifies the object in the API, such as ``2-1234567``. It is different in each account."""
    fully_qualified_name: str | None = None
    labels: SchemaLabels = msgspec.field(default_factory=SchemaLabels)
    description: str | None = None
    primary_display_property: str = ""
    secondary_display_properties: tuple[str, ...] = ()
    required_properties: tuple[str, ...] = ()
    searchable_properties: tuple[str, ...] = ()
    properties: tuple[PropertyDefinition, ...] = ()
    associations: tuple[SchemaAssociation, ...] = ()
    archived: bool = False
    created_at: datetime | None = None
    updated_at: datetime | None = None


class SchemaChanges(TypedDict, total=False):
    """What can be changed on an existing custom object. Lists are replaced."""

    singular: str
    plural: str
    description: str
    primary_display_property: str
    secondary_display_properties: Iterable[str]
    required_properties: Iterable[str]
    searchable_properties: Iterable[str]


class PipelineStage(msgspec.Struct, rename="camel", kw_only=True, frozen=True):
    """A step of a pipeline.

    Deal stages need ``metadata={"probability": "0.5"}``. Ticket stages accept
    ``metadata={"ticketState": "OPEN"}`` or ``"CLOSED"``. HubSpot picks the ``id`` if you leave it empty.
    """

    label: str
    id: str | None = None
    display_order: int | None = None
    metadata: dict[str, str | None] = {}
    archived: bool = False

    @property
    def probability(self) -> float | None:
        """Chances of winning a deal at this stage, from 0 to 1."""
        raw = self.metadata.get("probability")
        return float(raw) if raw else None

    def to_wire(self, position: int | None = None) -> dict[str, Any]:
        order = position if self.display_order is None else self.display_order
        if order is None:
            raise ValueError(f"set the display_order of stage {self.label!r} to choose its place in the pipeline")
        body: dict[str, Any] = {
            "label": self.label,
            "metadata": self.metadata,
            "displayOrder": order,
        }
        if self.id is not None:
            body["stageId"] = self.id
        return body


class StageChanges(TypedDict, total=False):
    """What can be changed on an existing stage. HubSpot always requires ``metadata``."""

    metadata: Required[dict[str, str | None]]
    label: str
    display_order: int


class Pipeline(msgspec.Struct, rename="camel", kw_only=True, frozen=True):
    """A sequence of stages that records go through."""

    id: str
    label: str
    display_order: int | None = None
    stages: tuple[PipelineStage, ...] = ()
    archived: bool = False

    def stage(self, label: str) -> PipelineStage:
        """Find a stage by its label."""
        for stage in self.stages:
            if stage.label == label:
                return stage
        raise LookupError(f"pipeline {self.label!r} has no stage {label!r}")


class PipelineChanges(TypedDict, total=False):
    """What can be changed on an existing pipeline. Stages have their own methods."""

    label: str
    display_order: int


class Team(msgspec.Struct, rename="camel", kw_only=True, frozen=True):
    """A team of users.

    Read from ``hs.users.teams()``, it lists the IDs of its members. Read from an owner, ``primary`` tells whether it
    is their main team.
    """

    id: str
    name: str
    primary: bool = False
    user_ids: tuple[str, ...] = ()
    secondary_user_ids: tuple[str, ...] = ()


class Owner(msgspec.Struct, rename="camel", kw_only=True, frozen=True):
    """Someone records can be assigned to. Assign with ``id``, not ``user_id``."""

    id: str
    type: str | None = None
    email: str | None = None
    first_name: str | None = None
    last_name: str | None = None
    user_id: int | None = None
    teams: tuple[Team, ...] = ()
    archived: bool = False


class RecordList(msgspec.Struct, rename="camel", kw_only=True, frozen=True):
    """A list of records of one type. HubSpot fills it by itself when ``processing_type`` is ``DYNAMIC``."""

    id: str = msgspec.field(name="listId")
    name: str
    object_type_id: str
    processing_type: str
    processing_status: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None
    deleted_at: datetime | None = None


def changes_to_wire(changes: PropertyChanges | PropertyGroupChanges | PipelineChanges | StageChanges) -> dict[str, Any]:
    """Build the body of a partial update."""
    if not changes:
        raise TypeError("nothing to update: pass at least one change")
    body: dict[str, Any] = {_camel(name): value for name, value in changes.items()}
    if "options" in body:
        body["options"] = _options(body["options"])
    return body


def schema_changes_to_wire(changes: SchemaChanges) -> dict[str, Any]:
    """Build the body of a partial update. HubSpot keeps the label that is not sent."""
    if not changes:
        raise TypeError("nothing to update: pass at least one change")
    body: dict[str, Any] = {}
    for name, value in changes.items():
        if name in {"singular", "plural"}:
            body.setdefault("labels", {})[name] = value
        else:
            body[_camel(name)] = value if isinstance(value, str) else list(cast("Iterable[str]", value))
    return body


def _options(options: Iterable[PropertyOption]) -> list[dict[str, Any]]:
    """Options keep the order they are given in, unless they have an explicit one."""
    return [
        {
            "value": option.value,
            "label": option.label,
            "hidden": option.hidden,
            "displayOrder": position if option.display_order is None else option.display_order,
            **({} if option.description is None else {"description": option.description}),
        }
        for position, option in enumerate(options)
    ]


def _camel(name: str) -> str:
    first, *others = name.split("_")
    return first + "".join(map(str.capitalize, others))
