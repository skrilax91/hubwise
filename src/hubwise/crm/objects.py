"""Reading and writing CRM records."""

from collections.abc import AsyncIterator, Iterable, Iterator, Mapping, Sequence
from itertools import chain
from types import MappingProxyType
from typing import Any, overload
from uuid import uuid4

from hubwise._core.operation import Operation, Request, decoder, discard, segment
from hubwise._core.transport import AsyncTransport, SyncTransport
from hubwise._core.wire import Batch, ItemError, Page, Record
from hubwise.crm.associations import DefaultLinkTypes, Link
from hubwise.crm.batch import BatchPlan, BatchResult, Chunk, arun_batches, rejected, run_batches
from hubwise.crm.search import MAX_PAGE_SIZE, SearchCursor, SearchPlan
from hubwise.errors import APIError
from hubwise.models.base import CrmObject, ObjectRef, Prop, PropertyVersion, encode_changes, property_names
from hubwise.models.filters import Filter, Sort

__all__ = ["AsyncObjects", "Objects"]

type Key = Prop[Any] | str
type History[T] = tuple[PropertyVersion[T], ...]

_BATCH_SIZE = 100
_LIST_PAGE_SIZE = 100
_HISTORY_BATCH_SIZE = 50
_NO_LINKS: Mapping[Any, Sequence[Link]] = MappingProxyType({})

_decode_record = decoder(Record)
_decode_page = decoder(Page[Record])
_decode_batch = decoder(Batch[Record])


def _decode_empty_batch(content: bytes) -> Batch[Record]:
    return _decode_batch(content) if content else Batch()


