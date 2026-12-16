"""Shapes of the JSON documents exchanged with HubSpot."""

from datetime import datetime
from typing import Any

import msgspec

__all__ = ["AssociatedObject", "AssociationSpec", "Batch", "Page", "Record"]


class Wire(msgspec.Struct, rename="camel", kw_only=True):
    """Base of every response shape. Unknown fields are ignored."""


class Record(Wire):
    id: str
    properties: dict[str, str | None] = {}
    created_at: datetime | None = None
    updated_at: datetime | None = None
    archived: bool = False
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
