"""Search filters, kept in the only form HubSpot accepts: an OR of ANDs."""

from dataclasses import dataclass
from typing import Any, Literal

__all__ = ["Condition", "Filter", "Sort"]

MAX_GROUPS = 5
MAX_PER_GROUP = 6
MAX_CONDITIONS = 18


@dataclass(frozen=True, slots=True)
class Condition:
    property: str
    operator: str
    value: str | None = None
    high_value: str | None = None
    values: tuple[str, ...] | None = None

    def to_wire(self) -> dict[str, Any]:
        body: dict[str, Any] = {"propertyName": self.property, "operator": self.operator}
        if self.value is not None:
            body["value"] = self.value
        if self.high_value is not None:
            body["highValue"] = self.high_value
        if self.values is not None:
            body["values"] = list(self.values)
        return body


@dataclass(frozen=True, slots=True)
class Filter:
    """A search filter. Combine filters with ``&`` and ``|``."""

    groups: tuple[tuple[Condition, ...], ...]

    def __and__(self, other: Filter) -> Filter:
        return Filter(tuple(left + right for left in self.groups for right in other.groups))

    def __or__(self, other: Filter) -> Filter:
        return Filter(self.groups + other.groups)

    def __bool__(self) -> bool:
        raise TypeError(
            "a filter has no truth value: use & and | instead of 'and' / 'or', and avoid chained comparisons"
        )

    def fits(self) -> bool:
        """Tell whether HubSpot accepts a filter of this size."""
        return (
            len(self.groups) <= MAX_GROUPS
            and all(len(group) <= MAX_PER_GROUP for group in self.groups)
            and sum(map(len, self.groups)) <= MAX_CONDITIONS
        )

    def to_wire(self) -> list[dict[str, Any]]:
        return [{"filters": [condition.to_wire() for condition in group]} for group in self.groups]


@dataclass(frozen=True, slots=True)
class Sort:
    """The order of search results. Build one with ``Contact.email.asc()``."""

    property: str
    direction: Literal["ASCENDING", "DESCENDING"]

    def to_wire(self) -> dict[str, str]:
        return {"propertyName": self.property, "direction": self.direction}
