"""Which emails people accept to receive. HubSpot calls this API "communication preferences"."""

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal

import msgspec

from hubwise._core.operation import Operation, Request, decode_json, decoder, segment
from hubwise._core.transport import AsyncTransport, SyncTransport
from hubwise._core.wire import Batch, ItemError, Wire
from hubwise.crm.batch import BatchFailure, BatchPlan, BatchResult, Chunk, arun_batches, run_batches
from hubwise.errors import NotFoundError, ResponseDecodeError

__all__ = [
    "AsyncEmailSubscriptions",
    "EmailSubscriptions",
    "LegalBasis",
    "OptOut",
    "OptOutStatus",
    "Subscriber",
    "SubscriptionChange",
    "SubscriptionState",
    "SubscriptionStatus",
    "SubscriptionTranslation",
    "SubscriptionType",
]

type SubscriptionState = Literal["SUBSCRIBED", "UNSUBSCRIBED", "NOT_SPECIFIED"]
type LegalBasis = Literal[
    "CONSENT_WITH_NOTICE",
    "LEGITIMATE_INTEREST_CLIENT",
    "LEGITIMATE_INTEREST_OTHER",
    "LEGITIMATE_INTEREST_PQL",
    "NON_GDPR",
    "PERFORMANCE_OF_CONTRACT",
    "PROCESS_AND_STORE",
]

_BATCH_SIZE = 100
_CHANNEL = "EMAIL"
_NOT_FOUND = "OBJECT_NOT_FOUND"
_CONFLICT = "Several different changes are about this email and this subscription type: none was sent"

type ChangePlans = tuple[
    list[BatchPlan[_Status, SubscriptionStatus, SubscriptionChange]], list[BatchFailure[SubscriptionChange]]
]


class SubscriptionTranslation(msgspec.Struct, rename="camel", kw_only=True, frozen=True):
    """Name of a subscription type in another language."""

    language_code: str
    name: str
    description: str | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class SubscriptionType:
    """A kind of email that people can accept or refuse, such as a newsletter."""

    id: str
    """Different in each account."""
    name: str
    description: str | None = None
    purpose: str | None = None
    communication_method: str | None = None
    active: bool = True
    default: bool = False
    internal: bool = False
    brand_id: str | None = None
    translations: tuple[SubscriptionTranslation, ...] = ()
    created_at: datetime | None = None
    updated_at: datetime | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class SubscriptionStatus:
    """What someone chose for one subscription type."""

    email: str
    subscription_id: str
    subscription_name: str | None = None
    status: str
    """``SUBSCRIBED``, ``UNSUBSCRIBED`` or ``NOT_SPECIFIED``."""
    legal_basis: str | None = None
    explanation: str | None = None
    source: str | None = None
    brand_id: str | None = None
    outcome: str | None = None
    """Only set after a change. ``RESUBSCRIBE_OCCURRED`` means that the person had opted out of all emails."""
    updated_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class SubscriptionChange:
    """A choice to record. ``subscription`` is a type, or its ID.

    HubSpot requires ``legal_basis`` and ``explanation`` if data privacy is turned on in the account.
    """

    email: str
    subscription: SubscriptionType | str
    status: SubscriptionState
    legal_basis: LegalBasis | None = None
    explanation: str | None = None

    @property
    def subscription_id(self) -> str:
        return self.subscription if isinstance(self.subscription, str) else self.subscription.id

    def to_wire(self) -> dict[str, Any]:
        body = {"channel": _CHANNEL, "subscriptionId": int(self.subscription_id), "statusState": self.status}
        if self.legal_basis is not None:
            body["legalBasis"] = self.legal_basis
        if self.explanation is not None:
            body["legalBasisExplanation"] = self.explanation
        return body


@dataclass(frozen=True, slots=True)
class Subscriber:
    """Someone, as you named them in the call, and their subscriptions."""

    email: str
    statuses: tuple[SubscriptionStatus, ...] = ()


@dataclass(frozen=True, slots=True, kw_only=True)
class OptOut:
    """A refusal of every email, from one brand or from the whole account if ``brand_id`` is ``None``."""

    brand_id: str | None = None
    opted_out_at: datetime


