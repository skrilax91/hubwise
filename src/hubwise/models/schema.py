"""Settings of a HubSpot account: properties, pipelines and owners."""

from collections.abc import Iterable
from datetime import datetime
from typing import Any, Required, TypedDict

import msgspec

__all__ = [
    "Owner",
    "Pipeline",
    "PipelineChanges",
    "PipelineStage",
    "PropertyChanges",
    "PropertyDefinition",
    "PropertyGroup",
    "PropertyGroupChanges",
    "PropertyOption",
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
    group_name: str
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
    """A team an owner belongs to."""

    id: str
    name: str
    primary: bool = False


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


def changes_to_wire(changes: PropertyChanges | PropertyGroupChanges | PipelineChanges | StageChanges) -> dict[str, Any]:
    """Build the body of a partial update."""
    if not changes:
        raise TypeError("nothing to update: pass at least one change")
    body: dict[str, Any] = {_camel(name): value for name, value in changes.items()}
    if "options" in body:
        body["options"] = _options(body["options"])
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