class ObjectOperations[M: CrmObject]:
    """Builds the operations of one object type. Shared by both clients, performs no I/O."""

    def __init__(
        self, model: type[M], api_version: str, properties: Iterable[Key] | None, link_types: DefaultLinkTypes
    ) -> None:
        if not model.object_type:
            raise TypeError(f"{model.__name__} must declare an object_type")
        self.model = model
        self._link_types = link_types
        self._path = f"/crm/objects/{api_version}/{segment(model.object_type)}"
        self._properties = model.property_names() if properties is None else property_names(properties)

    def get(self, id: str, key: Key | None, archived: bool) -> Operation[M]:
        _check_key(key, archived)
        params = {"properties": ",".join(self._properties), **_archived(archived)}
        if key is not None:
            params["idProperty"] = _key_name(key)
        return Operation(Request(method="GET", path=self._record_path(id), params=params), self._decode)

    def list_page(self, after: str | None, limit: int, archived: bool) -> Operation[Page[Record]]:
        params = {"properties": ",".join(self._properties), "limit": str(limit), **_archived(archived)}
        if after is not None:
            params["after"] = after
        return Operation(Request(method="GET", path=self._path, params=params), _decode_page)

    def search_page(self, plan: SearchPlan, cursor: SearchCursor, limit: int) -> Operation[Page[Record]]:
        request = Request(
            method="POST",
            path=f"{self._path}/search",
            json=plan.body(cursor, limit),
            bucket="search",
            idempotent=True,
        )
        return Operation(request, _decode_page)

    def plan(self, filters: Sequence[Filter], query: str | None, sort: Sort | None) -> SearchPlan:
        return SearchPlan.build(filters, properties=self._properties, query=query, sort=sort)

    def missing_types(self, links: Iterable[Link]) -> Iterable[Operation[None]]:
        return self._link_types.missing(self.model.object_type, links)

    def create(self, obj: M, links: Sequence[Link]) -> Operation[M]:
        _require_new(obj)
        sent = obj.changes
        body = {"properties": encode_changes(sent), "associations": self._links(links)}
        request = Request(method="POST", path=self._path, json=body)
        return Operation(request, _absorber(obj, sent))

    def update(self, obj: M) -> Operation[M]:
        sent = obj.changes
        request = Request(method="PATCH", path=self._record_path(obj.ref.id), json={"properties": encode_changes(sent)})
        return Operation(request, _absorber(obj, sent))

    def archive(self, target: M | str) -> Operation[None]:
        return Operation(Request(method="DELETE", path=self._record_path(_id(target))), discard)

    def merge(self, duplicate: M | str, into: M | str) -> Operation[ObjectRef]:
        body = {"primaryObjectId": _id(into), "objectIdToMerge": _id(duplicate)}

        def decode(content: bytes) -> ObjectRef:
            # The other values are not reliable yet: the email can be that of the duplicate.
            return ObjectRef(self.model.object_type, _decode_record(content).id)

        return Operation(Request(method="POST", path=f"{self._path}/merge", json=body), decode)

    def get_many(self, ids: Iterable[str], key: Key | None, archived: bool) -> Iterable[BatchPlan[Record, M, str]]:
        _check_key(key, archived)

        def build(group: tuple[str, ...]) -> Chunk[Record, M, str]:
            body: dict[str, Any] = {
                "inputs": [{"id": id} for id in group],
                "properties": list(self._properties),
                "propertiesWithHistory": [],
            }
            if key is not None:
                body["idProperty"] = _key_name(key)
            return Chunk(
                inputs=group,
                operation=self._batch("read", body, idempotent=True, params=_archived(archived)),
                succeeded=lambda batch: map(self.model._from_record, batch.results),
                locate=_by_id(group),
            )

        return [BatchPlan(inputs=dict.fromkeys(ids), size=_BATCH_SIZE, build=build)]

    def history(self, target: M | str, prop: Key) -> Operation[History[Any]]:
        params = {"properties": _key_name(prop), "propertiesWithHistory": _key_name(prop)}
        request = Request(method="GET", path=self._record_path(_id(target)), params=params)
        return Operation(request, lambda content: self._versions(_decode_record(content), prop))

    def history_many(
        self, targets: Iterable[M | str], prop: Key
    ) -> Iterable[BatchPlan[Record, tuple[str, History[Any]], str]]:
        names = [_key_name(prop)]

        def build(group: tuple[str, ...]) -> Chunk[Record, tuple[str, History[Any]], str]:
            body = {"inputs": [{"id": id} for id in group], "properties": names, "propertiesWithHistory": names}
            return Chunk(
                inputs=group,
                operation=self._batch("read", body, idempotent=True),
                succeeded=lambda batch: [(record.id, self._versions(record, prop)) for record in batch.results],
                locate=_by_id(group),
            )

        return [BatchPlan(inputs=dict.fromkeys(map(_id, targets)), size=_HISTORY_BATCH_SIZE, build=build)]

    def _versions(self, record: Record, prop: Key) -> History[Any]:
        def read(raw: str | None) -> Any:
            return (raw or None) if isinstance(prop, str) else prop._decode(raw, self.model)

        return tuple(
            PropertyVersion(
                raw=version.value,
                changed_at=version.timestamp,
                source=version.source_type,
                source_id=version.source_id,
                source_label=version.source_label,
                user_id=None if version.updated_by_user_id is None else int(version.updated_by_user_id),
                _read=read,
            )
            for version in record.properties_with_history.get(_key_name(prop), ())
        )

    def create_many(self, objects: Sequence[M], links: Mapping[M, Sequence[Link]]) -> Iterable[BatchPlan[Record, M, M]]:
        for obj in objects:
            _require_new(obj)
        if strangers := links.keys() - set(objects):
            raise ValueError(f"links has objects that are not to be created: {strangers}")
        return self._write_many(
            "create", objects, lambda obj: {"associations": self._links(links.get(obj, ()))}, idempotent=False
        )

    def update_many(self, objects: Iterable[M]) -> Iterable[BatchPlan[Record, M, M]]:
        items = list(objects)
        bodies = {id(obj): {"id": obj.ref.id} for obj in items}
        return self._write_many("update", items, lambda obj: bodies[id(obj)], idempotent=True)

    def upsert_many(self, objects: Iterable[M], key: Key) -> Iterable[BatchPlan[Record, M, M]]:
        name = _key_name(key)
        items = list(objects)
        for obj in items:
            if not obj[name]:
                raise ValueError(f"{obj!r} has no value for the key {name!r}")
        return self._write_many("upsert", items, lambda obj: {"id": obj[name], "idProperty": name}, idempotent=True)

    def archive_many(self, targets: Iterable[M | str]) -> Iterable[BatchPlan[Record, str, str]]:
        def build(group: tuple[str, ...]) -> Chunk[Record, str, str]:
            locate = _by_id(group)
            return Chunk(
                inputs=group,
                operation=self._batch("archive", {"inputs": [{"id": id} for id in group]}, idempotent=True),
                succeeded=lambda batch: _without_failed(group, batch, locate),
                locate=locate,
            )

        return [BatchPlan(inputs=dict.fromkeys(map(_id, targets)), size=_BATCH_SIZE, build=build)]

    def _write_many(
        self, action: str, objects: Iterable[M], identify: Any, *, idempotent: bool
    ) -> Iterable[BatchPlan[Record, M, M]]:
        def build(group: tuple[M, ...]) -> Chunk[Record, M, M]:
            # HubSpot only reports errors per input when each one carries a unique trace ID.
            pending = {uuid4().hex: (obj, obj.changes) for obj in group}
            inputs = [
                {**identify(obj), "properties": encode_changes(sent), "objectWriteTraceId": trace_id}
                for trace_id, (obj, sent) in pending.items()
            ]
            tracker = _WriteTracker(self.model, pending)
            return Chunk(
                inputs=group,
                operation=self._batch(action, {"inputs": inputs}, idempotent=idempotent),
                succeeded=tracker.succeeded,
                locate=tracker.locate,
                input_of=lambda obj: obj,
            )

        # Sending a creation twice could make duplicates.
        return [BatchPlan(inputs=objects, size=_BATCH_SIZE, build=build, splittable=idempotent)]

    def _batch(
        self, action: str, body: dict[str, Any], *, idempotent: bool, params: Mapping[str, str] | None = None
    ) -> Operation[Batch[Record]]:
        request = Request(
            method="POST", path=f"{self._path}/batch/{action}", params=params, json=body, idempotent=idempotent
        )
        return Operation(request, _decode_empty_batch)

    def _links(self, links: Sequence[Link]) -> list[dict[str, Any]]:
        return self._link_types.to_wire(self.model.object_type, links)

    def _record_path(self, id: str) -> str:
        return f"{self._path}/{segment(id)}"

    def _decode(self, content: bytes) -> M:
        return self.model._from_record(_decode_record(content))


