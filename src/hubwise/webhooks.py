"""Webhooks: check that a request comes from HubSpot, and read its events."""

import base64
import hashlib
import hmac
import re
import time
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

import msgspec

from hubwise.errors import InvalidSignatureError, WebhookDecodeError

__all__ = ["WebhookEvent", "read_webhook", "verify_request"]

_SIGNATURE = "x-hubspot-signature-v3"
_TIMESTAMP = "x-hubspot-request-timestamp"
_MAX_AGE = timedelta(minutes=5)
# HubSpot signs the URL with these characters decoded in its query string, and only these.
_DECODED = {
    "%3A": ":",
    "%2F": "/",
    "%3F": "?",
    "%40": "@",
    "%21": "!",
    "%24": "$",
    "%27": "'",
    "%28": "(",
    "%29": ")",
    "%2A": "*",
    "%2C": ",",
    "%3B": ";",
}
_ENCODED = re.compile("|".join(_DECODED))


@dataclass(frozen=True, slots=True, kw_only=True)
class WebhookEvent:
    """Something that happened in a HubSpot account."""

    type: str
    """For example ``object.propertyChange``, or ``contact.creation`` in the older format."""
    id: str
    """HubSpot does not guarantee that it is unique."""
    account_id: str
    occurred_at: datetime
    """When the event happened, in UTC. Events may arrive in another order."""
    object_type: str | None = None
    """Type of the record: an ID such as ``0-1``, or a name such as ``contact`` in the older format."""
    object_id: str | None = None
    """ID of the record. Association events have none: see ``raw``."""
    property_name: str | None = None
    property_value: str | None = None
    """New value, as text. Empty if the property was cleared."""
    app_id: str | None = None
    attempt: int = 0
    """0 for the first delivery, then 1 more each time HubSpot sends the event again."""
    raw: Mapping[str, Any] = field(repr=False)
    """The event as HubSpot sent it, with the fields that only exist for some types."""


class _Event(msgspec.Struct, rename="camel", kw_only=True):
    subscription_type: str
    event_id: int | str
    portal_id: int | str
    occurred_at: int
    object_type_id: str | None = None
    object_id: int | str | None = None
    property_name: str | None = None
    property_value: str | None = None
    app_id: int | str | None = None
    attempt_number: int = 0


def verify_request(client_secret: str, *, method: str, url: str, headers: Mapping[str, str], body: bytes) -> None:
    """Raise :class:`InvalidSignatureError` unless HubSpot signed this request less than 5 minutes ago.

    ``url`` is the full address that HubSpot called, with its query string. ``body`` is the body as received.
    """
    if not client_secret:
        raise ValueError("the client secret of the app is required")
    received = {name.lower(): value for name, value in headers.items()}
    signature, timestamp = received.get(_SIGNATURE), received.get(_TIMESTAMP)
    if not signature or not timestamp:
        raise InvalidSignatureError("the request has no HubSpot signature")
    signed = b"".join((method.upper().encode(), _signed_url(url).encode(), body, timestamp.encode()))
    expected = base64.b64encode(hmac.digest(client_secret.encode(), signed, hashlib.sha256))
    if not hmac.compare_digest(expected, signature.encode()):
        raise InvalidSignatureError(
            "the signature does not match: check the client secret, and that the URL is the one that HubSpot called"
        )
    # The timestamp is signed, so from here HubSpot wrote it.
    if time.time() - int(timestamp) / 1000 > _MAX_AGE.total_seconds():
        raise InvalidSignatureError("the request is too old: it may have been sent again by someone else")


def read_webhook(
    client_secret: str, *, url: str, headers: Mapping[str, str], body: bytes, method: str = "POST"
) -> list[WebhookEvent]:
    """Check that a webhook comes from HubSpot, like :func:`verify_request`, and return its events."""
    verify_request(client_secret, method=method, url=url, headers=headers, body=body)
    try:
        items = msgspec.json.decode(body, type=list[dict[str, Any]])
        return [_read(item) for item in items]
    except (msgspec.DecodeError, UnicodeDecodeError) as exc:
        raise WebhookDecodeError(f"cannot read the events sent by HubSpot: {exc}") from exc


def _read(item: dict[str, Any]) -> WebhookEvent:
    event = msgspec.convert(item, _Event)
    family = event.subscription_type.partition(".")[0]
    return WebhookEvent(
        type=event.subscription_type,
        id=str(event.event_id),
        account_id=str(event.portal_id),
        occurred_at=datetime.fromtimestamp(event.occurred_at / 1000, UTC),
        object_type=event.object_type_id or (family if family != "object" else None),
        object_id=_text(event.object_id),
        property_name=event.property_name,
        property_value=event.property_value,
        app_id=_text(event.app_id),
        attempt=event.attempt_number,
        raw=item,
    )


def _text(value: int | str | None) -> str | None:
    return None if value is None else str(value)


def _signed_url(url: str) -> str:
    path, mark, query = url.partition("#")[0].partition("?")
    return path + mark + _ENCODED.sub(lambda match: _DECODED[match[0]], query)