@dataclass(frozen=True, slots=True)
class OptOutStatus:
    """Whether someone refused every email. ``email`` is written as in your call."""

    email: str
    opt_outs: tuple[OptOut, ...] = ()

    @property
    def opted_out(self) -> bool:
        """``True`` if the person refused every email, from one brand at least."""
        return bool(self.opt_outs)


class _Type(Wire):
    id: str
    name: str
    description: str | None = None
    purpose: str | None = None
    communication_method: str | None = None
    is_active: bool = True
    is_default: bool = False
    is_internal: bool = False
    business_unit_id: int | None = None
    subscription_translations: tuple[SubscriptionTranslation, ...] | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None

    def build(self) -> SubscriptionType:
        return SubscriptionType(
            id=self.id,
            name=self.name,
            description=self.description,
            purpose=self.purpose,
            communication_method=self.communication_method,
            active=self.is_active,
            default=self.is_default,
            internal=self.is_internal,
            brand_id=_text(self.business_unit_id),
            translations=self.subscription_translations or (),
            created_at=self.created_at,
            updated_at=self.updated_at,
        )


class _Status(Wire):
    subscriber_id_string: str
    # A number here, but text in the definition of the type.
    subscription_id: int
    status: str
    subscription_name: str | None = None
    source: str | None = None
    legal_basis: str | None = None
    legal_basis_explanation: str | None = None
    set_status_success_reason: str | None = None
    business_unit_id: int | None = None
    timestamp: datetime | None = None

    def build(self) -> SubscriptionStatus:
        return SubscriptionStatus(
            email=self.subscriber_id_string,
            subscription_id=str(self.subscription_id),
            subscription_name=self.subscription_name,
            status=self.status,
            legal_basis=self.legal_basis,
            explanation=self.legal_basis_explanation,
            source=self.source,
            brand_id=_text(self.business_unit_id),
            outcome=self.set_status_success_reason,
            updated_at=self.timestamp,
        )


class _WideStatus(Wire):
    status: str
    timestamp: datetime
    business_unit_id: int | None = None


class _Subscriber(Wire):
    subscriber_id_string: str
    statuses: list[_Status] | None = None
    wide_statuses: list[_WideStatus] | None = None

    def subscriber(self, email: str) -> Subscriber:
        return Subscriber(email, _statuses(self.statuses or ()))

    def opt_out_status(self, email: str) -> OptOutStatus:
        return OptOutStatus(email, _opt_outs(self.wide_statuses or ()))


_decode_types = decoder(Batch[_Type])
_decode_statuses = decoder(Batch[_Status])
_decode_wide_statuses = decoder(Batch[_WideStatus])
_read_subscribers = decoder(Batch[_Subscriber])


def _read_types(content: bytes) -> list[SubscriptionType]:
    return [item.build() for item in _decode_types(content).results]


def _read_change(content: bytes) -> SubscriptionStatus:
    results = _decode_statuses(content).results
    if not results:
        raise ResponseDecodeError("HubSpot did not confirm the change")
    return results[0].build()


def _read_changes(content: bytes) -> Batch[_Status]:
    batch = _decode_statuses(content)
    # An unknown subscription type gives the same error as many times as it was used, without the emails.
    batch.errors = [error for index, error in enumerate(batch.errors) if error not in batch.errors[:index]]
    return batch


