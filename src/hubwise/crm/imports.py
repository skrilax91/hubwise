"""Imports of records from files."""

import csv
from collections.abc import AsyncIterator, Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass
from datetime import datetime
from io import StringIO
from itertools import islice
from pathlib import Path
from typing import Any, Literal, TypedDict, Unpack

import msgspec

from hubwise._core.operation import FileSource, Operation, Request, Upload, decoder, discard, segment, upload
from hubwise._core.polling import apoll, poll
from hubwise._core.transport import AsyncTransport, SyncTransport
from hubwise._core.wire import Page
from hubwise.crm.associations import AssociationOperations, AssociationType
from hubwise.models.base import ObjectType, Prop, type_name

__all__ = ["AsyncImports", "Import", "ImportFailure", "ImportFile", "Imports", "LinkTo"]

type Route = tuple[str, str]

_IMPORTS_PAGE_SIZE = 100
_FAILURES_PAGE_SIZE = 100
_FINISHED = frozenset({"DONE", "FAILED", "CANCELED", "REVERTED"})
_RECORD_ID = "hs_object_id"
# Without their type, HubSpot does not look for an existing record and creates a duplicate.
_IDENTIFIERS = frozenset({("contacts", "email"), ("companies", "domain")})


@dataclass(frozen=True, slots=True, eq=False)
class LinkTo:
    """A column that identifies a record of another file of the import, to link both records.

    The other file must have a column for ``property``. Pass ``type`` to use another link than the default one.
    """

    property: Prop[Any]
    type: AssociationType | None = None


type Column = Prop[Any] | str | LinkTo | None


class ImportFile:
    """A file to import, and the property that receives each of its columns.

    ``source`` is a path, or ``bytes`` with a ``name``. ``columns`` maps the headers of the file to properties.
    The ones of another model create records of that type, linked to those of ``object_type``. The columns left
    out of a CSV file are ignored. In a spreadsheet, list every column in order, with ``None`` to ignore it.

    Existing records are found by ID, by email for contacts and by domain for companies. Pass ``key`` to find
    them by another unique property.
    """

    def __init__(
        self,
        source: FileSource,
        object_type: ObjectType,
        columns: Mapping[str, Column],
        *,
        key: Prop[Any] | str | None = None,
        name: str | None = None,
    ) -> None:
        self.source = source
        self.object_type = object_type
        self.columns = dict(columns)
        self.key = None if key is None else _name(key)
        self.name = name


class ImportOptions(TypedDict, total=False):
    """How to import.

    ``operation`` is ``UPSERT`` by default: create the records that do not exist and update the others.
    ``create_list`` makes a list of the imported contacts. ``marketing`` sets the marketing status of contacts.
    """

    name: str
    operation: Literal["UPSERT", "CREATE", "UPDATE"]
    date_format: Literal["YEAR_MONTH_DAY", "DAY_MONTH_YEAR", "MONTH_DAY_YEAR"]
    create_list: bool
    marketing: bool


class _ObjectList(msgspec.Struct, rename="camel", frozen=True):
    list_id: str


class _Metadata(msgspec.Struct, rename="camel", frozen=True):
    counters: dict[str, int] = msgspec.field(default_factory=dict)
    object_lists: tuple[_ObjectList, ...] = ()


class Import(msgspec.Struct, rename="camel", kw_only=True, frozen=True):
    """An import and its progress."""

    id: str
    state: str
    name: str | None = msgspec.field(default=None, name="importName")
    created_at: datetime | None = None
    updated_at: datetime | None = None
    _metadata: _Metadata = msgspec.field(default=_Metadata(), name="metadata")

    @property
    def counters(self) -> Mapping[str, int]:
        """Numbers given by HubSpot, such as ``TOTAL_ROWS``, ``CREATED_OBJECTS``, ``UPDATED_OBJECTS`` and ``ERRORS``."""
        return self._metadata.counters

    @property
    def list_id(self) -> str | None:
        """The list made with ``create_list``."""
        return self._metadata.object_lists[0].list_id if self._metadata.object_lists else None

    @property
    def finished(self) -> bool:
        """``True`` when HubSpot stopped working on it, successfully or not."""
        return self.state in _FINISHED

    @property
    def ok(self) -> bool:
        """``True`` when everything was imported. Otherwise, see :meth:`Imports.failures`."""
        return self.state == "DONE" and not self.counters.get("ERRORS")


