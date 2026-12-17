"""Links between CRM records."""

from collections import defaultdict
from collections.abc import AsyncIterator, Iterable, Iterator, Sequence
from dataclasses import dataclass
from typing import Any

from hubwise._core.operation import Operation, Request, decoder, discard, segment
from hubwise._core.transport import AsyncTransport, SyncTransport
from hubwise._core.wire import AssociatedObject, AssociatedObjects, AssociationSpec, Batch, ItemError, ObjectId, Page
from hubwise.crm.batch import BatchPlan, BatchResult, Chunk, arun_batches, run_batches
from hubwise.models.base import CrmObject, ObjectRef, ObjectType, type_name

__all__ = ["Association", "AssociationType", "Associations", "AsyncAssociations"]

type Target = CrmObject | ObjectRef
type Pair = tuple[Target, Target]
type Links[S] = tuple[S, Sequence[Association]]

_PAGE_SIZE = 500
_LABELED_BATCH_SIZE = 2_000
# HubSpot documents no maximum for unlabeled batches, so stay at the usual size of its batch endpoints.
_DEFAULT_BATCH_SIZE = 100
_READ_BATCH_SIZE = 1_000
# HubSpot documents 2,000, but refuses more than 100.
_DELETE_BATCH_SIZE = 100
_NO_LINK = "crm.associations.NO_ASSOCIATIONS_FOUND"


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


# A record to link to, with the default type unless it is an Association that has types.
type Link = Target | Association

_decode_page = decoder(Page[AssociatedObject])
_decode_labels = decoder(Page[AssociationSpec])
_decode_batch = decoder(Batch[dict[str, Any]])
_decode_links = decoder(Batch[AssociatedObjects])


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

    def list_many[S: Target](
        self, sources: Iterable[S], to: ObjectType
    ) -> Iterable[BatchPlan[AssociatedObjects, Links[S], S]]:
        routes: defaultdict[str, dict[str, S]] = defaultdict(dict)
        for source in sources:
            ref = _ref(source)
            routes[ref.object_type].setdefault(ref.id, source)

        def build(group: tuple[S, ...]) -> Chunk[AssociatedObjects, Links[S], S]:
            by_id = {_ref(source).id: source for source in group}
            path = f"{self._associations}/{segment(_ref(group[0]).object_type)}/{segment(type_name(to))}/batch/read"
            body = {"inputs": [{"id": id} for id in by_id]}
            request = Request(method="POST", path=path, json=body, bucket="associations", idempotent=True)

            def succeeded(batch: Batch[AssociatedObjects]) -> Iterator[Links[S]]:
                for item in batch.results:
                    if item.source.id in by_id:
                        yield by_id[item.source.id], tuple(_association(link, to) for link in item.to)

            return Chunk(
                inputs=group,
                operation=Operation(request, _read_links),
                succeeded=succeeded,
                locate=lambda error: [by_id[id] for id in _error_ids(error) if id in by_id],
                input_of=lambda links: links[0],
            )

        return [BatchPlan(inputs=route.values(), size=_READ_BATCH_SIZE, build=build) for route in routes.values()]

    def delete_many(self, pairs: Iterable[Pair]) -> Iterable[BatchPlan[dict[str, Any], Pair, Pair]]:
        def build(group: tuple[Pair, ...]) -> Chunk[dict[str, Any], Pair, Pair]:
            ids = [(_ref(source).id, _ref(target).id) for source, target in group]
            body = {"inputs": [{"from": {"id": source}, "to": [{"id": target}]} for source, target in ids]}
            request = Request(
                method="POST",
                path=_route(self._associations, group[0], "archive"),
                json=body,
                bucket="associations",
                idempotent=True,
            )

            def locate(error: ItemError) -> list[Pair]:
                wrong = set(_error_ids(error))
                return [pair for pair, pair_ids in zip(group, ids, strict=True) if not wrong.isdisjoint(pair_ids)]

            def succeeded(batch: Batch[dict[str, Any]]) -> list[Pair]:
                # HubSpot only tells what failed.
                located = [locate(error) for error in batch.errors]
                failed = {id(pair) for pairs in located for pair in pairs}
                return [pair for pair in group if id(pair) not in failed] if all(located) else []

            return Chunk(
                inputs=group,
                operation=Operation(request, lambda content: _decode_batch(content) if content else Batch()),
                succeeded=succeeded,
                locate=locate,
                input_of=lambda pair: pair,
            )

        return [BatchPlan(inputs=route, size=_DELETE_BATCH_SIZE, build=build) for route in _by_route(pairs)]

    def create_many(
        self, pairs: Iterable[Pair], types: Sequence[AssociationType]
    ) -> Iterable[BatchPlan[dict[str, Any], Pair, Pair]]:
        size = _LABELED_BATCH_SIZE if types else _DEFAULT_BATCH_SIZE
        action = "create" if types else "associate/default"
        wire_types = {"types": [type_.to_wire() for type_ in types]} if types else {}

        def build(group: tuple[Pair, ...]) -> Chunk[dict[str, Any], Pair, Pair]:
            path = _route(self._associations, group[0], action)
            by_ids = {(_ref(source).id, _ref(target).id): (source, target) for source, target in group}
            inputs = [{"from": {"id": source}, "to": {"id": target}, **wire_types} for source, target in by_ids]
            request = Request(method="POST", path=path, json={"inputs": inputs}, bucket="associations", idempotent=True)
            tracker = _PairTracker(by_ids)
            return Chunk(
                inputs=tuple(by_ids.values()),
                operation=Operation(request, _decode_batch),
                succeeded=tracker.succeeded,
                locate=tracker.locate,
                input_of=lambda pair: pair,
            )

        return [BatchPlan(inputs=route, size=size, build=build) for route in _by_route(pairs)]