class EmailSubscriptionOperations:
    """Builds subscription operations. Shared by both clients, performs no I/O."""

    def __init__(self, api_version: str) -> None:
        root = f"/communication-preferences/{api_version}"
        self._definitions = f"{root}/definitions"
        self._statuses = f"{root}/statuses"

    def types(self, brand_id: str | None) -> Operation[list[SubscriptionType]]:
        params = {"includeTranslations": "true", **_brand(brand_id)}
        return Operation(Request(method="GET", path=self._definitions, params=params), _read_types)

    def get(self, email: str, brand_id: str | None) -> Operation[Subscriber]:
        def read(content: bytes) -> Subscriber:
            batch = _decode_statuses(content)
            if not batch.results and any(error.category == _NOT_FOUND for error in batch.errors):
                # HubSpot answers 200 with an error when it has no choice for this email.
                message = f"HubSpot has no subscription choice for {email}"
                raise NotFoundError(message, status_code=200, category=_NOT_FOUND, body=decode_json(content))
            return Subscriber(email, _statuses(batch.results))

        return Operation(Request(method="GET", path=self._of(email), params=_channel(brand_id)), read)

    def get_many(
        self, emails: Iterable[str], brand_id: str | None
    ) -> Iterable[BatchPlan[_Subscriber, Subscriber, str]]:
        return self._for_each(emails, "read", _channel(brand_id), _Subscriber.subscriber)

    def update(self, change: SubscriptionChange) -> Operation[SubscriptionStatus]:
        path = self._of(change.email)
        return Operation(Request(method="POST", path=path, json=change.to_wire(), idempotent=True), _read_change)

    def update_many(self, changes: Iterable[SubscriptionChange]) -> ChangePlans:
        def build(group: tuple[SubscriptionChange, ...]) -> Chunk[_Status, SubscriptionStatus, SubscriptionChange]:
            changes = {_key(change): change for change in group}

            def locate(error: ItemError) -> Iterable[SubscriptionChange]:
                emails = {_normalize(email) for email in _emails(error)}
                ids = {str(id) for id in error.context.get("subscriptionId", ())}
                if not emails and not ids:
                    return ()
                return [
                    change
                    for (email, id), change in changes.items()
                    if (not emails or email in emails) and (not ids or id in ids)
                ]

            body = {"inputs": [{**change.to_wire(), "subscriberIdString": change.email} for change in group]}
            request = Request(method="POST", path=f"{self._statuses}/batch/write", json=body, idempotent=True)
            return Chunk(
                inputs=group,
                operation=Operation(request, _read_changes),
                succeeded=lambda batch: [status.build() for status in batch.results],
                locate=locate,
                input_of=lambda status: changes.get((_normalize(status.email), status.subscription_id)),
            )

        # HubSpot rejects both changes when two of them are about the same choice. Identical ones are sent once,
        # different ones not at all: only the caller knows which one is right.
        groups: dict[tuple[str, str], list[SubscriptionChange]] = {}
        for change in changes:
            groups.setdefault(_key(change), []).append(change)
        unique = [group[0] for group in groups.values() if _same(group)]
        conflicts = [
            BatchFailure(message=_CONFLICT, inputs=tuple(group)) for group in groups.values() if not _same(group)
        ]
        return [BatchPlan(inputs=unique, size=_BATCH_SIZE, build=build)], conflicts

    def opt_out_status(self, email: str, brand_id: str | None) -> Operation[OptOutStatus]:
        def read(content: bytes) -> OptOutStatus:
            return OptOutStatus(email, _opt_outs(_decode_wide_statuses(content).results))

        path = f"{self._of(email)}/unsubscribe-all"
        return Operation(Request(method="GET", path=path, params=_channel(brand_id)), read)

    def opt_out_status_many(
        self, emails: Iterable[str], brand_id: str | None
    ) -> Iterable[BatchPlan[_Subscriber, OptOutStatus, str]]:
        return self._for_each(emails, "unsubscribe-all/read", _channel(brand_id), _Subscriber.opt_out_status)

    def unsubscribe_from_all(self, email: str, brand_id: str | None) -> Operation[Subscriber]:
        def read(content: bytes) -> Subscriber:
            return Subscriber(email, _statuses(_decode_statuses(content).results))

        path, params = f"{self._of(email)}/unsubscribe-all", {**_channel(brand_id), "verbose": "true"}
        return Operation(Request(method="POST", path=path, params=params, idempotent=True), read)

    def unsubscribe_from_all_many(
        self, emails: Iterable[str], brand_id: str | None
    ) -> Iterable[BatchPlan[_Subscriber, Subscriber, str]]:
        params = {**_channel(brand_id), "verbose": "true"}
        return self._for_each(emails, "unsubscribe-all", params, _Subscriber.subscriber)

    def _for_each[T: (Subscriber, OptOutStatus)](
        self,
        emails: Iterable[str],
        route: str,
        params: Mapping[str, str],
        convert: Callable[[_Subscriber, str], T],
    ) -> Iterable[BatchPlan[_Subscriber, T, str]]:
        def build(group: tuple[str, ...]) -> Chunk[_Subscriber, T, str]:
            inputs = {_normalize(email): email for email in group}

            def succeeded(batch: Batch[_Subscriber]) -> list[T]:
                answers = {_normalize(answer.subscriber_id_string): answer for answer in batch.results}
                return [convert(answers[key], email) for key, email in inputs.items() if key in answers]

            path = f"{self._statuses}/batch/{route}"
            request = Request(method="POST", path=path, params=params, json={"inputs": group}, idempotent=True)
            return Chunk(
                inputs=group,
                operation=Operation(request, _read_subscribers),
                succeeded=succeeded,
                locate=lambda error: [inputs[key] for email in _emails(error) if (key := _normalize(email)) in inputs],
                input_of=lambda item: item.email,
            )

        unique = {_normalize(email): email for email in emails}
        return [BatchPlan(inputs=unique.values(), size=_BATCH_SIZE, build=build)]

    def _of(self, email: str) -> str:
        return f"{self._statuses}/{segment(email)}"


