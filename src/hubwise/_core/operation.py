"""An operation is a request plus the way to read its response. It performs no I/O."""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import quote

import msgspec

from hubwise.errors import ResponseDecodeError
from hubwise.ratelimit import Bucket

__all__ = ["FileSource", "Operation", "Request", "Upload", "decode_json", "decoder", "discard", "segment", "upload"]

type FileSource = str | Path | bytes

_IDEMPOTENT_METHODS = frozenset({"GET", "HEAD", "PUT", "PATCH", "DELETE"})


@dataclass(frozen=True, slots=True)
class Upload:
    """A file to send. A path is read while it is sent, so a large file never fills the memory."""

    field: str
    name: str
    content: bytes | Path


@dataclass(frozen=True, slots=True, kw_only=True)
class Request:
    method: str
    path: str
    params: Mapping[str, str] | None = None
    json: Any = None
    # Sent as multipart when there are files, else URL-encoded.
    form: Mapping[str, str] | None = None
    files: Sequence[Upload] = ()
    bucket: Bucket = "default"
    # ``None`` derives it from the method. POST calls that are safe to repeat set it explicitly.
    idempotent: bool | None = None
    # A conflict (409) is temporary: HubSpot did nothing, and will accept the same request later.
    retry_conflict: bool = False
    # ``path`` is a full URL that HubSpot signed. It may be on another host, so the token is never sent to it.
    signed_url: bool = False

    @property
    def can_repeat(self) -> bool:
        return self.method in _IDEMPOTENT_METHODS if self.idempotent is None else self.idempotent


@dataclass(frozen=True, slots=True)
class Operation[T]:
    request: Request
    decode: Callable[[bytes], T]


def upload(field: str, source: FileSource, name: str | None) -> Upload:
    """Describe a file to send, given by its path or by its content."""
    if isinstance(source, bytes):
        if name is None:
            raise TypeError("a file given as bytes needs a name")
        return Upload(field, name, source)
    path = Path(source)
    return Upload(field, name or path.name, path)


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
