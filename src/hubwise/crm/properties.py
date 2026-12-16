"""Definitions of properties and property groups."""

from collections.abc import Iterable, Iterator, Sequence
from itertools import batched
from typing import Unpack

from hubwise._core.operation import Operation, Request, decoder, discard, segment
from hubwise._core.transport import AsyncTransport, SyncTransport
from hubwise._core.wire import Batch, ItemError, Page
from hubwise.crm.batch import BatchResult, Chunk, arun_chunks, run_chunks
from hubwise.models.base import ObjectType, type_name
from hubwise.models.schema import (
    PropertyChanges,
    PropertyDefinition,
    PropertyGroup,
    PropertyGroupChanges,
    changes_to_wire,
)

__all__ = ["AsyncProperties", "Properties"]

_BATCH_SIZE = 100

_decode_property = decoder(PropertyDefinition)
_decode_properties = decoder(Page[PropertyDefinition])
_decode_batch = decoder(Batch[PropertyDefinition])
_decode_group = decoder(PropertyGroup)
_decode_groups = decoder(Page[PropertyGroup])


class PropertyOperations:
    """Builds property operations. Shared by both clients, performs no I/O."""

    def __init__(self, api_version: str) -> None:
        self._path = f"/crm/properties/{api_version}"

    def list(
        self, object_type: ObjectType, archived: bool, data_sensitivity: str | None
    ) -> Operation[Sequence[PropertyDefinition]]:
        request = Request(method="GET", path=self._type(object_type), params=_filters(archived, data_sensitivity))
        return Operation(request, lambda content: _decode_properties(content).results)

    def get(
        self, object_type: ObjectType, name: str, archived: bool, data_sensitivity: str | None
    ) -> Operation[PropertyDefinition]:
        path = self._property(object_type, name)
        return Operation(
            Request(method="GET", path=path, params=_filters(archived, data_sensitivity)), _decode_property
        )

    def create(self, object_type: ObjectType, definition: PropertyDefinition) -> Operation[PropertyDefinition]:
        request = Request(method="POST", path=self._type(object_type), json=definition.to_wire())
        return Operation(request, _decode_property)

    def create_many(
        self, object_type: ObjectType, definitions: Iterable[PropertyDefinition]
    ) -> Iterator[Chunk[PropertyDefinition, PropertyDefinition, PropertyDefinition]]:
        path = f"{self._type(object_type)}/batch/create"

        def build(
            group: tuple[PropertyDefinition, ...],
        ) -> Chunk[PropertyDefinition, PropertyDefinition, PropertyDefinition]:
            request = Request(method="POST", path=path, json={"inputs": [item.to_wire() for item in group]})
            return Chunk(
                inputs=group,
                operation=Operation(request, _decode_batch),
                succeeded=lambda batch: batch.results,
                locate=_Locator(group),
                # Property names are unique, so a repeated creation cannot make duplicates.
                rebuild=build,
            )

        return map(build, batched(definitions, _BATCH_SIZE, strict=False))

    def update(self, object_type: ObjectType, name: str, changes: PropertyChanges) -> Operation[PropertyDefinition]:
        request = Request(method="PATCH", path=self._property(object_type, name), json=changes_to_wire(changes))
        return Operation(request, _decode_property)

    def archive(self, object_type: ObjectType, name: str) -> Operation[None]:
        return Operation(Request(method="DELETE", path=self._property(object_type, name)), discard)

    def list_groups(self, object_type: ObjectType) -> Operation[Sequence[PropertyGroup]]:
        request = Request(method="GET", path=self._groups(object_type))
        return Operation(request, lambda content: _decode_groups(content).results)

    def create_group(
        self, object_type: ObjectType, name: str, label: str, display_order: int | None
    ) -> Operation[PropertyGroup]:
        body: dict[str, str | int] = {"name": name, "label": label}
        if display_order is not None:
            body["displayOrder"] = display_order
        return Operation(Request(method="POST", path=self._groups(object_type), json=body), _decode_group)

    def update_group(
        self, object_type: ObjectType, name: str, changes: PropertyGroupChanges
    ) -> Operation[PropertyGroup]:
        path = f"{self._groups(object_type)}/{segment(name)}"
        return Operation(Request(method="PATCH", path=path, json=changes_to_wire(changes)), _decode_group)

    def archive_group(self, object_type: ObjectType, name: str) -> Operation[None]:
        return Operation(Request(method="DELETE", path=f"{self._groups(object_type)}/{segment(name)}"), discard)

    def _type(self, object_type: ObjectType) -> str:
        return f"{self._path}/{segment(type_name(object_type))}"

    def _property(self, object_type: ObjectType, name: str) -> str:
        return f"{self._type(object_type)}/{segment(name)}"

    def _groups(self, object_type: ObjectType) -> str:
        return f"{self._type(object_type)}/groups"


class _Locator:
    """Finds the definitions an error is about, when its context names them."""

    def __init__(self, group: Sequence[PropertyDefinition]) -> None:
        self._by_name = {definition.name: definition for definition in group}

    def __call__(self, error: ItemError) -> Iterator[PropertyDefinition]:
        values = [value for key in ("name", "propertyName") for value in _as_list(error.context.get(key))]
        return (self._by_name[name] for name in dict.fromkeys(values) if name in self._by_name)


def _as_list(value: object) -> list[str]:
    return [str(item) for item in value] if isinstance(value, list) else [] if value is None else [str(value)]


def _filters(archived: bool, data_sensitivity: str | None) -> dict[str, str]:
    filters = {"archived": str(archived).lower()}
    if data_sensitivity is not None:
        filters["dataSensitivity"] = data_sensitivity
    return filters


