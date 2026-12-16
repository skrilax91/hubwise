"""Links between CRM records."""

from collections import defaultdict
from collections.abc import AsyncIterator, Iterable, Iterator, Sequence
from dataclasses import dataclass
from itertools import batched
from typing import Any

from hubwise._core.operation import Operation, Request, decoder, discard, segment
from hubwise._core.transport import AsyncTransport, SyncTransport
from hubwise._core.wire import AssociatedObject, AssociationSpec, Batch, ItemError, Page
from hubwise.crm.batch import BatchResult, Chunk, arun_chunks, run_chunks
from hubwise.models.base import CrmObject, ObjectRef, ObjectType, type_name

__all__ = ["Association", "AssociationType", "Associations", "AsyncAssociations"]

type Target = CrmObject | ObjectRef
type Pair = tuple[Target, Target]

_PAGE_SIZE = 500
_LABELED_BATCH_SIZE = 2_000
# HubSpot documents no maximum for unlabeled batches, so stay at the usual size of its batch endpoints.
_DEFAULT_BATCH_SIZE = 100


@dataclass(frozen=True, slots=True)
class AssociationType:
    """The nature of a link. ``category`` is ``USER_DEFINED`` for labels created in HubSpot."""

    type_id: int
    category: str = "HUBSPOT_DEFINED"
    label: str | None = None

    def to_wire(self) -> dict[str, Any]:
        return {"associationCategory": self.category, "associationTypeId": self.type_id}


@dataclass(frozen=True, slots=True)
class Association:
    """A linked record and every type of link to it."""

    to: ObjectRef
    types: tuple[AssociationType, ...]


_decode_page = decoder(Page[AssociatedObject])
_decode_labels = decoder(Page[AssociationSpec])
_decode_batch = decoder(Batch[dict[str, Any]])


class AssociationOperations:
    """Builds association operations. Shared by both clients, performs no I/O."""

    def __init__(self, api_version: str) -> None:
        self._objects = f"/crm/objects/{api_version}"
        self._associations = f"/crm/associations/{api_version}"

    def list_page(self, source: Target, to: ObjectType, after: str | None) -> Operation[Page[AssociatedObject]]:
        params = {"limit": str(_PAGE_SIZE)}
        if after is not None:
            params["after"] = after
        path = f"{self._objects}/{_ref_path(source)}/associations/{segment(type_name(to))}"
        return Operation(Request(method="GET", path=path, params=params, bucket="associations"), _decode_page)

    def create(self, source: Target, target: Target, types: Sequence[AssociationType]) -> Operation[None]:
        base = f"{self._objects}/{_ref_path(source)}/associations"
        path = f"{base}/{_ref_path(target)}" if types else f"{base}/default/{_ref_path(target)}"
        body = [type_.to_wire() for type_ in types] or None
        return Operation(Request(method="PUT", path=path, json=body, bucket="associations"), discard)

    def delete(self, source: Target, target: Target) -> Operation[None]:
        path = f"{self._objects}/{_ref_path(source)}/associations/{_ref_path(target)}"
        return Operation(Request(method="DELETE", path=path, bucket="associations"), discard)

    def types(self, source: ObjectType, to: ObjectType) -> Operation[list[AssociationType]]:
        path = f"{self._associations}/{segment(type_name(source))}/{segment(type_name(to))}/labels"

        def decode(content: bytes) -> list[AssociationType]:
            return [_association_type(spec) for spec in _decode_labels(content).results]

        return Operation(Request(method="GET", path=path, bucket="associations"), decode)

    def create_many(
        self, pairs: Iterable[Pair], types: Sequence[AssociationType]
    ) -> Iterator[Chunk[dict[str, Any], Pair, Pair]]:
        routes: defaultdict[tuple[str, str], list[Pair]] = defaultdict(list)
        for source, target in pairs:
            routes[_ref(source).object_type, _ref(target).object_type].append((source, target))
        size = _LABELED_BATCH_SIZE if types else _DEFAULT_BATCH_SIZE
        action = "create" if types else "associate/default"
        wire_types = {"types": [type_.to_wire() for type_ in types]} if types else {}

        def build(group: tuple[Pair, ...]) -> Chunk[dict[str, Any], Pair, Pair]:
            source_type, target_type = (_ref(target).object_type for target in group[0])
            path = f"{self._associations}/{segment(source_type)}/{segment(target_type)}/batch/{action}"
            by_ids = {(_ref(source).id, _ref(target).id): (source, target) for source, target in group}
            inputs = [{"from": {"id": source}, "to": {"id": target}, **wire_types} for source, target in by_ids]
            request = Request(method="POST", path=path, json={"inputs": inputs}, bucket="associations", idempotent=True)
            tracker = _PairTracker(by_ids)
            return Chunk(
                inputs=group,
                operation=Operation(request, _decode_batch),
                succeeded=tracker.succeeded,
                locate=tracker.locate,
                rebuild=build,
            )

        for route in routes.values():
            yield from map(build, batched(route, size, strict=False))