class EmailSubscriptions:
    """Choices of people about emails. Get it from ``client.email.subscriptions``.

    Several brands need the Brands add-on of HubSpot. Batches need Marketing Hub Enterprise.
    """

    def __init__(self, transport: SyncTransport, api_version: str) -> None:
        self._transport = transport
        self._ops = EmailSubscriptionOperations(api_version)

    def types(self, *, brand_id: str | None = None) -> Sequence[SubscriptionType]:
        """Fetch the subscription types of the account, with their translations."""
        return self._transport.execute(self._ops.types(brand_id))

    def get(self, email: str, *, brand_id: str | None = None) -> Subscriber:
        """Fetch the choices of someone. Raise :class:`NotFoundError` if HubSpot never recorded any."""
        return self._transport.execute(self._ops.get(email, brand_id))

    def get_many(self, emails: Iterable[str], *, brand_id: str | None = None) -> BatchResult[Subscriber, str]:
        """Fetch the choices of many people."""
        return run_batches(self._transport, self._ops.get_many(emails, brand_id))

    def update(self, change: SubscriptionChange) -> SubscriptionStatus:
        """Record a choice.

        Subscribing someone who opted out of all emails cancels this opt-out. HubSpot does not refuse it.
        """
        return self._transport.execute(self._ops.update(change))

    def update_many(self, changes: Iterable[SubscriptionChange]) -> BatchResult[SubscriptionStatus, SubscriptionChange]:
        """Record many choices. Different changes about the same email and type fail, without being sent.

        Subscribing someone who opted out of all emails cancels this opt-out. HubSpot does not refuse it.
        """
        plans, conflicts = self._ops.update_many(changes)
        return _with(conflicts, run_batches(self._transport, plans))

    def opt_out_status(self, email: str, *, brand_id: str | None = None) -> OptOutStatus:
        """Tell whether someone opted out of all emails."""
        return self._transport.execute(self._ops.opt_out_status(email, brand_id))

    def opt_out_status_many(
        self, emails: Iterable[str], *, brand_id: str | None = None
    ) -> BatchResult[OptOutStatus, str]:
        """Tell who opted out of all emails, among many people."""
        return run_batches(self._transport, self._ops.opt_out_status_many(emails, brand_id))

    def unsubscribe_from_all(self, email: str, *, brand_id: str | None = None) -> Subscriber:
        """Opt someone out of all emails. The result only holds the statuses that changed."""
        return self._transport.execute(self._ops.unsubscribe_from_all(email, brand_id))

    def unsubscribe_from_all_many(
        self, emails: Iterable[str], *, brand_id: str | None = None
    ) -> BatchResult[Subscriber, str]:
        """Opt many people out of all emails. The result only holds the statuses that changed."""
        return run_batches(self._transport, self._ops.unsubscribe_from_all_many(emails, brand_id))