class _WriteTracker[M: CrmObject]:
    """Links the records and errors of a batch response to the objects that were sent."""

    def __init__(self, model: type[M], pending: Mapping[str, tuple[M, Mapping[str, str | None]]]) -> None:
        self._model = model
        self._by_trace = pending
        self._by_id = {obj.id: (obj, sent) for obj, sent in pending.values() if obj.id is not None}

    def succeeded(self, batch: Batch[Record]) -> Iterator[M]:
        for record in batch.results:
            match = self._by_trace.get(record.object_write_trace_id or "") or self._by_id.get(record.id)
            if match is None:
                yield self._model._from_record(record)
            else:
                obj, sent = match
                obj._absorb(record, sent)
                yield obj

    def locate(self, error: ItemError) -> Iterator[M]:
        for trace_id in _strings(error.context.get("objectWriteTraceId")):
            if trace_id in self._by_trace:
                yield self._by_trace[trace_id][0]
                return
        for id in _error_ids(error):
            if id in self._by_id:
                yield self._by_id[id][0]


class Objects[M: CrmObject]:
    """Records of one type. Get it from :meth:`hubwise.Client.objects`."""

    def __init__(
        self,
        transport: SyncTransport,
        model: type[M],
        api_version: str,
        properties: Iterable[Key] | None,
        link_types: DefaultLinkTypes,
    ) -> None:
        self._transport = transport
        self._ops = ObjectOperations(model, api_version, properties, link_types)

    def get(self, id: str, *, key: Key | None = None, archived: bool = False) -> M:
        """Fetch a record by ID, or by the value of a unique property given as ``key``.

        With ``archived``, records in the recycle bin are found too, by ID only.
        """
        return self._transport.execute(self._ops.get(id, key, archived))

    def list(self, *, limit: int | None = None, archived: bool = False) -> Iterator[M]:
        """Iterate over all records, fetching pages as needed.

        With ``archived``, iterate over the records in the recycle bin instead.
        """
        after: str | None = None
        remaining = _remaining(limit)
        while remaining:
            page = self._transport.execute(self._ops.list_page(after, int(min(remaining, _LIST_PAGE_SIZE)), archived))
            yield from map(self._ops.model._from_record, page.results)
            remaining -= len(page.results)
            after = page.after
            if after is None:
                return

    def search(
        self, *filters: Filter, query: str | None = None, sort: Sort | None = None, limit: int | None = None
    ) -> Iterator[M]:
        """Iterate over the records matching every filter.

        Leave ``sort`` empty to go past 10,000 results and to safely modify records while iterating.
        """
        return self._search(self._ops.plan(filters, query, sort), limit)

    def _search(self, plan: SearchPlan, limit: int | None) -> Iterator[M]:
        cursor: SearchCursor | None = SearchCursor()
        remaining = _remaining(limit)
        while cursor and remaining:
            page = self._transport.execute(self._ops.search_page(plan, cursor, int(min(remaining, MAX_PAGE_SIZE))))
            yield from map(self._ops.model._from_record, page.results)
            remaining -= len(page.results)
            cursor = plan.advance(page) if remaining else None

    def count(self, *filters: Filter, query: str | None = None) -> int:
        """Count the records matching every filter, without fetching them."""
        plan = self._ops.plan(filters, query, None)
        return self._transport.execute(self._ops.search_page(plan, SearchCursor(), 1)).total or 0

    def create(self, obj: M, *, links: Sequence[Link] = ()) -> M:
        """Create a record. ``obj`` receives its ID and is returned.

        ``links`` are records to associate with it, all in the same request: nothing is created if one is
        invalid. Give an :class:`hubwise.Association` to choose the types of a link.
        """
        self._learn_types(links)
        return self._transport.execute(self._ops.create(obj, links))

    def update(self, obj: M) -> M:
        """Send the changes of ``obj``, and only them. Does nothing when there are none."""
        operation = self._ops.update(obj)
        return self._transport.execute(operation) if obj.changes else obj

    def archive(self, target: M | str) -> None:
        """Move a record to the recycle bin."""
        self._transport.execute(self._ops.archive(target))

    def merge(self, duplicate: M | str, *, into: M | str) -> ObjectRef:
        """Merge ``duplicate`` into another record. This cannot be undone.

        Return a reference to the result, whose ID can differ from both. HubSpot keeps the values of
        ``into``, completed by those of ``duplicate``.
        """
        return self._transport.execute(self._ops.merge(duplicate, into))

    def get_many(self, ids: Iterable[str], *, key: Key | None = None, archived: bool = False) -> BatchResult[M, str]:
        """Fetch records by ID, or by the value of a unique property given as ``key``.

        With ``archived``, records in the recycle bin are found too, by ID only.
        """
        return run_batches(self._transport, self._ops.get_many(ids, key, archived))

    @overload
    def history[T](self, target: M | str, prop: Prop[T]) -> History[T]: ...
    @overload
    def history(self, target: M | str, prop: str) -> History[str]: ...
    def history(self, target: M | str, prop: Key) -> History[Any]:
        """Fetch every value that a property of a record had, latest first."""
        return self._transport.execute(self._ops.history(target, prop))

    @overload
    def history_many[T](
        self, targets: Iterable[M | str], prop: Prop[T]
    ) -> BatchResult[tuple[str, History[T]], str]: ...
    @overload
    def history_many(self, targets: Iterable[M | str], prop: str) -> BatchResult[tuple[str, History[str]], str]: ...
    def history_many(self, targets: Iterable[M | str], prop: Key) -> BatchResult[tuple[str, History[Any]], str]:
        """Fetch every value that a property of each record had, in batches.

        ``succeeded`` holds pairs of a record ID and its history, latest value first.
        """
        return run_batches(self._transport, self._ops.history_many(targets, prop))

    def create_many(self, objects: Iterable[M], *, links: Mapping[M, Sequence[Link]] = _NO_LINKS) -> BatchResult[M, M]:
        """Create records in batches.

        ``links`` gives the records to associate with each object, as in ``create``.
        """
        items = list(objects)
        plans = self._ops.create_many(items, links)
        try:
            self._learn_types(chain.from_iterable(links.values()))
        except APIError as error:
            return rejected(items, error)
        return run_batches(self._transport, plans)

    def update_many(self, objects: Iterable[M]) -> BatchResult[M, M]:
        """Send the changes of each object in batches. Unchanged objects are skipped."""
        changed, unchanged = _split_changed(objects)
        result = run_batches(self._transport, self._ops.update_many(changed))
        result.succeeded.extend(unchanged)
        return result

    def upsert_many(self, objects: Iterable[M], *, key: Key) -> BatchResult[M, M]:
        """Create or update records, matched on the unique property ``key``."""
        return run_batches(self._transport, self._ops.upsert_many(objects, key))

    def archive_many(self, targets: Iterable[M | str]) -> BatchResult[str, str]:
        """Move records to the recycle bin in batches."""
        return run_batches(self._transport, self._ops.archive_many(targets))

    def _learn_types(self, links: Iterable[Link]) -> None:
        for operation in self._ops.missing_types(links):
            self._transport.execute(operation)


