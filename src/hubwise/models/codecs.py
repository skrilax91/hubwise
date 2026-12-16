"""Conversions between Python values and the strings HubSpot stores."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from enum import Enum
from typing import Any, get_args, get_origin

__all__ = ["Codec", "codec_for"]


@dataclass(frozen=True, slots=True)
class Codec:
    """Reads and writes one type of property."""

    decode: Callable[[str], Any]
    encode: Callable[[Any], str] = str


def _decode_int(raw: str) -> int:
    number = Decimal(raw)
    if number != number.to_integral_value():
        raise ValueError(f"{raw!r} is not an integer")
    return int(number)


def _decode_bool(raw: str) -> bool:
    match raw.lower():
        case "true":
            return True
        case "false":
            return False
        case _:
            raise ValueError(f"{raw!r} is not a boolean")


def _decode_datetime(raw: str) -> datetime:
    if raw.lstrip("-").isdigit():
        return datetime.fromtimestamp(int(raw) / 1000, UTC)
    value = datetime.fromisoformat(raw)
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def _encode_datetime(value: datetime) -> str:
    # HubSpot returns ISO 8601 text, but timestamps are what it accepts everywhere, searches included.
    delta = _aware(value) - datetime(1970, 1, 1, tzinfo=UTC)
    return str(round(delta.total_seconds() * 1000))


def _aware(value: datetime) -> datetime:
    if value.tzinfo is None:
        raise ValueError("naive datetimes are ambiguous, use a timezone-aware one")
    return value


def _decode_date(raw: str) -> date:
    return _decode_datetime(raw).date()


def _encode_date(value: date) -> str:
    return _encode_datetime(datetime(value.year, value.month, value.day, tzinfo=UTC))


def _encode_bool(value: bool) -> str:
    return "true" if value else "false"


_CODECS: dict[Any, Codec] = {
    str: Codec(str),
    int: Codec(_decode_int),
    float: Codec(float),
    Decimal: Codec(Decimal),
    bool: Codec(_decode_bool, _encode_bool),
    date: Codec(_decode_date, _encode_date),
    datetime: Codec(_decode_datetime, _encode_datetime),
}


def codec_for(type_: Any) -> Codec:
    """Return the codec of a property type, or raise ``TypeError`` when it is not supported."""
    if codec := _CODECS.get(type_):
        return codec
    if isinstance(type_, type) and issubclass(type_, Enum):
        return Codec(type_, lambda value: str(type_(value).value))
    if get_origin(type_) is list:
        item = codec_for(*get_args(type_))
        return Codec(
            lambda raw: [item.decode(part) for part in raw.split(";") if part],
            lambda values: ";".join(item.encode(value) for value in values),
        )
    raise TypeError(f"unsupported property type: {type_!r}")
