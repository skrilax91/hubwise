import base64
import hashlib
import hmac
import json
import time
from datetime import UTC, datetime
from typing import Any

import pytest

from hubwise import HubwiseError, InvalidSignatureError, WebhookDecodeError, read_webhook, verify_request

SECRET = "secret"
URL = "https://example.com/hubspot"


def sign(body: bytes, *, url: str = URL, method: str = "POST", age: float = 0, secret: str = SECRET) -> dict[str, str]:
    """Sign like HubSpot. ``url`` is the address once decoded."""
    timestamp = str(round((time.time() - age) * 1000))
    digest = hmac.digest(secret.encode(), method.encode() + url.encode() + body + timestamp.encode(), hashlib.sha256)
    return {"X-HubSpot-Signature-v3": base64.b64encode(digest).decode(), "X-HubSpot-Request-Timestamp": timestamp}


def event(**fields: Any) -> dict[str, Any]:
    return {
        "eventId": 1,
        "subscriptionId": 2,
        "portalId": 3,
        "appId": 4,
        "occurredAt": 1752613920733,
        "subscriptionType": "object.creation",
        "attemptNumber": 0,
        **fields,
    }


def read(*events: Any) -> Any:
    body = json.dumps(events).encode()
    return read_webhook(SECRET, url=URL, headers=sign(body), body=body)


def test_example_of_the_hubspot_documentation(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(time, "time", lambda: 1752613923.0)
    body = (
        b'[{"eventId":531833541,"subscriptionId":3923621,"portalId":48807704,"appId":16111050,'
        b'"occurredAt":1752613920733,"subscriptionType":"contact.creation","attemptNumber":0,'
        b'"objectId":138017612137,"changeFlag":"CREATED","changeSource":"CRM_UI","sourceId":"userId:76023669"}]'
    )
    [created] = read_webhook(
        "cfc68c0b-4b4e-4ef8-b764-95350e4ea479",
        url="https://webhook.site/335453f5-94b3-49d9-b684-a55354d4b8df",
        headers={
            "X-HubSpot-Signature-v3": "gbj1XPRvUt0noT7i7fXfTzOD4sLzQmf0VT28ZYq0EYg=",
            "X-HubSpot-Request-Timestamp": "1752613922216",
        },
        body=body,
    )
    assert (created.type, created.object_type, created.object_id) == ("contact.creation", "contact", "138017612137")
    assert (created.id, created.account_id, created.app_id) == ("531833541", "48807704", "16111050")
    assert created.occurred_at == datetime(2025, 7, 15, 21, 12, 0, 733000, UTC)
    assert created.raw["changeFlag"] == "CREATED"


def test_header_names_ignore_case() -> None:
    headers = {name.lower(): value for name, value in sign(b"{}").items()}
    verify_request(SECRET, method="post", url=URL, headers=headers, body=b"{}")


def test_query_string_is_decoded_like_hubspot_does() -> None:
    headers = sign(b"", method="GET", url=f"{URL}/a%2Fb?email=a@b.c&next=/x?y&space=%20&percent=%25")
    sent = f"{URL}/a%2Fb?email=a%40b.c&next=%2Fx%3Fy&space=%20&percent=%25#top"
    verify_request(SECRET, method="GET", url=sent, headers=headers, body=b"")


@pytest.mark.parametrize(
    "change",
    [
        {"method": "PUT"},
        {"url": "http://example.com/hubspot"},
        {"url": URL + "?a=1"},
        {"body": b"[ ]"},
        {"client_secret": "other"},
    ],
)
def test_any_difference_is_refused(change: dict[str, Any]) -> None:
    request: dict[str, Any] = {
        "client_secret": SECRET,
        "method": "POST",
        "url": URL,
        "headers": sign(b"[]"),
        "body": b"[]",
    }
    verify_request(**request)
    with pytest.raises(InvalidSignatureError, match="does not match"):
        verify_request(**{**request, **change})


@pytest.mark.parametrize("name", ["X-HubSpot-Signature-v3", "X-HubSpot-Request-Timestamp"])
@pytest.mark.parametrize("value", [None, "", "é", "1_000", "nan"])
def test_damaged_headers_are_refused(name: str, value: str | None) -> None:
    headers = sign(b"[]")
    if value is None:
        del headers[name]
    else:
        headers[name] = value
    with pytest.raises(InvalidSignatureError):
        verify_request(SECRET, method="POST", url=URL, headers=headers, body=b"[]")


def test_old_requests_are_refused() -> None:
    verify_request(SECRET, method="POST", url=URL, headers=sign(b"[]", age=290), body=b"[]")
    with pytest.raises(InvalidSignatureError, match="too old"):
        verify_request(SECRET, method="POST", url=URL, headers=sign(b"[]", age=310), body=b"[]")


def test_empty_secret_is_refused() -> None:
    # Anyone could sign with an empty secret, for example when the configuration is missing.
    with pytest.raises(ValueError, match="client secret"):
        verify_request("", method="POST", url=URL, headers=sign(b"[]", secret=""), body=b"[]")


def test_property_change() -> None:
    [change] = read(
        event(
            subscriptionType="object.propertyChange",
            objectTypeId="0-1",
            objectId=12,
            propertyName="city",
            propertyValue="Lyon",
            attemptNumber=2,
        )
    )
    assert (change.object_type, change.object_id, change.attempt) == ("0-1", "12", 2)
    assert (change.property_name, change.property_value) == ("city", "Lyon")


def test_association_change_keeps_its_own_fields() -> None:
    [change] = read(
        event(
            subscriptionType="object.associationChange",
            changeSource="API",
            associationType="CONTACT_TO_CONTACT",
            associationCategory="HUBSPOT_DEFINED",
            associationTypeId=449,
            fromObjectId=1,
            fromObjectTypeId="0-1",
            toObjectId=2,
            toObjectTypeId="0-1",
            associationRemoved=False,
            isPrimaryAssociation=False,
        )
    )
    assert change.object_id is None
    assert change.object_type is None
    assert (change.raw["fromObjectId"], change.raw["toObjectId"]) == (1, 2)


def test_cleared_property() -> None:
    [change] = read(event(subscriptionType="object.propertyChange", propertyName="city", propertyValue=""))
    assert change.property_value == ""


def test_no_event() -> None:
    assert read() == []


@pytest.mark.parametrize("body", [b"", b"{}", b"[1]", b"[{}]", b'["\xff"]'])
def test_unexpected_body(body: bytes) -> None:
    with pytest.raises(WebhookDecodeError) as error:
        read_webhook(SECRET, url=URL, headers=sign(body), body=body)
    assert isinstance(error.value, HubwiseError)


def test_signature_is_checked_before_the_body() -> None:
    with pytest.raises(InvalidSignatureError):
        read_webhook(SECRET, url=URL, headers={}, body=b"not json")