class _Source(msgspec.Struct, rename="camel", frozen=True):
    line_number: int | None = None
    row_data: tuple[str | None, ...] | None = None


class ImportFailure(msgspec.Struct, rename="camel", kw_only=True, frozen=True):
    """A row, or a value, that HubSpot could not import."""

    id: str
    type: str = msgspec.field(name="errorType")
    message: str | None = msgspec.field(default=None, name="errorMessage")
    value: str | None = msgspec.field(default=None, name="invalidValueToDisplay")
    object_type_id: str | None = None
    _source: _Source = msgspec.field(default=_Source(), name="sourceData")

    @property
    def line(self) -> int | None:
        """Line of the file, the header being line 1."""
        return self._source.line_number

    @property
    def row(self) -> tuple[str | None, ...]:
        """Content of the line."""
        return self._source.row_data or ()


_decode_import = decoder(Import)
_decode_imports = decoder(Page[Import])
_decode_failures = decoder(Page[ImportFailure])


class ImportPlan:
    """Checks the files, and builds the request that HubSpot expects."""

    def __init__(self, files: Iterable[ImportFile], options: ImportOptions) -> None:
        self._files = [_Mapping(file) for file in files]
        self._options = options
        if not self._files:
            raise TypeError("pass at least one file")
        names = [file.upload.name for file in self._files]
        if len(set(names)) < len(names):
            raise ValueError("the files of an import must have different names")
        self._targets: set[tuple[str, str]] = set()
        for file in self._files:
            for link in file.links:
                target = (file.type_of(link.property), link.property.name)
                if not any(target in other.properties for other in self._files if other is not file):
                    raise ValueError(
                        f"no other file has a column for {target[1]!r} of {target[0]}. To link existing records, "
                        "map the column to the property itself"
                    )
                self._targets.add(target)

    @property
    def routes(self) -> set[Route]:
        """Pairs of object types whose default link is needed."""
        return {
            (file.object_type, file.type_of(link.property))
            for file in self._files
            for link in file.links
            if link.type is None
        }

    def operation(self, path: str, links: Mapping[Route, AssociationType]) -> Operation[Import]:
        options = self._options
        types = {name for file in self._files for name, _ in file.properties} | {
            file.object_type for file in self._files
        }
        body: dict[str, Any] = {
            "name": options.get("name") or ", ".join(file.upload.name for file in self._files),
            "importOperations": dict.fromkeys(sorted(types), options.get("operation", "UPSERT")),
            "dateFormat": options.get("date_format", "YEAR_MONTH_DAY"),
            "files": [file.to_wire(self._targets, links) for file in self._files],
        }
        if "create_list" in options:
            body["createContactListFromImport"] = options["create_list"]
        if "marketing" in options:
            body["marketableContactImport"] = options["marketing"]
        form = {"importRequest": msgspec.json.encode(body).decode()}
        request = Request(method="POST", path=path, form=form, files=[file.upload for file in self._files])
        return Operation(request, _decode_import)