class _PairTracker:
    """Links the results and errors of a batch response to the pairs that were sent."""

    def __init__(self, pairs: dict[tuple[str, str], Pair]) -> None:
        self._pairs = pairs
        self._unaccounted: list[Pair] = []

    def succeeded(self, batch: Batch[dict[str, Any]]) -> list[Pair]:
        # The same link comes back once per direction or type, hence the deduplication.
        found = dict.fromkeys(_result_ids(result) for result in batch.results)
        if len(batch.errors) == 1:
            self._unaccounted = [pair for ids, pair in self._pairs.items() if ids not in found]
        return [self._pairs[ids] for ids in found if ids in self._pairs]

    def locate(self, error: ItemError) -> list[Pair]:
        sources = _as_strings(error.context.get("fromObjectId"))
        targets = _as_strings(error.context.get("toObjectId"))
        located = [self._pairs[ids] for ids in zip(sources, targets, strict=False) if ids in self._pairs]
        # HubSpot often omits the IDs. A lone error can only be about the pairs that did not succeed.
        return located or self._unaccounted


class Associations:
    """Links between records. Get it from :attr:`hubwise.Client.associations`."""

    def __init__(self, transport: SyncTransport, api_version: str) -> None:
        self._transport = transport
        self._ops = AssociationOperations(api_version)

    def list(self, source: Target, to: ObjectType) -> Iterator[Association]:
        """Iterate over the records of type ``to`` linked to ``source``."""
        after: str | None = None
        while True:
            page = self._transport.execute(self._ops.list_page(source, to, after))
            yield from (_association(item, to) for item in page.results)
            after = page.after
            if after is None:
                return

    def create(self, source: Target, target: Target, *, types: Sequence[AssociationType] = ()) -> None:
        """Link two records, with the default link type unless ``types`` is given."""
        self._transport.execute(self._ops.create(source, target, types))

    def delete(self, source: Target, target: Target) -> None:
        """Remove every link between two records."""
        self._transport.execute(self._ops.delete(source, target))

    def create_many(self, pairs: Iterable[Pair], *, types: Sequence[AssociationType] = ()) -> BatchResult[Pair, Pair]:
        """Link many pairs of records in batches. Object types can be mixed."""
        return run_chunks(self._transport, self._ops.create_many(pairs, types))

    def types(self, source: ObjectType, to: ObjectType) -> Sequence[AssociationType]:
        """List the link types available between two object types."""
        return self._transport.execute(self._ops.types(source, to))


class AsyncAssociations:
    """Links between records. Get it from :attr:`hubwise.AsyncClient.associations`."""

    def __init__(self, transport: AsyncTransport, api_version: str, max_concurrency: int) -> None:
        self._transport = transport
        self._ops = AssociationOperations(api_version)
        self._max_concurrency = max_concurrency

    async def list(self, source: Target, to: ObjectType) -> AsyncIterator[Association]:
        """Iterate over the records of type ``to`` linked to ``source``."""
        after: str | None = None
        while True:
            page = await self._transport.execute(self._ops.list_page(source, to, after))
            for item in page.results:
                yield _association(item, to)
            after = page.after
            if after is None:
                return

    async def create(self, source: Target, target: Target, *, types: Sequence[AssociationType] = ()) -> None:
        """Link two records, with the default link type unless ``types`` is given."""
        await self._transport.execute(self._ops.create(source, target, types))

    async def delete(self, source: Target, target: Target) -> None:
        """Remove every link between two records."""
        await self._transport.execute(self._ops.delete(source, target))

    async def create_many(
        self, pairs: Iterable[Pair], *, types: Sequence[AssociationType] = ()
    ) -> BatchResult[Pair, Pair]:
        """Link many pairs of records in concurrent batches. Object types can be mixed."""
        return await arun_chunks(self._transport, self._ops.create_many(pairs, types), self._max_concurrency)

    async def types(self, source: ObjectType, to: ObjectType) -> Sequence[AssociationType]:
        """List the link types available between two object types."""
        return await self._transport.execute(self._ops.types(source, to))


def _ref(target: Target) -> ObjectRef:
    return target if isinstance(target, ObjectRef) else target.ref


def _ref_path(target: Target) -> str:
    ref = _ref(target)
    return f"{segment(ref.object_type)}/{segment(ref.id)}"


def _association_type(spec: AssociationSpec) -> AssociationType:
    return AssociationType(spec.type_id, spec.category, spec.label)


def _association(item: AssociatedObject, to: ObjectType) -> Association:
    ref = ObjectRef(type_name(to), str(item.to_object_id))
    return Association(ref, tuple(map(_association_type, item.association_types)))


def _result_ids(result: dict[str, Any]) -> tuple[str, str]:
    """Labeled and unlabeled batches describe the same pair with different fields."""
    if "fromObjectId" in result:
        return str(result["fromObjectId"]), str(result.get("toObjectId"))
    return str((result.get("from") or {}).get("id")), str((result.get("to") or {}).get("id"))


def _as_strings(value: Any) -> list[str]:
    return [str(item) for item in value] if isinstance(value, list) else []
