"""An operation is a request plus the way to read its response. It performs no I/O."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote

import msgspec

from hubwise.errors import ResponseDecodeError
from hubwise.ratelimit import Bucket

__all__ = ["Operation", "Request", "decode_json", "decoder", "discard", "segment"]

_IDEMPOTENT_METHODS = frozenset({"GET", "HEAD", "PUT", "PATCH", "DELETE"})


@dataclass(frozen=True, slots=True, kw_only=True)
class Request:
    method: str
    path: str
    params: Mapping[str, str] | None = None
    json: Any = None
    form: Mapping[str, str] | None = None
    bucket: Bucket = "default"
    # ``None`` derives it from the method. POST calls that are safe to repeat set it explicitly.
    idempotent: bool | None = None

    @property
    def can_repeat(self) -> bool:
        return self.method in _IDEMPOTENT_METHODS if self.idempotent is None else self.idempotent


@dataclass(frozen=True, slots=True)
class Operation[T]:
    request: Request
    decode: Callable[[bytes], T]


def segment(value: str) -> str:
    """Escape one URL path segment."""
    if not value or value in {".", ".."}:
        raise ValueError(f"invalid path segment: {value!r}")
    return quote(value, safe="")


def decoder[T](type_: type[T]) -> Callable[[bytes], T]:
    """Build a function that decodes and validates a JSON body."""
    json_decoder = msgspec.json.Decoder(type_)

    def decode(content: bytes) -> T:
        try:
            return json_decoder.decode(content)
        except (msgspec.DecodeError, UnicodeDecodeError) as exc:
            raise ResponseDecodeError(f"unexpected response body: {exc}") from exc

    return decode


_decode_any = decoder(object)


def decode_json(content: bytes) -> Any:
    """Decode any JSON body. An empty body gives ``None``."""
    return _decode_any(content) if content else None


def discard(content: bytes) -> None:
    """Ignore the body."""
