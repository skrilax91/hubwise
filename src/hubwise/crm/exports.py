"""Exports of records to a file."""

from collections.abc import Callable, Iterable
from datetime import UTC, datetime
from functools import reduce
from operator import and_
from typing import Any, Literal, TypedDict, Unpack

import msgspec

from hubwise._core.operation import Operation, Request, decoder, segment
from hubwise._core.polling import apoll, poll
from hubwise._core.transport import AsyncTransport, SyncTransport
from hubwise._core.wire import TaskLocator, Wire
from hubwise.errors import HubwiseError
from hubwise.models.base import ObjectType, Prop, type_name
from hubwise.models.filters import Filter, Sort

__all__ = ["AsyncExports", "Export", "Exports"]

_FINISHED = frozenset({"DONE", "FAILED", "CANCELED", "CONFLICT", "DELETED"})


class Export(msgspec.Struct, rename="camel", kw_only=True, frozen=True):
    """An export and its progress."""

    id: str
    state: str = msgspec.field(name="exportState")
    name: str | None = msgspec.field(default=None, name="exportName")
    record_count: int | None = None
    object_type_id: str | None = msgspec.field(default=None, name="objectType")
    created_at: datetime | None = None
    updated_at: datetime | None = None

    @property
    def finished(self) -> bool:
        """``True`` when HubSpot stopped working on it, successfully or not."""
        return self.state in _FINISHED

    @property
    def ok(self) -> bool:
        """``True`` when the file is ready."""
        return self.state == "DONE"


class ExportOptions(TypedDict, total=False):
    """What to export, and how.

    ``properties`` are those of the model by default. ``list_id`` exports the members of a list, instead of
    filters. ``labels`` writes what people see in HubSpot instead of the names and values of the API.
    ``associated`` adds the IDs of the linked records of up to four types. ``name`` is unique by default.
    """

    properties: Iterable[Prop[Any] | str]
    query: str
    sort: Sort
    list_id: str
    associated: Iterable[ObjectType]
    labels: bool
    name: str
    format: Literal["CSV", "XLSX", "XLS"]
    language: str


class _ExportTask(Wire):
    status: str
    result: str | None = None

    def url(self) -> str:
        if self.result is None:
            raise HubwiseError(f"the export has no file: {self.status}")
        return self.result


_decode_export = decoder(Export)
_decode_locator = decoder(TaskLocator)
_decode_task = decoder(_ExportTask)


class ExportOperations:
    """Builds export operations. Shared by both clients, performs no I/O."""

    def __init__(self, api_version: str) -> None:
        self._path = f"/crm/exports/{api_version}/export"

    def start(self, object_type: ObjectType, filters: Iterable[Filter], options: ExportOptions) -> Operation[str]:
        filters = tuple(filters)
        properties = options.get("properties")
        if properties is None:
            properties = () if isinstance(object_type, str) else object_type.property_names()
        body: dict[str, Any] = {
            "exportName": options.get("name") or _unique_name(object_type),
            "format": options.get("format", "CSV"),
            "language": options.get("language", "EN"),
            "objectType": type_name(object_type),
            "objectProperties": [item if isinstance(item, str) else item.name for item in properties],
            "associatedObjectType": [type_name(item) for item in options.get("associated", ())],
            "exportInternalValuesOptions": [] if options.get("labels") else ["NAMES", "VALUES"],
        }
        if "list_id" in options:
            if filters or "query" in options or "sort" in options:
                raise TypeError("the members of a list cannot be filtered or sorted")
            body |= {"exportType": "LIST", "listId": options["list_id"]}
        else:
            body |= {"exportType": "VIEW", "publicCrmSearchRequest": _search(filters, options)}
        request = Request(method="POST", path=f"{self._path}/async", json=body)
        return Operation(request, lambda content: _decode_locator(content).id)

    def get(self, id: str) -> Operation[Export]:
        return Operation(Request(method="GET", path=f"{self._path}/{segment(id)}"), _decode_export)

    def signed_url(self, id: str) -> Operation[str]:
        path = f"{self._path}/async/tasks/{segment(id)}/status"
        return Operation(Request(method="GET", path=path), lambda content: _decode_task(content).url())

    def download(self, url: str) -> Operation[bytes]:
        return Operation(Request(method="GET", path=url, signed_url=True), bytes)


