"""Search paging, including past HubSpot's 10,000 result cap."""

from collections.abc import Sequence
from dataclasses import dataclass
from functools import reduce
from operator import and_
from typing import Any

from hubwise._core.wire import Page, Record
from hubwise.errors import SearchLimitError
from hubwise.models.filters import Condition, Filter, Sort

__all__ = ["SearchCursor", "SearchPlan"]

MAX_RESULTS = 10_000
MAX_PAGE_SIZE = 200
_ID = "hs_object_id"


@dataclass(frozen=True, slots=True)
class SearchCursor:
    """Position in the results: an offset, or the last ID seen."""

    after: str | None = None
    last_id: str | None = None


@dataclass(frozen=True, slots=True)
class SearchPlan:
    """A search and its paging strategy.

    Without an explicit sort, results are ordered by record ID and each page starts after the last
    ID seen. There is no cap, and records modified while iterating cannot shift the next pages. With
    a custom sort, or when the filter is too large to take one more condition, HubSpot's offset
    paging is used and stops at 10,000 results.
    """

    where: Filter | None
    properties: tuple[str, ...]
    query: str | None
    sort: Sort | None
    by_id: bool

    @classmethod
    def build(
        cls, filters: Sequence[Filter], *, properties: tuple[str, ...], query: str | None, sort: Sort | None
    ) -> SearchPlan:
        where = reduce(and_, filters) if filters else None
        if where is not None and not where.fits():
            raise ValueError("HubSpot accepts at most 5 groups, 6 conditions per group and 18 conditions in total")
        by_id = sort is None and (where is None or (where & _after_id("0")).fits())
        return cls(where, properties, query, sort, by_id)

    def body(self, cursor: SearchCursor, limit: int) -> dict[str, Any]:
        where = self.where
        if cursor.last_id is not None:
            condition = _after_id(cursor.last_id)
            where = condition if where is None else where & condition
        sort = Sort(_ID, "ASCENDING") if self.by_id else self.sort
        body: dict[str, Any] = {
            "filterGroups": where.to_wire() if where is not None else [],
            "properties": list(self.properties),
            "sorts": [sort.to_wire()] if sort else [],
            "limit": limit,
        }
        if self.query:
            body["query"] = self.query
        if cursor.after is not None:
            body["after"] = cursor.after
        return body

    def advance(self, page: Page[Record]) -> SearchCursor | None:
        """Return the position of the next page, or ``None`` at the end."""
        if page.after is None or not page.results:
            return None
        if self.by_id:
            return SearchCursor(last_id=page.results[-1].id)
        if int(page.after) >= MAX_RESULTS:
            raise SearchLimitError(
                "HubSpot returns at most 10,000 results for this search: remove the sort or narrow the filters"
            )
        return SearchCursor(after=page.after)


def _after_id(id: str) -> Filter:
    return Filter(((Condition(_ID, "GT", id),),))
