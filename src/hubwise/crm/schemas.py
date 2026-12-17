"""Schemas of custom objects."""

from collections.abc import Iterable, Sequence
from typing import Any, Unpack

from hubwise._core.operation import Operation, Request, decoder, discard, segment
from hubwise._core.transport import AsyncTransport, SyncTransport
from hubwise._core.wire import Page
from hubwise.errors import ConflictError
from hubwise.models.base import ObjectType, type_name
from hubwise.models.schema import (
    ObjectSchema,
    PropertyDefinition,
    SchemaAssociation,
    SchemaChanges,
    schema_changes_to_wire,
)

__all__ = ["AsyncSchemas", "Schemas"]

_decode_schema = decoder(ObjectSchema)
_decode_schemas = decoder(Page[ObjectSchema])
_decode_association = decoder(SchemaAssociation)


class SchemaOperations:
    """Builds schema operations. Shared by both clients, performs no I/O."""

    def __init__(self, api_version: str) -> None:
        self._path = f"/crm-object-schemas/{api_version}/schemas"

    def list(self, archived: bool, *, details: bool = True) -> Operation[Sequence[ObjectSchema]]:
        params = {"archived": str(archived).lower()}
        if not details:
            params |= {"includePropertyDefinitions": "false", "includeAssociationDefinitions": "false"}

        def decode(content: bytes) -> Sequence[ObjectSchema]:
            # HubSpot may add the active schemas to the archived ones.
            return [schema for schema in _decode_schemas(content).results if schema.archived == archived]

        return Operation(Request(method="GET", path=self._path, params=params), decode)

    def get(self, object_type: ObjectType) -> Operation[ObjectSchema]:
        return Operation(Request(method="GET", path=self._schema(object_type)), _decode_schema)

    def create(
        self,
        name: str,
        singular: str,
        plural: str,
        properties: Iterable[PropertyDefinition],
        primary_display_property: str,
        associated_objects: Iterable[ObjectType],
        description: str | None,
        optional: dict[str, Iterable[str] | None],
    ) -> Operation[ObjectSchema]:
        body: dict[str, Any] = {
            "name": name,
            "labels": {"singular": singular, "plural": plural},
            "properties": [definition.to_wire() for definition in properties],
            "primaryDisplayProperty": primary_display_property,
            "associatedObjects": [type_name(object_type) for object_type in associated_objects],
        }
        if description is not None:
            body["description"] = description
        body |= {key: list(names) for key, names in optional.items() if names is not None}
        # A repeated creation gives the same object: HubSpot never makes two with the same name.
        return Operation(Request(method="POST", path=self._path, json=body, idempotent=True), _decode_schema)

    def update(self, object_type: ObjectType, changes: SchemaChanges) -> Operation[ObjectSchema]:
        request = Request(method="PATCH", path=self._schema(object_type), json=schema_changes_to_wire(changes))
        return Operation(request, _decode_schema)

    def archive(self, object_type: ObjectType) -> Operation[None]:
        return Operation(Request(method="DELETE", path=self._schema(object_type)), discard)

    def purge(self, object_type: ObjectType) -> Operation[None]:
        request = Request(method="DELETE", path=self._schema(object_type), params={"archived": "true"})
        return Operation(request, discard)

    # HubSpot's reference does not list these two routes, but they are the only way to change the relations.
    def add_association(
        self, object_type: ObjectType, to: ObjectType, name: str | None
    ) -> Operation[SchemaAssociation]:
        body = {"fromObjectTypeId": type_name(object_type), "toObjectTypeId": type_name(to)}
        if name is not None:
            body["name"] = name
        request = Request(method="POST", path=f"{self._schema(object_type)}/associations", json=body)
        return Operation(request, _decode_association)

    def remove_association(self, object_type: ObjectType, id: str) -> Operation[None]:
        path = f"{self._schema(object_type)}/associations/{segment(id)}"
        return Operation(Request(method="DELETE", path=path), discard)

    def _schema(self, object_type: ObjectType) -> str:
        return f"{self._path}/{segment(type_name(object_type))}"


def _check_new(name: str, existing: Iterable[ObjectSchema]) -> None:
    """HubSpot does not refuse a name that is taken: it overwrites the settings of the existing object."""
    for schema in existing:
        if schema.name.lower() == name.lower():
            raise ConflictError(
                f"the custom object {schema.name!r} already exists: {schema.object_type_id}", status_code=409
            )