class DefaultLinkTypes:
    """The unlabeled link types, looked up once per pair of object types.

    HubSpot ignores the links of a new record when they have no type, without any error.
    """

    def __init__(self, api_version: str) -> None:
        self._ops = AssociationOperations(api_version)
        self._known: dict[tuple[str, str], AssociationType] = {}

    def missing(self, source: str, links: Iterable[Link]) -> list[Operation[None]]:
        """Return the operations to run before ``to_wire`` can describe ``links``."""
        targets = dict.fromkeys(_link(link).to.object_type for link in links if not _link(link).types)
        return [self._lookup(source, to) for to in targets if (source, to) not in self._known]

    def to_wire(self, source: str, links: Iterable[Link]) -> list[dict[str, Any]]:
        return [
            {
                "to": {"id": link.to.id},
                "types": [type_.to_wire() for type_ in link.types or (self._known[source, link.to.object_type],)],
            }
            for link in map(_link, links)
        ]

    def _lookup(self, source: str, to: str) -> Operation[None]:
        operation = self._ops.types(source, to)

        def remember(content: bytes) -> None:
            default = next((type_ for type_ in operation.decode(content) if type_.label is None), None)
            if default is None:
                raise ValueError(f"there is no default link from {source} to {to}: choose a type with Association")
            self._known[source, to] = default

        return Operation(operation.request, remember)


