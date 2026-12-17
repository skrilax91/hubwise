"""Which emails people accept to receive."""

from datetime import UTC, datetime
from typing import Any

import pytest

from hubwise import (
    AsyncClient,
    BadRequestError,
    Client,
    OptOut,
    OptOutStatus,
    ResponseDecodeError,
    Subscriber,
    SubscriptionChange,
)

from .conftest import FakeHubSpot, reply

ROOT = "/communication-preferences/2026-09"
JANE, JOE, ANN = "jane@example.com", "joe@example.com", "ann@example.com"
NEWSLETTER = {
    "id": "44",
    "name": "Newsletter",
    "description": "News",
    "purpose": "Marketing",
    "communicationMethod": "Email",
    "isActive": True,
    "isDefault": False,
    "isInternal": False,
    "businessUnitId": 0,
    "createdAt": "2026-01-01T00:00:00Z",
    "updatedAt": "2026-01-01T00:00:00Z",
    "subscriptionTranslations": [{"languageCode": "fr", "name": "Lettre", "description": "", "createdAt": 0}],
}


def status(email: str, state: str = "SUBSCRIBED", id: int = 44, **more: Any) -> dict[str, Any]:
    return {
        "businessUnitId": 0,
        "channel": "EMAIL",
        "subscriberIdString": email,
        "subscriptionId": id,
        "subscriptionName": "Newsletter",
        "status": state,
        "source": "Public status API",
        "legalBasis": None,
        "timestamp": "2026-01-01T00:00:00Z",
        **more,
    }


def wide(**more: Any) -> dict[str, Any]:
    return {"wideStatusType": "PORTAL_WIDE", "status": "UNSUBSCRIBED", "timestamp": "2026-01-01T00:00:00Z", **more}


def error(message: str, category: str = "VALIDATION_ERROR", **context: list[str]) -> dict[str, Any]:
    return {"status": "error", "category": category, "message": message, "context": context}


def unseen(email: str) -> dict[str, Any]:
    return error("Subscriber ID does not exist", "OBJECT_NOT_FOUND", subscriberIdString=[email])


def invalid(email: str) -> dict[str, Any]:
    return error("Invalid email address", subscriberIdString=[email])


def test_types(client: Client, hubspot: FakeHubSpot) -> None:
    hubspot.script(reply(json={"results": [NEWSLETTER]}), reply(json={"results": []}))
    [newsletter] = client.email.subscriptions.types()
    assert (newsletter.id, newsletter.name, newsletter.active, newsletter.brand_id) == ("44", "Newsletter", True, "0")
    assert [(item.language_code, item.name) for item in newsletter.translations] == [("fr", "Lettre")]
    assert hubspot.path() == f"{ROOT}/definitions"
    assert dict(hubspot.requests[0].url.params) == {"includeTranslations": "true"}
    assert client.email.subscriptions.types(brand_id="7") == []
    assert hubspot.requests[1].url.params["businessUnitId"] == "7"


def test_get(client: Client, hubspot: FakeHubSpot) -> None:
    hubspot.script(
        reply(json={"results": [status(JANE, legalBasis="NON_GDPR", legalBasisExplanation="why")]}),
        reply(json={"results": [], "errors": [unseen(JOE)], "numErrors": 1}),
    )
    jane = client.email.subscriptions.get(JANE)
    [choice] = jane.statuses
    assert (choice.subscription_id, choice.status, choice.legal_basis) == ("44", "SUBSCRIBED", "NON_GDPR")
    assert (choice.explanation, choice.outcome) == ("why", None)
    assert hubspot.path() == f"{ROOT}/statuses/jane%40example.com"
    assert dict(hubspot.requests[0].url.params) == {"channel": "EMAIL"}
    assert client.email.subscriptions.get(JOE) == Subscriber(JOE)


def test_get_many(client: Client, hubspot: FakeHubSpot) -> None:
    hubspot.script(
        reply(
            json={
                "results": [{"subscriberIdString": JANE, "statuses": [status(JANE)]}],
                "errors": [unseen(JOE), invalid("nope")],
            }
        )
    )
    result = client.email.subscriptions.get_many(["Jane@Example.com", JOE, "nope", ANN], brand_id="7")
    assert hubspot.path() == f"{ROOT}/statuses/batch/read"
    assert hubspot.body() == {"inputs": ["Jane@Example.com", JOE, "nope", ANN]}
    assert dict(hubspot.requests[0].url.params) == {"channel": "EMAIL", "businessUnitId": "7"}
    # Emails are given back as they were written, and those that HubSpot never saw are not a failure.
    assert [(item.email, len(item.statuses)) for item in result.succeeded] == [("Jane@Example.com", 1), (JOE, 0)]
    assert [failure.inputs for failure in result.failed] == [("nope",), (ANN,)]
    assert result.unanswered == [ANN]