def _unique_name(object_type: ObjectType) -> str:
    """HubSpot refuses for minutes to repeat an export that has the same name."""
    return f"{type_name(object_type)} {datetime.now(UTC).isoformat(sep=' ', timespec='milliseconds')}"


def _search(filters: tuple[Filter, ...], options: ExportOptions) -> dict[str, Any]:
    search: dict[str, Any] = {}
    if filters:
        search["filterGroups"] = reduce(and_, filters).to_wire()
    if query := options.get("query"):
        search["query"] = query
    if sort := options.get("sort"):
        order = "ASC" if sort.direction == "ASCENDING" else "DESC"
        search["sorts"] = [{"propertyName": sort.property, "order": order}]
    return search


class Exports:
    """Exports of records to a file. Get it from :attr:`hubwise.Client.exports`."""

    def __init__(self, transport: SyncTransport, api_version: str) -> None:
        self._transport = transport
        self._ops = ExportOperations(api_version)

    def run(
        self,
        object_type: ObjectType,
        *filters: Filter,
        on_update: Callable[[Export], object] | None = None,
        timeout: float | None = None,
        **options: Unpack[ExportOptions],
    ) -> Export:
        """Export the records that match every filter, and wait for the end. Then call :meth:`download`.

        ``on_update`` is called each time the export progresses.
        """
        return self.wait(self.start(object_type, *filters, **options).id, on_update=on_update, timeout=timeout)

    def start(self, object_type: ObjectType, *filters: Filter, **options: Unpack[ExportOptions]) -> Export:
        """Start an export without waiting for the end."""
        return self.get(self._transport.execute(self._ops.start(object_type, filters, options)))

    def wait(
        self, id: str, *, on_update: Callable[[Export], object] | None = None, timeout: float | None = None
    ) -> Export:
        """Wait for the end of an export. Raises ``TimeoutError`` after ``timeout`` seconds, if given."""
        return poll(lambda: self.get(id), lambda export: export.finished, on_update, timeout)

    def get(self, id: str) -> Export:
        """Fetch the progress of an export."""
        return self._transport.execute(self._ops.get(id))

    def download(self, id: str) -> bytes:
        """Fetch the file of a finished export. HubSpot sends a zip archive if it is large."""
        return self._transport.execute(self._ops.download(self.signed_url(id)))

    def signed_url(self, id: str) -> str:
        """Create an address that opens the file without a token, for five minutes."""
        return self._transport.execute(self._ops.signed_url(id))


class AsyncExports:
    """Exports of records to a file. Get it from :attr:`hubwise.AsyncClient.exports`."""

    def __init__(self, transport: AsyncTransport, api_version: str) -> None:
        self._transport = transport
        self._ops = ExportOperations(api_version)

    async def run(
        self,
        object_type: ObjectType,
        *filters: Filter,
        on_update: Callable[[Export], object] | None = None,
        timeout: float | None = None,
        **options: Unpack[ExportOptions],
    ) -> Export:
        """Export the records that match every filter, and wait for the end. Then call :meth:`download`.

        ``on_update`` is called each time the export progresses. It may be a coroutine function.
        """
        export = await self.start(object_type, *filters, **options)
        return await self.wait(export.id, on_update=on_update, timeout=timeout)

    async def start(self, object_type: ObjectType, *filters: Filter, **options: Unpack[ExportOptions]) -> Export:
        """Start an export without waiting for the end."""
        return await self.get(await self._transport.execute(self._ops.start(object_type, filters, options)))

    async def wait(
        self, id: str, *, on_update: Callable[[Export], object] | None = None, timeout: float | None = None
    ) -> Export:
        """Wait for the end of an export. Raises ``TimeoutError`` after ``timeout`` seconds, if given."""
        return await apoll(lambda: self.get(id), lambda export: export.finished, on_update, timeout)

    async def get(self, id: str) -> Export:
        """Fetch the progress of an export."""
        return await self._transport.execute(self._ops.get(id))

    async def download(self, id: str) -> bytes:
        """Fetch the file of a finished export. HubSpot sends a zip archive if it is large."""
        return await self._transport.execute(self._ops.download(await self.signed_url(id)))

    async def signed_url(self, id: str) -> str:
        """Create an address that opens the file without a token, for five minutes."""
        return await self._transport.execute(self._ops.signed_url(id))