class Schemas:
    """Custom objects of an account. Get it from :attr:`hubwise.Client.schemas`."""

    def __init__(self, transport: SyncTransport, api_version: str) -> None:
        self._transport = transport
        self._ops = SchemaOperations(api_version)

    def list(self, *, archived: bool = False) -> Sequence[ObjectSchema]:
        """List the custom objects, with their properties and associations."""
        return self._transport.execute(self._ops.list(archived))

    def get(self, object_type: ObjectType) -> ObjectSchema:
        """Fetch one schema. HubSpot may return the previous version for minutes after a change, unlike ``list``."""
        return self._transport.execute(self._ops.get(object_type))

    def create(
        self,
        *,
        name: str,
        singular: str,
        plural: str,
        properties: Iterable[PropertyDefinition],
        primary_display_property: str,
        secondary_display_properties: Iterable[str] | None = None,
        required_properties: Iterable[str] | None = None,
        searchable_properties: Iterable[str] | None = None,
        associated_objects: Iterable[ObjectType] = (),
        description: str | None = None,
    ) -> ObjectSchema:
        """Create a custom object. The name cannot be changed later.

        Raises :class:`ConflictError` if the name is taken. This takes one more request, as HubSpot would
        overwrite the settings of the existing object. It cannot notice an object created a few seconds ago.
        A deleted object with this name is lost for good.
        """
        operation = self._ops.create(
            name,
            singular,
            plural,
            properties,
            primary_display_property,
            associated_objects,
            description,
            {
                "secondaryDisplayProperties": secondary_display_properties,
                "requiredProperties": required_properties,
                "searchableProperties": searchable_properties,
            },
        )
        _check_new(name, self._transport.execute(self._ops.list(archived=False, details=False)))
        return self._transport.execute(operation)

    def update(self, object_type: ObjectType, **changes: Unpack[SchemaChanges]) -> ObjectSchema:
        """Change the given fields of a schema. The result has no properties and no associations."""
        return self._transport.execute(self._ops.update(object_type, changes))

    def add_association(self, object_type: ObjectType, to: ObjectType, *, name: str | None = None) -> SchemaAssociation:
        """Let the records of a custom object be linked to those of another type.

        To link two records, use ``associations.create``.
        """
        return self._transport.execute(self._ops.add_association(object_type, to, name))

    def remove_association(self, object_type: ObjectType, id: str) -> None:
        """Undo :meth:`add_association`, with the ID it returned. HubSpot refuses if records are still linked."""
        self._transport.execute(self._ops.remove_association(object_type, id))

    def archive(self, object_type: ObjectType) -> None:
        """Delete a custom object. HubSpot refuses if it still has records."""
        self._transport.execute(self._ops.archive(object_type))

    def purge(self, object_type: ObjectType) -> None:
        """Delete for good a custom object that is already archived."""
        self._transport.execute(self._ops.purge(object_type))


class AsyncSchemas:
    """Custom objects of an account. Get it from :attr:`hubwise.AsyncClient.schemas`."""

    def __init__(self, transport: AsyncTransport, api_version: str) -> None:
        self._transport = transport
        self._ops = SchemaOperations(api_version)

    async def list(self, *, archived: bool = False) -> Sequence[ObjectSchema]:
        """List the custom objects, with their properties and associations."""
        return await self._transport.execute(self._ops.list(archived))

    async def get(self, object_type: ObjectType) -> ObjectSchema:
        """Fetch one schema. HubSpot may return the previous version for minutes after a change, unlike ``list``."""
        return await self._transport.execute(self._ops.get(object_type))

    async def create(
        self,
        *,
        name: str,
        singular: str,
        plural: str,
        properties: Iterable[PropertyDefinition],
        primary_display_property: str,
        secondary_display_properties: Iterable[str] | None = None,
        required_properties: Iterable[str] | None = None,
        searchable_properties: Iterable[str] | None = None,
        associated_objects: Iterable[ObjectType] = (),
        description: str | None = None,
    ) -> ObjectSchema:
        """Create a custom object. The name cannot be changed later.

        Raises :class:`ConflictError` if the name is taken. This takes one more request, as HubSpot would
        overwrite the settings of the existing object. It cannot notice an object created a few seconds ago.
        A deleted object with this name is lost for good.
        """
        operation = self._ops.create(
            name,
            singular,
            plural,
            properties,
            primary_display_property,
            associated_objects,
            description,
            {
                "secondaryDisplayProperties": secondary_display_properties,
                "requiredProperties": required_properties,
                "searchableProperties": searchable_properties,
            },
        )
        _check_new(name, await self._transport.execute(self._ops.list(archived=False, details=False)))
        return await self._transport.execute(operation)

    async def update(self, object_type: ObjectType, **changes: Unpack[SchemaChanges]) -> ObjectSchema:
        """Change the given fields of a schema. The result has no properties and no associations."""
        return await self._transport.execute(self._ops.update(object_type, changes))

    async def add_association(
        self, object_type: ObjectType, to: ObjectType, *, name: str | None = None
    ) -> SchemaAssociation:
        """Let the records of a custom object be linked to those of another type.

        To link two records, use ``associations.create``.
        """
        return await self._transport.execute(self._ops.add_association(object_type, to, name))

    async def remove_association(self, object_type: ObjectType, id: str) -> None:
        """Undo :meth:`add_association`, with the ID it returned. HubSpot refuses if records are still linked."""
        await self._transport.execute(self._ops.remove_association(object_type, id))

    async def archive(self, object_type: ObjectType) -> None:
        """Delete a custom object. HubSpot refuses if it still has records."""
        await self._transport.execute(self._ops.archive(object_type))

    async def purge(self, object_type: ObjectType) -> None:
        """Delete for good a custom object that is already archived."""
        await self._transport.execute(self._ops.purge(object_type))