class AsyncObjects[M: CrmObject]:
    """Records of one type. Get it from :meth:`hubwise.AsyncClient.objects`."""

    def __init__(
        self,
        transport: AsyncTransport,
        model: type[M],
        api_version: str,
        properties: Iterable[Key] | None,
        link_types: DefaultLinkTypes,
        max_concurrency: int,
    ) -> None:
        self._transport = transport
        self._ops = ObjectOperations(model, api_version, properties, link_types)
        self._max_concurrency = max_concurrency

    async def get(self, id: str, *, key: Key | None = None, archived: bool = False) -> M:
        """Fetch a record by ID, or by the value of a unique property given as ``key``.

        With ``archived``, records in the recycle bin are found too, by ID only.
        """
        return await self._transport.execute(self._ops.get(id, key, archived))

    async def list(self, *, limit: int | None = None, archived: bool = False) -> AsyncIterator[M]:
        """Iterate over all records, fetching pages as needed.

        With ``archived``, iterate over the records in the recycle bin instead.
        """
        after: str | None = None
        remaining = _remaining(limit)
        while remaining:
            page = await self._transport.execute(
                self._ops.list_page(after, int(min(remaining, _LIST_PAGE_SIZE)), archived)
            )
            for record in page.results:
                yield self._ops.model._from_record(record)
            remaining -= len(page.results)
            after = page.after
            if after is None:
                return

    def search(
        self, *filters: Filter, query: str | None = None, sort: Sort | None = None, limit: int | None = None
    ) -> AsyncIterator[M]:
        """Iterate over the records matching every filter.

        Leave ``sort`` empty to go past 10,000 results and to safely modify records while iterating.
        """
        return self._search(self._ops.plan(filters, query, sort), limit)

    async def _search(self, plan: SearchPlan, limit: int | None) -> AsyncIterator[M]:
        cursor: SearchCursor | None = SearchCursor()
        remaining = _remaining(limit)
        while cursor and remaining:
            page = await self._transport.execute(
                self._ops.search_page(plan, cursor, int(min(remaining, MAX_PAGE_SIZE)))
            )
            for record in page.results:
                yield self._ops.model._from_record(record)
            remaining -= len(page.results)
            cursor = plan.advance(page) if remaining else None

    async def count(self, *filters: Filter, query: str | None = None) -> int:
        """Count the records matching every filter, without fetching them."""
        plan = self._ops.plan(filters, query, None)
        return (await self._transport.execute(self._ops.search_page(plan, SearchCursor(), 1))).total or 0

    async def create(self, obj: M, *, links: Sequence[Link] = ()) -> M:
        """Create a record. ``obj`` receives its ID and is returned.

        ``links`` are records to associate with it, all in the same request: nothing is created if one is
        invalid. Give an :class:`hubwise.Association` to choose the types of a link.
        """
        await self._learn_types(links)
        return await self._transport.execute(self._ops.create(obj, links))

    async def update(self, obj: M) -> M:
        """Send the changes of ``obj``, and only them. Does nothing when there are none."""
        operation = self._ops.update(obj)
        return await self._transport.execute(operation) if obj.changes else obj

    async def archive(self, target: M | str) -> None:
        """Move a record to the recycle bin."""
        await self._transport.execute(self._ops.archive(target))

    async def merge(self, duplicate: M | str, *, into: M | str) -> ObjectRef:
        """Merge ``duplicate`` into another record. This cannot be undone.

        Return a reference to the result, whose ID can differ from both. HubSpot keeps the values of
        ``into``, completed by those of ``duplicate``.
        """
        return await self._transport.execute(self._ops.merge(duplicate, into))

    async def get_many(
        self, ids: Iterable[str], *, key: Key | None = None, archived: bool = False
    ) -> BatchResult[M, str]:
        """Fetch records by ID, or by the value of a unique property given as ``key``.

        With ``archived``, records in the recycle bin are found too, by ID only.
        """
        return await arun_batches(self._transport, self._ops.get_many(ids, key, archived), self._max_concurrency)

    @overload
    async def history[T](self, target: M | str, prop: Prop[T]) -> History[T]: ...
    @overload
    async def history(self, target: M | str, prop: str) -> History[str]: ...
    async def history(self, target: M | str, prop: Key) -> History[Any]:
        """Fetch every value that a property of a record had, latest first."""
        return await self._transport.execute(self._ops.history(target, prop))

    @overload
    async def history_many[T](
        self, targets: Iterable[M | str], prop: Prop[T]
    ) -> BatchResult[tuple[str, History[T]], str]: ...
    @overload
    async def history_many(
        self, targets: Iterable[M | str], prop: str
    ) -> BatchResult[tuple[str, History[str]], str]: ...
    async def history_many(self, targets: Iterable[M | str], prop: Key) -> BatchResult[tuple[str, History[Any]], str]:
        """Fetch every value that a property of each record had, in concurrent batches.

        ``succeeded`` holds pairs of a record ID and its history, latest value first.
        """
        return await arun_batches(self._transport, self._ops.history_many(targets, prop), self._max_concurrency)

    async def create_many(
        self, objects: Iterable[M], *, links: Mapping[M, Sequence[Link]] = _NO_LINKS
    ) -> BatchResult[M, M]:
        """Create records in concurrent batches.

        ``links`` gives the records to associate with each object, as in ``create``.
        """
        items = list(objects)
        plans = self._ops.create_many(items, links)
        try:
            await self._learn_types(chain.from_iterable(links.values()))
        except APIError as error:
            return rejected(items, error)
        return await arun_batches(self._transport, plans, self._max_concurrency)

    async def update_many(self, objects: Iterable[M]) -> BatchResult[M, M]:
        """Send the changes of each object in concurrent batches. Unchanged objects are skipped."""
        changed, unchanged = _split_changed(objects)
        result = await arun_batches(self._transport, self._ops.update_many(changed), self._max_concurrency)
        result.succeeded.extend(unchanged)
        return result

    async def upsert_many(self, objects: Iterable[M], *, key: Key) -> BatchResult[M, M]:
        """Create or update records, matched on the unique property ``key``."""
        return await arun_batches(self._transport, self._ops.upsert_many(objects, key), self._max_concurrency)

    async def archive_many(self, targets: Iterable[M | str]) -> BatchResult[str, str]:
        """Move records to the recycle bin in concurrent batches."""
        return await arun_batches(self._transport, self._ops.archive_many(targets), self._max_concurrency)

    async def _learn_types(self, links: Iterable[Link]) -> None:
        for operation in self._ops.missing_types(links):
            await self._transport.execute(operation)