class _Mapping:
    """The columns of one file."""

    def __init__(self, file: ImportFile) -> None:
        self.upload = upload("files", file.source, file.name)
        self.object_type = type_name(file.object_type)
        self._model = file.object_type
        self._key = file.key
        self._format = _file_format(self.upload.name)
        self._columns: list[tuple[str, Column]] = list(file.columns.items())
        if self._format == "CSV":
            header = _read_header(self.upload, file.columns)
            self._columns = [(name, file.columns.get(name)) for name in header]
        self.links = [column for _, column in self._columns if isinstance(column, LinkTo)]
        self.properties = {
            (self.type_of(column), _name(column))
            for _, column in self._columns
            if column is not None and not isinstance(column, LinkTo)
        }
        if self._key is not None and (self.object_type, self._key) not in self.properties:
            raise ValueError(f"no column of {self.upload.name} is mapped to the key {self._key!r}")

    def type_of(self, column: Prop[Any] | str) -> str:
        """A property belongs to the model that declares it, unless the model of the file inherits from it."""
        if isinstance(column, str) or column.owner is None or not column.owner.object_type:
            return self.object_type
        if not isinstance(self._model, str) and issubclass(self._model, column.owner):
            return self.object_type
        return column.owner.object_type

    def to_wire(self, targets: set[tuple[str, str]], links: Mapping[Route, AssociationType]) -> dict[str, Any]:
        mappings = [self._column(name, column, targets, links) for name, column in self._columns]
        return {
            "fileName": self.upload.name,
            "fileFormat": self._format,
            "fileImportPage": {"hasHeader": True, "columnMappings": mappings},
        }

    def _column(
        self, header: str, column: Column, targets: set[tuple[str, str]], links: Mapping[Route, AssociationType]
    ) -> dict[str, Any]:
        if column is None:
            return {"columnName": header, "ignored": True}
        if isinstance(column, LinkTo):
            target = self.type_of(column.property)
            link = column.type or links[self.object_type, target]
            return {
                "columnName": header,
                "columnObjectTypeId": self.object_type,
                "toColumnObjectTypeId": target,
                "propertyName": None,
                "foreignKeyType": link.to_wire(),
            }
        object_type, name = self.type_of(column), _name(column)
        mapping: dict[str, Any] = {"columnName": header, "columnObjectTypeId": object_type, "propertyName": name}
        if name == _RECORD_ID:
            mapping |= {"propertyName": None, "columnType": "HUBSPOT_OBJECT_ID"}
        elif (object_type, name) in _IDENTIFIERS or (object_type, name) == (self.object_type, self._key):
            mapping["columnType"] = "HUBSPOT_ALTERNATE_ID"
        if (object_type, name) in targets:
            mapping["associationIdentifierColumn"] = True
        return mapping


def _name(column: Prop[Any] | str) -> str:
    return column if isinstance(column, str) else column.name


def _file_format(name: str) -> str:
    match Path(name).suffix.lower():
        case ".csv":
            return "CSV"
        case ".xlsx" | ".xls":
            return "SPREADSHEET"
        case _:
            raise ValueError(f"HubSpot imports .csv, .xlsx and .xls files, not {name!r}")


def _read_header(file: Upload, expected: Iterable[str]) -> list[str]:
    """Read the header of a CSV file, as HubSpot wants to know every column."""
    if isinstance(file.content, bytes):
        text = file.content.decode("utf-8-sig", errors="replace")
        lines = list(islice(StringIO(text, newline=""), 100))
    else:
        with file.content.open(encoding="utf-8-sig", errors="replace", newline="") as stream:
            lines = list(islice(stream, 100))
    expected = list(expected)
    headers = [next(csv.reader(lines, delimiter=delimiter), []) for delimiter in ",;\t"]
    header = max(headers, key=lambda names: (sum(name in names for name in expected), len(names)))
    if missing := [name for name in expected if name not in header]:
        raise ValueError(f"{file.name} has no column {missing[0]!r}. Its columns are: {', '.join(header)}")
    return header


class ImportOperations:
    """Builds import operations. Shared by both clients, performs no request."""

    def __init__(self, api_version: str) -> None:
        self._path = f"/crm/imports/{api_version}"
        self._associations = AssociationOperations(api_version)

    def start(self, plan: ImportPlan, links: Mapping[Route, AssociationType]) -> Operation[Import]:
        return plan.operation(self._path, links)

    def default_link(self, route: Route) -> Operation[AssociationType]:
        types = self._associations.types(*route)

        def decode(content: bytes) -> AssociationType:
            for type_ in types.decode(content):
                if type_.label is None:
                    return type_
            raise ValueError(f"{route[0]} and {route[1]} have no default link: pass a type to LinkTo")

        return Operation(types.request, decode)

    def list_page(self, after: str | None) -> Operation[Page[Import]]:
        params = {"limit": str(_IMPORTS_PAGE_SIZE)}
        if after is not None:
            params["after"] = after
        return Operation(Request(method="GET", path=self._path, params=params), _decode_imports)

    def get(self, id: str) -> Operation[Import]:
        return Operation(Request(method="GET", path=f"{self._path}/{segment(id)}"), _decode_import)

    def cancel(self, id: str) -> Operation[None]:
        return Operation(Request(method="POST", path=f"{self._path}/{segment(id)}/cancel"), discard)

    def failures_page(self, id: str, after: str | None) -> Operation[Page[ImportFailure]]:
        params = {"limit": str(_FAILURES_PAGE_SIZE), "includeErrorMessage": "true", "includeRowData": "true"}
        if after is not None:
            params["after"] = after
        return Operation(
            Request(method="GET", path=f"{self._path}/{segment(id)}/errors", params=params), _decode_failures
        )