class _PairTracker:
    """Links the results and errors of a batch response to the pairs that were sent."""

    def __init__(self, pairs: dict[tuple[str, str], Pair]) -> None:
        self._pairs = pairs

    def succeeded(self, batch: Batch[dict[str, Any]]) -> list[Pair]:
        # The same link comes back once per direction or type, hence the deduplication.
        found = dict.fromkeys(_result_ids(result) for result in batch.results)
        return [self._pairs[ids] for ids in found if ids in self._pairs]

    def locate(self, error: ItemError) -> list[Pair]:
        sources = _as_strings(error.context.get("fromObjectId"))
        targets = _as_strings(error.context.get("toObjectId"))
        return [self._pairs[ids] for ids in zip(sources, targets, strict=False) if ids in self._pairs]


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

    def list_many[S: Target](self, sources: Iterable[S], to: ObjectType) -> BatchResult[Links[S], S]:
        """Fetch the records of type ``to`` linked to each source, in batches.

        ``succeeded`` holds pairs of a source and its links, which are empty when there is none.
        """
        return run_batches(self._transport, self._ops.list_many(sources, to))

    def create(self, source: Target, target: Target, *, types: Sequence[AssociationType] = ()) -> None:
        """Link two records, with the default link type unless ``types`` is given."""
        self._transport.execute(self._ops.create(source, target, types))

    def delete(self, source: Target, target: Target) -> None:
        """Remove every link between two records."""
        self._transport.execute(self._ops.delete(source, target))

    def create_many(self, pairs: Iterable[Pair], *, types: Sequence[AssociationType] = ()) -> BatchResult[Pair, Pair]:
        """Link many pairs of records in batches. Object types can be mixed."""
        return run_batches(self._transport, self._ops.create_many(pairs, types))

    def delete_many(self, pairs: Iterable[Pair]) -> BatchResult[Pair, Pair]:
        """Remove every link between the two records of each pair, in batches. Object types can be mixed."""
        return run_batches(self._transport, self._ops.delete_many(pairs))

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

    async def list_many[S: Target](self, sources: Iterable[S], to: ObjectType) -> BatchResult[Links[S], S]:
        """Fetch the records of type ``to`` linked to each source, in concurrent batches.

        ``succeeded`` holds pairs of a source and its links, which are empty when there is none.
        """
        return await arun_batches(self._transport, self._ops.list_many(sources, to), self._max_concurrency)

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
        return await arun_batches(self._transport, self._ops.create_many(pairs, types), self._max_concurrency)

    async def delete_many(self, pairs: Iterable[Pair]) -> BatchResult[Pair, Pair]:
        """Remove every link between the two records of each pair, in concurrent batches. Object types can be mixed."""
        return await arun_batches(self._transport, self._ops.delete_many(pairs), self._max_concurrency)

    async def types(self, source: ObjectType, to: ObjectType) -> Sequence[AssociationType]:
        """List the link types available between two object types."""
        return await self._transport.execute(self._ops.types(source, to))


def _ref(target: Target) -> ObjectRef:
    return target if isinstance(target, ObjectRef) else target.ref


def _link(link: Link) -> Association:
    return link if isinstance(link, Association) else Association(_ref(link), ())


def _by_route(pairs: Iterable[Pair]) -> Iterable[list[Pair]]:
    """Group pairs by object types, as a request only takes one type on each side."""
    routes: defaultdict[tuple[str, str], list[Pair]] = defaultdict(list)
    for source, target in pairs:
        routes[_ref(source).object_type, _ref(target).object_type].append((source, target))
    return routes.values()


def _route(base: str, pair: Pair, action: str) -> str:
    source_type, target_type = (_ref(target).object_type for target in pair)
    return f"{base}/{segment(source_type)}/{segment(target_type)}/batch/{action}"


def _read_links(content: bytes) -> Batch[AssociatedObjects]:
    """Decode links. For HubSpot, a record without any is an error."""
    batch = _decode_links(content)
    links: list[AssociatedObjects] = []
    errors: list[ItemError] = []
    for item in batch.results:
        if item.paging and item.paging.next:
            # Never seen, even with 6,000 links. Better to fail than to leave some out.
            message = "HubSpot did not return all the links of this record: use list instead"
            errors.append(ItemError(message=message, context={"fromObjectId": [item.source.id]}))
        else:
            links.append(item)
    for error in batch.errors:
        if error.sub_category == _NO_LINK:
            links += [AssociatedObjects(source=ObjectId(id=id)) for id in _error_ids(error)]
        else:
            errors.append(error)
    return Batch(results=links, errors=errors)


def _error_ids(error: ItemError) -> list[str]:
    return _as_strings(error.context.get("fromObjectId")) or _as_strings(error.context.get("id"))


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