def _absorber[M: CrmObject](obj: M, sent: Mapping[str, str | None]) -> Any:
    def decode(content: bytes) -> M:
        obj._absorb(_decode_record(content), sent)
        return obj

    return decode


def _remaining(limit: int | None) -> float:
    if limit is None:
        return float("inf")
    if limit < 0:
        raise ValueError("limit must be positive")
    return limit


def _archived(archived: bool) -> dict[str, str]:
    return {"archived": "true"} if archived else {}


def _check_key(key: Key | None, archived: bool) -> None:
    if archived and key is not None:
        # Several archived records may have had the same value.
        raise ValueError("HubSpot only finds archived records by ID: do not use key and archived together")


def _key_name(key: Key) -> str:
    return key if isinstance(key, str) else key.name


def _id(target: CrmObject | str) -> str:
    return target if isinstance(target, str) else target.ref.id


def _require_new(obj: CrmObject) -> None:
    if obj.id is not None:
        raise ValueError(f"{obj!r} already has an id: use update instead of create")


def _split_changed[M: CrmObject](objects: Iterable[M]) -> tuple[list[M], list[M]]:
    changed: list[M] = []
    unchanged: list[M] = []
    for obj in objects:
        (changed if obj.changes else unchanged).append(obj)
    return changed, unchanged


def _strings(value: Any) -> list[str]:
    if isinstance(value, list):
        return [str(item) for item in value]
    return [] if value is None else [str(value)]


def _error_ids(error: ItemError) -> list[str]:
    return [*_strings(error.context.get("ids")), *_strings(error.context.get("id")), *_strings(error.id)]


def _by_id(group: Sequence[str]) -> Any:
    known = frozenset(group)

    def locate(error: ItemError) -> list[str]:
        return [id for id in dict.fromkeys(_error_ids(error)) if id in known]

    return locate


def _without_failed(group: Sequence[str], batch: Batch[Record], locate: Any) -> list[str]:
    failed = {id for error in batch.errors for id in locate(error)}
    return [id for id in group if id not in failed]