class AsyncEmailSubscriptions:
    """Choices of people about emails. Get it from ``client.email.subscriptions``.

    Several brands need the Brands add-on of HubSpot. Batches need Marketing Hub Enterprise.
    """

    def __init__(self, transport: AsyncTransport, api_version: str, max_concurrency: int) -> None:
        self._transport = transport
        self._ops = EmailSubscriptionOperations(api_version)
        self._max_concurrency = max_concurrency

    async def types(self, *, brand_id: str | None = None) -> Sequence[SubscriptionType]:
        """Fetch the subscription types of the account, with their translations."""
        return await self._transport.execute(self._ops.types(brand_id))

    async def get(self, email: str, *, brand_id: str | None = None) -> Subscriber:
        """Fetch the choices of someone. Raise :class:`NotFoundError` if HubSpot never recorded any."""
        return await self._transport.execute(self._ops.get(email, brand_id))

    async def get_many(self, emails: Iterable[str], *, brand_id: str | None = None) -> BatchResult[Subscriber, str]:
        """Fetch the choices of many people."""
        return await arun_batches(self._transport, self._ops.get_many(emails, brand_id), self._max_concurrency)

    async def update(self, change: SubscriptionChange) -> SubscriptionStatus:
        """Record a choice.

        Subscribing someone who opted out of all emails cancels this opt-out. HubSpot does not refuse it.
        """
        return await self._transport.execute(self._ops.update(change))

    async def update_many(
        self, changes: Iterable[SubscriptionChange]
    ) -> BatchResult[SubscriptionStatus, SubscriptionChange]:
        """Record many choices. Different changes about the same email and type fail, without being sent.

        Subscribing someone who opted out of all emails cancels this opt-out. HubSpot does not refuse it.
        """
        plans, conflicts = self._ops.update_many(changes)
        return _with(conflicts, await arun_batches(self._transport, plans, self._max_concurrency))

    async def opt_out_status(self, email: str, *, brand_id: str | None = None) -> OptOutStatus:
        """Tell whether someone opted out of all emails."""
        return await self._transport.execute(self._ops.opt_out_status(email, brand_id))

    async def opt_out_status_many(
        self, emails: Iterable[str], *, brand_id: str | None = None
    ) -> BatchResult[OptOutStatus, str]:
        """Tell who opted out of all emails, among many people."""
        plans = self._ops.opt_out_status_many(emails, brand_id)
        return await arun_batches(self._transport, plans, self._max_concurrency)

    async def unsubscribe_from_all(self, email: str, *, brand_id: str | None = None) -> Subscriber:
        """Opt someone out of all emails. The result only holds the statuses that changed."""
        return await self._transport.execute(self._ops.unsubscribe_from_all(email, brand_id))

    async def unsubscribe_from_all_many(
        self, emails: Iterable[str], *, brand_id: str | None = None
    ) -> BatchResult[Subscriber, str]:
        """Opt many people out of all emails. The result only holds the statuses that changed."""
        plans = self._ops.unsubscribe_from_all_many(emails, brand_id)
        return await arun_batches(self._transport, plans, self._max_concurrency)


def _statuses(items: Iterable[_Status]) -> tuple[SubscriptionStatus, ...]:
    return tuple(item.build() for item in items)


def _opt_outs(items: Iterable[_WideStatus]) -> tuple[OptOut, ...]:
    return tuple(
        OptOut(brand_id=_text(item.business_unit_id), opted_out_at=item.timestamp)
        for item in items
        if item.status == "UNSUBSCRIBED"
    )


def _same(group: list[SubscriptionChange]) -> bool:
    return all(change.to_wire() == group[0].to_wire() for change in group)


def _with[T, I](failures: list[BatchFailure[I]], result: BatchResult[T, I]) -> BatchResult[T, I]:
    result.failed[:0] = failures
    return result


def _key(change: SubscriptionChange) -> tuple[str, str]:
    return _normalize(change.email), change.subscription_id


def _normalize(email: str) -> str:
    """HubSpot answers in lower case."""
    return email.lower()


def _emails(error: ItemError) -> list[str]:
    emails: list[str] = error.context.get("subscriberIdString", [])
    return emails


def _channel(brand_id: str | None) -> dict[str, str]:
    return {"channel": _CHANNEL, **_brand(brand_id)}


def _brand(brand_id: str | None) -> dict[str, str]:
    # Brands used to be called business units.
    return {} if brand_id is None else {"businessUnitId": brand_id}


def _text(id: int | None) -> str | None:
    return None if id is None else str(id)
