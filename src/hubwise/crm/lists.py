"""Lists of records, which HubSpot also calls segments."""

from collections.abc import AsyncIterator, Iterable, Iterator
from typing import Any

from hubwise._core.operation import Operation, Request, decoder, segment
from hubwise._core.transport import AsyncTransport, SyncTransport
from hubwise._core.wire import Batch, ItemError, ListEnvelope, ListMember, ListSearch, ListUpdate, Page
from hubwise.crm.batch import BatchPlan, BatchResult, Chunk, arun_batches, run_batches
from hubwise.models.base import CrmObject, ObjectType, type_name
from hubwise.models.schema import RecordList

__all__ = ["AsyncLists", "Lists"]

_LIST_PAGE_SIZE = 500
_MEMBER_PAGE_SIZE = 250
_BATCH_SIZE = 1_000

_decode_list = decoder(ListEnvelope[RecordList])
_decode_lists = decoder(ListSearch[RecordList])
_decode_members = decoder(Page[ListMember])
_decode_update = decoder(ListUpdate)


def _decode_envelope(content: bytes) -> RecordList:
    return _decode_list(content).list


def _decode_change(content: bytes) -> Batch[str]:
    missing = _decode_update(content).record_ids_missing
    return Batch(errors=[ItemError(id=id, message=f"HubSpot did not find the record {id}") for id in missing])


class ListOperations:
    """Builds list operations. Shared by both clients, performs no I/O."""

    def __init__(self, api_version: str) -> None:
        self._path = f"/crm/lists/{api_version}"

    def list_page(self, object_type: ObjectType | None, offset: int) -> Operation[ListSearch[RecordList]]:
        # HubSpot's guide describes an "/all" route with a cursor, but the API does not have it.
        body: dict[str, Any] = {"count": _LIST_PAGE_SIZE, "offset": offset}
        if object_type is not None:
            body["objectTypeId"] = type_name(object_type)
        request = Request(method="POST", path=f"{self._path}/search", json=body, idempotent=True)
        return Operation(request, _decode_lists)

    def get(self, id: str) -> Operation[RecordList]:
        return Operation(Request(method="GET", path=f"{self._path}/{segment(id)}"), _decode_envelope)

    def get_by_name(self, object_type: ObjectType, name: str) -> Operation[RecordList]:
        path = f"{self._path}/object-type-id/{segment(type_name(object_type))}/name/{segment(name)}"
        return Operation(Request(method="GET", path=path), _decode_envelope)

    def members_page(self, id: str, after: str | None) -> Operation[Page[ListMember]]:
        params = {"limit": str(_MEMBER_PAGE_SIZE)}
        if after is not None:
            params["after"] = after
        return Operation(Request(method="GET", path=self._members(id), params=params), _decode_members)

    def add_members(self, id: str, records: Iterable[CrmObject | str]) -> Iterable[BatchPlan[str, str, str]]:
        return self._change(f"{self._members(id)}/add", records)

    def remove_members(self, id: str, records: Iterable[CrmObject | str]) -> Iterable[BatchPlan[str, str, str]]:
        return self._change(f"{self._members(id)}/remove", records)

    def _change(self, path: str, records: Iterable[CrmObject | str]) -> Iterable[BatchPlan[str, str, str]]:
        def build(group: tuple[str, ...]) -> Chunk[str, str, str]:
            def succeeded(batch: Batch[str]) -> list[str]:
                missing = {error.id for error in batch.errors}
                return [id for id in group if id not in missing]

            return Chunk(
                inputs=group,
                operation=Operation(Request(method="PUT", path=path, json=group), _decode_change),
                succeeded=succeeded,
                locate=lambda error: [id for id in group if id == error.id],
            )

        ids = dict.fromkeys(record if isinstance(record, str) else record.ref.id for record in records)
        return [BatchPlan(inputs=ids, size=_BATCH_SIZE, build=build)]

    def _members(self, id: str) -> str:
        return f"{self._path}/{segment(id)}/memberships"