class Imports:
    """Imports of records from files. Get it from :attr:`hubwise.Client.imports`."""

    def __init__(self, transport: SyncTransport, api_version: str) -> None:
        self._transport = transport
        self._ops = ImportOperations(api_version)

    def run(
        self,
        *files: ImportFile,
        on_update: Callable[[Import], object] | None = None,
        timeout: float | None = None,
        **options: Unpack[ImportOptions],
    ) -> Import:
        """Import one or several files, and wait for the end. Check ``ok`` on the result.

        ``on_update`` is called each time the import progresses.
        """
        return self.wait(self.start(*files, **options).id, on_update=on_update, timeout=timeout)

    def start(self, *files: ImportFile, **options: Unpack[ImportOptions]) -> Import:
        """Start an import without waiting for the end."""
        plan = ImportPlan(files, options)
        links = {route: self._transport.execute(self._ops.default_link(route)) for route in plan.routes}
        return self._transport.execute(self._ops.start(plan, links))

    def wait(
        self, id: str, *, on_update: Callable[[Import], object] | None = None, timeout: float | None = None
    ) -> Import:
        """Wait for the end of an import. Raises ``TimeoutError`` after ``timeout`` seconds, if given."""
        return poll(lambda: self.get(id), lambda job: job.finished, on_update, timeout)

    def list(self) -> Iterator[Import]:
        """Iterate over the imports made with the same app or key."""
        after: str | None = None
        while True:
            page = self._transport.execute(self._ops.list_page(after))
            yield from page.results
            after = page.after
            if after is None:
                return

    def get(self, id: str) -> Import:
        """Fetch the progress of an import."""
        return self._transport.execute(self._ops.get(id))

    def failures(self, id: str) -> Iterator[ImportFailure]:
        """Iterate over what HubSpot could not import."""
        after: str | None = None
        while True:
            page = self._transport.execute(self._ops.failures_page(id, after))
            yield from page.results
            after = page.after
            if after is None:
                return

    def cancel(self, id: str) -> None:
        """Stop an import. What is already imported stays."""
        self._transport.execute(self._ops.cancel(id))


class AsyncImports:
    """Imports of records from files. Get it from :attr:`hubwise.AsyncClient.imports`."""

    def __init__(self, transport: AsyncTransport, api_version: str) -> None:
        self._transport = transport
        self._ops = ImportOperations(api_version)

    async def run(
        self,
        *files: ImportFile,
        on_update: Callable[[Import], object] | None = None,
        timeout: float | None = None,
        **options: Unpack[ImportOptions],
    ) -> Import:
        """Import one or several files, and wait for the end. Check ``ok`` on the result.

        ``on_update`` is called each time the import progresses. It may be a coroutine function.
        """
        job = await self.start(*files, **options)
        return await self.wait(job.id, on_update=on_update, timeout=timeout)

    async def start(self, *files: ImportFile, **options: Unpack[ImportOptions]) -> Import:
        """Start an import without waiting for the end."""
        plan = ImportPlan(files, options)
        links = {route: await self._transport.execute(self._ops.default_link(route)) for route in plan.routes}
        return await self._transport.execute(self._ops.start(plan, links))

    async def wait(
        self, id: str, *, on_update: Callable[[Import], object] | None = None, timeout: float | None = None
    ) -> Import:
        """Wait for the end of an import. Raises ``TimeoutError`` after ``timeout`` seconds, if given."""
        return await apoll(lambda: self.get(id), lambda job: job.finished, on_update, timeout)

    async def list(self) -> AsyncIterator[Import]:
        """Iterate over the imports made with the same app or key."""
        after: str | None = None
        while True:
            page = await self._transport.execute(self._ops.list_page(after))
            for item in page.results:
                yield item
            after = page.after
            if after is None:
                return

    async def get(self, id: str) -> Import:
        """Fetch the progress of an import."""
        return await self._transport.execute(self._ops.get(id))

    async def failures(self, id: str) -> AsyncIterator[ImportFailure]:
        """Iterate over what HubSpot could not import."""
        after: str | None = None
        while True:
            page = await self._transport.execute(self._ops.failures_page(id, after))
            for item in page.results:
                yield item
            after = page.after
            if after is None:
                return

    async def cancel(self, id: str) -> None:
        """Stop an import. What is already imported stays."""
        await self._transport.execute(self._ops.cancel(id))