def test_batches_hold_100_people(client: Client, hubspot: FakeHubSpot) -> None:
    hubspot.script(reply(json={"results": []}), reply(json={"results": []}))
    emails = [f"{i}@example.com" for i in range(101)]
    result = client.email.subscriptions.opt_out_status_many([*emails, "0@EXAMPLE.com"])
    assert len(result.succeeded) == 101
    assert [len(hubspot.body(index)["inputs"]) for index in range(2)] == [100, 1]


def test_update(client: Client, hubspot: FakeHubSpot, sleeps: list[float]) -> None:
    hubspot.script(
        reply(json={"results": [NEWSLETTER]}),
        reply(503),
        reply(json={"results": [status(JANE, setStatusSuccessReason="RESUBSCRIBE_OCCURRED")]}),
        reply(json={"results": [status(JANE, "UNSUBSCRIBED")]}),
        reply(json={"results": []}),
        reply(400, invalid("nope")),
    )
    subscriptions = client.email.subscriptions
    [newsletter] = subscriptions.types()
    change = SubscriptionChange(JANE, newsletter, "SUBSCRIBED", "CONSENT_WITH_NOTICE", "Form")
    assert subscriptions.update(change).outcome == "RESUBSCRIBE_OCCURRED"
    assert hubspot.path() == f"{ROOT}/statuses/jane%40example.com"
    assert hubspot.body() == {
        "channel": "EMAIL",
        "subscriptionId": 44,
        "statusState": "SUBSCRIBED",
        "legalBasis": "CONSENT_WITH_NOTICE",
        "legalBasisExplanation": "Form",
    }
    assert subscriptions.update(SubscriptionChange(JANE, "44", "UNSUBSCRIBED")).status == "UNSUBSCRIBED"
    assert hubspot.body() == {"channel": "EMAIL", "subscriptionId": 44, "statusState": "UNSUBSCRIBED"}
    with pytest.raises(ResponseDecodeError, match="confirm"):
        subscriptions.update(SubscriptionChange(JANE, "44", "UNSUBSCRIBED"))
    with pytest.raises(BadRequestError):
        subscriptions.update(SubscriptionChange("nope", "44", "UNSUBSCRIBED"))


def test_update_many(client: Client, hubspot: FakeHubSpot) -> None:
    unknown = error("Subscription does not exist", subscriptionId=["1"])
    hubspot.script(
        reply(json={"results": [status(JANE), status(JANE, id=45)], "errors": [unknown, unknown, invalid("nope")]})
    )
    changes = [
        SubscriptionChange("JANE@example.com", "44", "SUBSCRIBED"),
        SubscriptionChange(JANE, "45", "SUBSCRIBED"),
        SubscriptionChange(JANE, "1", "SUBSCRIBED"),
        SubscriptionChange(JOE, "1", "SUBSCRIBED"),
        SubscriptionChange("nope", "44", "SUBSCRIBED"),
        SubscriptionChange(ANN, "44", "SUBSCRIBED"),
    ]
    result = client.email.subscriptions.update_many(changes)
    assert hubspot.path() == f"{ROOT}/statuses/batch/write"
    assert hubspot.body()["inputs"][1] == {
        "channel": "EMAIL",
        "subscriptionId": 45,
        "statusState": "SUBSCRIBED",
        "subscriberIdString": JANE,
    }
    assert [item.subscription_id for item in result.succeeded] == ["44", "45"]
    assert [failure.inputs for failure in result.failed] == [(changes[2], changes[3]), (changes[4],), (changes[5],)]
    assert result.unanswered == [changes[5]]


def test_the_last_change_wins(client: Client, hubspot: FakeHubSpot) -> None:
    hubspot.script(reply(json={"results": [status(JANE, "UNSUBSCRIBED")]}))
    before = SubscriptionChange(JANE, "44", "SUBSCRIBED")
    after = SubscriptionChange("Jane@example.com", "44", "UNSUBSCRIBED")
    assert client.email.subscriptions.update_many([before, after]).ok
    [sent] = hubspot.body()["inputs"]
    assert sent["statusState"] == "UNSUBSCRIBED"


