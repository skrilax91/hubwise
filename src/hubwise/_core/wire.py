"""Shapes of the JSON documents exchanged with HubSpot."""

from datetime import datetime
from typing import Any

import msgspec

__all__ = [
    "AssociatedObject",
    "AssociatedObjects",
    "AssociationSpec",
    "Batch",
    "ItemError",
    "ListEnvelope",
    "ListMember",
    "ListSearch",
    "ListUpdate",
    "ObjectId",
    "Page",
    "Record",
    "SignedUrl",
    "TaskLocator",
    "Version",
    "Wire",
]


class Wire(msgspec.Struct, rename="camel", kw_only=True):
    """Base of every response shape. Unknown fields are ignored."""


class Version(Wire):
    timestamp: datetime
    value: str | None = None
    source_type: str | None = None
    source_id: str | None = None
    source_label: str | None = None
    # Documented as a number, but some integrations report text.
    updated_by_user_id: int | str | None = None


class Record(Wire):
    id: str
    properties: dict[str, str | None] = {}
    properties_with_history: dict[str, list[Version]] = {}
    created_at: datetime | None = None
    updated_at: datetime | None = None
    archived: bool = False
    archived_at: datetime | None = None
    object_write_trace_id: str | None = None


class Cursor(Wire):
    after: str | None = None


class Paging(Wire):
    next: Cursor | None = None


class Page[T](Wire):
    results: list[T]
    paging: Paging | None = None
    total: int | None = None

    @property
    def after(self) -> str | None:
        return self.paging.next.after if self.paging and self.paging.next else None


class ItemError(Wire):
    message: str = "unknown error"
    category: str | None = None
    sub_category: str | None = None
    id: str | None = None
    context: dict[str, Any] = {}


class Batch[T](Wire):
    results: list[T] = []
    errors: list[ItemError] = []


class AssociationSpec(Wire):
    type_id: int
    category: str
    label: str | None = None


class AssociatedObject(Wire):
    to_object_id: str | int
    association_types: list[AssociationSpec] = []


class ObjectId(Wire):
    id: str


class AssociatedObjects(Wire):
    source: ObjectId = msgspec.field(name="from")
    to: list[AssociatedObject] = []
    paging: Paging | None = None


class ListEnvelope[T](Wire):
    list: T


class ListMember(Wire):
    record_id: str


class ListSearch[T](Wire):
    lists: list[T]
    offset: int = 0
    has_more: bool = False

    @property
    def next_offset(self) -> int | None:
        return self.offset if self.has_more and self.lists else None


class ListUpdate(Wire):
    record_ids_missing: list[str] = []


class TaskLocator(Wire):
    id: str


class SignedUrl(Wire):
    url: str