class Lists:
    """Lists of records, or segments. Get it from :attr:`hubwise.Client.lists`."""

    def __init__(self, transport: SyncTransport, api_version: str) -> None:
        self._transport = transport
        self._ops = ListOperations(api_version)

    def list(self, *, object_type: ObjectType | None = None) -> Iterator[RecordList]:
        """Iterate over the lists of the account, or over those of one object type.

        A new list takes a few seconds to appear.
        """
        offset: int | None = 0
        while offset is not None:
            page = self._transport.execute(self._ops.list_page(object_type, offset))
            yield from page.lists
            offset = page.next_offset

    def get(self, id: str) -> RecordList:
        """Fetch a list by ID. A deleted list is still returned, with ``deleted_at`` set."""
        return self._transport.execute(self._ops.get(id))

    def get_by_name(self, object_type: ObjectType, name: str) -> RecordList:
        """Fetch a list by name. Unlike its ID, the name can be the same in several accounts."""
        return self._transport.execute(self._ops.get_by_name(object_type, name))

    def members(self, id: str) -> Iterator[str]:
        """Iterate over the IDs of the records in a list. Pass them to ``get_many`` to fetch the records."""
        after: str | None = None
        while True:
            page = self._transport.execute(self._ops.members_page(id, after))
            for member in page.results:
                yield member.record_id
            after = page.after
            if after is None:
                return

    def add_members(self, id: str, records: Iterable[CrmObject | str]) -> BatchResult[str, str]:
        """Add records, or their IDs, to a list that is not dynamic. They must be of the type of the list."""
        return run_batches(self._transport, self._ops.add_members(id, records))

    def remove_members(self, id: str, records: Iterable[CrmObject | str]) -> BatchResult[str, str]:
        """Remove records, or their IDs, from a list that is not dynamic. The records are not deleted."""
        return run_batches(self._transport, self._ops.remove_members(id, records))


class AsyncLists:
    """Lists of records, or segments. Get it from :attr:`hubwise.AsyncClient.lists`."""

    def __init__(self, transport: AsyncTransport, api_version: str, max_concurrency: int) -> None:
        self._transport = transport
        self._ops = ListOperations(api_version)
        self._max_concurrency = max_concurrency

    async def list(self, *, object_type: ObjectType | None = None) -> AsyncIterator[RecordList]:
        """Iterate over the lists of the account, or over those of one object type.

        A new list takes a few seconds to appear.
        """
        offset: int | None = 0
        while offset is not None:
            page = await self._transport.execute(self._ops.list_page(object_type, offset))
            for item in page.lists:
                yield item
            offset = page.next_offset

    async def get(self, id: str) -> RecordList:
        """Fetch a list by ID. A deleted list is still returned, with ``deleted_at`` set."""
        return await self._transport.execute(self._ops.get(id))

    async def get_by_name(self, object_type: ObjectType, name: str) -> RecordList:
        """Fetch a list by name. Unlike its ID, the name can be the same in several accounts."""
        return await self._transport.execute(self._ops.get_by_name(object_type, name))

    async def members(self, id: str) -> AsyncIterator[str]:
        """Iterate over the IDs of the records in a list. Pass them to ``get_many`` to fetch the records."""
        after: str | None = None
        while True:
            page = await self._transport.execute(self._ops.members_page(id, after))
            for member in page.results:
                yield member.record_id
            after = page.after
            if after is None:
                return

    async def add_members(self, id: str, records: Iterable[CrmObject | str]) -> BatchResult[str, str]:
        """Add records, or their IDs, to a list that is not dynamic. They must be of the type of the list."""
        return await arun_batches(self._transport, self._ops.add_members(id, records), self._max_concurrency)

    async def remove_members(self, id: str, records: Iterable[CrmObject | str]) -> BatchResult[str, str]:
        """Remove records, or their IDs, from a list that is not dynamic. The records are not deleted."""
        return await arun_batches(self._transport, self._ops.remove_members(id, records), self._max_concurrency)