def test_an_error_about_nobody_in_particular(client: Client, hubspot: FakeHubSpot) -> None:
    hubspot.script(reply(json={"results": [status(JANE)], "errors": [error("Something else")]}))
    changes = [SubscriptionChange(email, "44", "SUBSCRIBED") for email in (JANE, JOE)]
    [failure] = client.email.subscriptions.update_many(changes).failed
    assert (failure.message, failure.inputs) == ("Something else", (changes[1],))


def test_opt_out_status(client: Client, hubspot: FakeHubSpot) -> None:
    hubspot.script(
        reply(json={"results": [wide()]}),
        reply(json={"results": []}),
        reply(json={"results": [wide(status="SUBSCRIBED"), wide(businessUnitId=7)]}),
    )
    subscriptions = client.email.subscriptions
    jane = subscriptions.opt_out_status(JANE)
    when = datetime(2026, 1, 1, tzinfo=UTC)
    assert jane.opted_out
    assert jane.opt_outs == (OptOut(opted_out_at=when),)
    assert hubspot.path() == f"{ROOT}/statuses/jane%40example.com/unsubscribe-all"
    assert not subscriptions.opt_out_status(JOE).opted_out
    assert subscriptions.opt_out_status(ANN).opt_outs == (OptOut(brand_id="7", opted_out_at=when),)


def test_opt_out_status_many(client: Client, hubspot: FakeHubSpot) -> None:
    hubspot.script(
        reply(
            json={
                "results": [
                    {"subscriberIdString": JANE, "wideStatuses": [wide()]},
                    {"subscriberIdString": JOE, "wideStatuses": []},
                ],
                "errors": [invalid("nope")],
            }
        )
    )
    result = client.email.subscriptions.opt_out_status_many([JANE, JOE, ANN, "nope"])
    assert hubspot.path() == f"{ROOT}/statuses/batch/unsubscribe-all/read"
    assert [(item.email, item.opted_out) for item in result.succeeded] == [(JANE, True), (JOE, False), (ANN, False)]
    # Never tell that someone did not opt out when HubSpot gave an error about them.
    assert [failure.inputs for failure in result.failed] == [("nope",)]


def test_unsubscribe_from_all(client: Client, hubspot: FakeHubSpot) -> None:
    changed = {"subscriberIdString": JANE, "statuses": [status(JANE, "UNSUBSCRIBED")]}
    hubspot.script(
        reply(json={"results": [status(JANE, "UNSUBSCRIBED")]}),
        reply(json={"results": [changed, {"subscriberIdString": JOE, "statuses": None}], "errors": [invalid("nope")]}),
    )
    subscriptions = client.email.subscriptions
    assert [item.status for item in subscriptions.unsubscribe_from_all(JANE).statuses] == ["UNSUBSCRIBED"]
    assert (hubspot.requests[-1].method, hubspot.requests[-1].url.params["verbose"]) == ("POST", "true")
    result = subscriptions.unsubscribe_from_all_many([JANE, JOE, "nope"])
    assert hubspot.path() == f"{ROOT}/statuses/batch/unsubscribe-all"
    assert [(item.email, len(item.statuses)) for item in result.succeeded] == [(JANE, 1), (JOE, 0)]
    assert [failure.inputs for failure in result.failed] == [("nope",)]


async def test_async(aclient: AsyncClient, hubspot: FakeHubSpot) -> None:
    jane = {"subscriberIdString": JANE, "statuses": [status(JANE)], "wideStatuses": [wide()]}
    hubspot.script(
        reply(json={"results": [NEWSLETTER]}),
        reply(json={"results": [status(JANE)]}), reply(json={"results": [jane]}),
        reply(json={"results": [status(JANE)]}), reply(json={"results": [status(JANE)]}),
        reply(json={"results": [wide()]}), reply(json={"results": [jane]}),
        reply(json={"results": [status(JANE)]}), reply(json={"results": [jane]}),
    )  # fmt: skip
    subscriptions = aclient.email.subscriptions
    [newsletter] = await subscriptions.types()
    change = SubscriptionChange(JANE, newsletter, "SUBSCRIBED")
    assert len((await subscriptions.get(JANE)).statuses) == 1
    assert (await subscriptions.get_many([JANE])).ok
    assert (await subscriptions.update(change)).status == "SUBSCRIBED"
    assert (await subscriptions.update_many([change])).ok
    assert (await subscriptions.opt_out_status(JANE)).opted_out
    assert (await subscriptions.opt_out_status_many([JANE])).succeeded[0].opted_out
    assert (await subscriptions.unsubscribe_from_all(JANE)).email == JANE
    assert (await subscriptions.unsubscribe_from_all_many([JANE])).ok
    assert not OptOutStatus(JANE).opted_out
