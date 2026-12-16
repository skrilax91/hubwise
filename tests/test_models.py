from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal
from enum import StrEnum
from typing import Any

import pytest

from hubwise import Contact, CrmObject, Prop, PropertyDecodeError


class Color(StrEnum):
    RED = "red"
    BLUE = "blue"


class Car(CrmObject, object_type="cars"):
    plate: Prop[str]
    seats: Prop[int] = Prop("number_of_seats")
    price: Prop[Decimal]
    weight: Prop[float]
    sold: Prop[bool]
    built_on: Prop[date]
    seen_at: Prop[datetime]
    color: Prop[Color]
    options: Prop[list[Color]]


@pytest.mark.parametrize(
    ("attribute", "value", "raw"),
    [
        ("plate", "AB-123", "AB-123"),
        ("seats", 5, "5"),
        ("price", Decimal("19.90"), "19.90"),
        ("weight", 1.5, "1.5"),
        ("sold", True, "true"),
        ("sold", False, "false"),
        ("built_on", date(2026, 3, 1), "2026-03-01"),
        ("seen_at", datetime(2026, 3, 1, 12, tzinfo=UTC), "2026-03-01T12:00:00.000Z"),
        ("color", Color.RED, "red"),
        ("options", [Color.RED, Color.BLUE], "red;blue"),
    ],
)
def test_round_trip(attribute: str, value: Any, raw: str) -> None:
    car = Car(**{attribute: value})
    assert car[Car._props[attribute].name] == raw
    assert getattr(car, attribute) == value


def test_lenient_decoding() -> None:
    car = Car()
    car["number_of_seats"] = "5.0"
    car["seen_at"] = "1772366400000"
    car["price"] = ""
    assert car.seats == 5
    assert car.seen_at == datetime(2026, 3, 1, 12, tzinfo=UTC)
    assert car.price is None
    assert car.plate is None


@pytest.mark.parametrize(
    ("name", "raw"), [("number_of_seats", "5.5"), ("price", "abc"), ("sold", "maybe"), ("color", "green")]
)
def test_undecodable_value_names_the_property(name: str, raw: str) -> None:
    car = Car()
    car[name] = raw
    attribute = next(key for key, prop in Car._props.items() if prop.name == name)
    with pytest.raises(PropertyDecodeError, match=name):
        getattr(car, attribute)


def test_datetimes_are_converted_to_utc_and_naive_ones_rejected() -> None:
    car = Car(seen_at=datetime(2026, 3, 1, 14, tzinfo=timezone(timedelta(hours=2))))
    assert car["seen_at"] == "2026-03-01T12:00:00.000Z"
    with pytest.raises(ValueError, match="naive"):
        car.seen_at = datetime(2026, 3, 1)


def test_changes_are_tracked_by_value() -> None:
    car = Car(id="1")
    car._values = {"plate": "AB", "price": None}
    car.plate = "CD"
    assert car.changes == {"plate": "CD"}
    car.plate = "AB"
    car.price = None
    assert car.changes == {}
    car.plate = None
    assert car.changes == {"plate": None}
    assert car.properties == {"plate": None, "price": None}


def test_subclass_adds_properties() -> None:
    class Lead(Contact):
        score: Prop[int] = Prop("hs_lead_score")

    assert Lead.object_type == "contacts"
    assert set(Contact.property_names()) < set(Lead.property_names())
    assert "hs_lead_score" not in Contact.property_names()


def test_invalid_declarations() -> None:
    with pytest.raises(TypeError, match="no property 'wings'"):
        Car(wings=2)
    with pytest.raises(TypeError, match="unsupported property type"):

        class _Unsupported(CrmObject, object_type="x"):
            value: Prop[bytes]

    with pytest.raises(TypeError, match="reserved"):

        class _Reserved(CrmObject, object_type="x"):
            archived: Prop[bool]  # type: ignore[assignment]

    with pytest.raises(TypeError, match="annotation"):
        _ = Prop[int]("orphan") > 1


def test_ref_requires_an_id() -> None:
    assert Car(id="7").ref.object_type == "cars"
    with pytest.raises(ValueError, match="no id yet"):
        _ = Car().ref
    assert repr(Car(plate="AB")) == "<Car id=None changes=['plate']>"