class Properties:
    """Definitions of the properties of any object type. Get it from :attr:`hubwise.Client.properties`."""

    def __init__(self, transport: SyncTransport, api_version: str) -> None:
        self._transport = transport
        self._ops = PropertyOperations(api_version)

    def list(
        self, object_type: ObjectType, *, archived: bool = False, data_sensitivity: str | None = None
    ) -> Sequence[PropertyDefinition]:
        """List the properties of an object type.

        Sensitive ones are only returned for ``data_sensitivity="sensitive"`` or ``"highly_sensitive"``.
        """
        return self._transport.execute(self._ops.list(object_type, archived, data_sensitivity))

    def get(
        self, object_type: ObjectType, name: str, *, archived: bool = False, data_sensitivity: str | None = None
    ) -> PropertyDefinition:
        """Fetch one property."""
        return self._transport.execute(self._ops.get(object_type, name, archived, data_sensitivity))

    def create(self, object_type: ObjectType, definition: PropertyDefinition) -> PropertyDefinition:
        """Create a property. A definition read from another account can be passed as is."""
        return self._transport.execute(self._ops.create(object_type, definition))

    def create_many(
        self, object_type: ObjectType, definitions: Iterable[PropertyDefinition]
    ) -> BatchResult[PropertyDefinition, PropertyDefinition]:
        """Create properties in batches."""
        return run_chunks(self._transport, self._ops.create_many(object_type, definitions))

    def update(self, object_type: ObjectType, name: str, **changes: Unpack[PropertyChanges]) -> PropertyDefinition:
        """Change the given fields of a property. ``options`` must contain every option to keep."""
        return self._transport.execute(self._ops.update(object_type, name, changes))

    def archive(self, object_type: ObjectType, name: str) -> None:
        """Move a property to the recycle bin."""
        self._transport.execute(self._ops.archive(object_type, name))

    def list_groups(self, object_type: ObjectType) -> Sequence[PropertyGroup]:
        """List the property groups of an object type."""
        return self._transport.execute(self._ops.list_groups(object_type))

    def create_group(
        self, object_type: ObjectType, *, name: str, label: str, display_order: int | None = None
    ) -> PropertyGroup:
        """Create a property group."""
        return self._transport.execute(self._ops.create_group(object_type, name, label, display_order))

    def update_group(
        self, object_type: ObjectType, name: str, **changes: Unpack[PropertyGroupChanges]
    ) -> PropertyGroup:
        """Change the given fields of a property group."""
        return self._transport.execute(self._ops.update_group(object_type, name, changes))

    def archive_group(self, object_type: ObjectType, name: str) -> None:
        """Delete a property group."""
        self._transport.execute(self._ops.archive_group(object_type, name))


class AsyncProperties:
    """Definitions of the properties of any object type. Get it from :attr:`hubwise.AsyncClient.properties`."""

    def __init__(self, transport: AsyncTransport, api_version: str, max_concurrency: int) -> None:
        self._transport = transport
        self._ops = PropertyOperations(api_version)
        self._max_concurrency = max_concurrency

    async def list(
        self, object_type: ObjectType, *, archived: bool = False, data_sensitivity: str | None = None
    ) -> Sequence[PropertyDefinition]:
        """List the properties of an object type.

        Sensitive ones are only returned for ``data_sensitivity="sensitive"`` or ``"highly_sensitive"``.
        """
        return await self._transport.execute(self._ops.list(object_type, archived, data_sensitivity))

    async def get(
        self, object_type: ObjectType, name: str, *, archived: bool = False, data_sensitivity: str | None = None
    ) -> PropertyDefinition:
        """Fetch one property."""
        return await self._transport.execute(self._ops.get(object_type, name, archived, data_sensitivity))

    async def create(self, object_type: ObjectType, definition: PropertyDefinition) -> PropertyDefinition:
        """Create a property. A definition read from another account can be passed as is."""
        return await self._transport.execute(self._ops.create(object_type, definition))

    async def create_many(
        self, object_type: ObjectType, definitions: Iterable[PropertyDefinition]
    ) -> BatchResult[PropertyDefinition, PropertyDefinition]:
        """Create properties in concurrent batches."""
        return await arun_chunks(
            self._transport, self._ops.create_many(object_type, definitions), self._max_concurrency
        )

    async def update(
        self, object_type: ObjectType, name: str, **changes: Unpack[PropertyChanges]
    ) -> PropertyDefinition:
        """Change the given fields of a property. ``options`` must contain every option to keep."""
        return await self._transport.execute(self._ops.update(object_type, name, changes))

    async def archive(self, object_type: ObjectType, name: str) -> None:
        """Move a property to the recycle bin."""
        await self._transport.execute(self._ops.archive(object_type, name))

    async def list_groups(self, object_type: ObjectType) -> Sequence[PropertyGroup]:
        """List the property groups of an object type."""
        return await self._transport.execute(self._ops.list_groups(object_type))

    async def create_group(
        self, object_type: ObjectType, *, name: str, label: str, display_order: int | None = None
    ) -> PropertyGroup:
        """Create a property group."""
        return await self._transport.execute(self._ops.create_group(object_type, name, label, display_order))

    async def update_group(
        self, object_type: ObjectType, name: str, **changes: Unpack[PropertyGroupChanges]
    ) -> PropertyGroup:
        """Change the given fields of a property group."""
        return await self._transport.execute(self._ops.update_group(object_type, name, changes))

    async def archive_group(self, object_type: ObjectType, name: str) -> None:
        """Delete a property group."""
        await self._transport.execute(self._ops.archive_group(object_type, name))
