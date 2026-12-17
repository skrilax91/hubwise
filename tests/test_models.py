import copy
import pickle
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
        ("built_on", date(2026, 3, 1), "1772323200000"),
        ("seen_at", datetime(2026, 3, 1, 12, tzinfo=UTC), "1772366400000"),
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
    assert car["seen_at"] == "1772366400000"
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


def test_same_value_written_differently_is_not_a_change() -> None:
    car = Car(id="1")
    car._values = {"seen_at": "2026-03-01T12:00:00Z", "built_on": "2026-03-01", "number_of_seats": "5.0", "price": "x"}
    car.seats = 4
    car.seen_at, car.built_on, car.seats = datetime(2026, 3, 1, 12, tzinfo=UTC), date(2026, 3, 1), 5
    assert car.changes == {}
    car.price = Decimal(2)  # the stored value is unreadable, so it is replaced
    assert car.changes == {"price": "2"}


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


def test_unknown_attributes_are_refused() -> None:
    class Used(Car):
        source: str
        _cache: int

        @property
        def label(self) -> str:
            return self.source.upper()

        @label.setter
        def label(self, value: str) -> None:
            self.source = value.lower()

    car = Used(plate="AB")
    with pytest.raises(AttributeError, match="Used has no property 'plaet'"):
        car.plaet = "CD"  # type: ignore[attr-defined]
    with pytest.raises(AttributeError, match="no property 'plaet'"):
        setattr(car, "plaet", "CD")  # noqa: B010
    car.label = "CSV"
    car._cache = 1
    car.plate = "CD"
    assert (car.source, car._cache) == ("csv", 1)
    assert car.changes == {"plate": "CD"}
    with pytest.raises(AttributeError, match="has no property 'source'"):
        Car().source = "csv"  # type: ignore[attr-defined]


def test_objects_can_be_copied_and_pickled() -> None:
    car = Car(id="1", plate="AB")
    for twin in (copy.copy(car), copy.deepcopy(car), pickle.loads(pickle.dumps(car))):
        assert (twin.id, twin.plate) == ("1", "AB")


def test_ref_requires_an_id() -> None:
    assert Car(id="7").ref.object_type == "cars"
    with pytest.raises(ValueError, match="no id yet"):
        _ = Car().ref
    assert repr(Car(plate="AB")) == "<Car id=None changes=['plate']>"
