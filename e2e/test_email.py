"""Email subscriptions. HubSpot keeps the choices of an email for good, so each run uses new ones."""

import pytest

from hubwise import BadRequestError, Client, SubscriptionChange, SubscriptionType


@pytest.fixture
def newsletter(hs: Client) -> SubscriptionType:
    return next(item for item in hs.email.subscriptions.types() if item.active and not item.internal)


def test_one_person(hs: Client, unique: str, newsletter: SubscriptionType) -> None:
    subscriptions, email = hs.email.subscriptions, f"{unique}@example.com"
    assert subscriptions.get(email).statuses == ()
    assert not subscriptions.opt_out_status(email).opted_out

    accept = SubscriptionChange(email, newsletter, "SUBSCRIBED", "CONSENT_WITH_NOTICE", "Test")
    saved = subscriptions.update(accept)
    assert (saved.subscription_id, saved.status, saved.explanation) == (newsletter.id, "SUBSCRIBED", "Test")
    assert saved.outcome == "REQUESTED_CHANGE_OCCURRED"

    changed = subscriptions.unsubscribe_from_all(email)
    assert newsletter.id in {item.subscription_id for item in changed.statuses}
    assert subscriptions.opt_out_status(email).opted_out
    assert {item.status for item in subscriptions.get(email).statuses} == {"UNSUBSCRIBED"}

    assert subscriptions.update(accept).outcome == "RESUBSCRIBE_OCCURRED"
    assert not subscriptions.opt_out_status(email).opted_out

    with pytest.raises(BadRequestError):
        subscriptions.get("not an email")


def test_many_people(hs: Client, unique: str, newsletter: SubscriptionType) -> None:
    subscriptions = hs.email.subscriptions
    emails = [f"{unique}-{i}@example.com" for i in range(101)]
    changes = [SubscriptionChange(email.upper(), newsletter, "SUBSCRIBED") for email in emails]
    wrong = [SubscriptionChange("nope", newsletter, "SUBSCRIBED"), SubscriptionChange(emails[0], "1", "SUBSCRIBED")]
    result = subscriptions.update_many([*changes, *wrong])
    assert len(result.succeeded) == 101
    assert {failure.inputs for failure in result.failed} == {(change,) for change in wrong}

    never_seen = f"{unique}-new@example.com"
    read = subscriptions.get_many([*emails, never_seen, "nope"])
    assert {item.email for item in read.succeeded if item.statuses} == set(emails)
    assert [item.email for item in read.succeeded if not item.statuses] == [never_seen]
    assert [failure.inputs for failure in read.failed] == [("nope",)]

    gone = subscriptions.unsubscribe_from_all_many([*emails[:2], "nope"])
    assert [item.email for item in gone.succeeded] == emails[:2]
    assert [failure.inputs for failure in gone.failed] == [("nope",)]

    opt_outs = subscriptions.opt_out_status_many([*emails[:3], never_seen, "nope"])
    assert {item.email: item.opted_out for item in opt_outs.succeeded} == {
        emails[0]: True,
        emails[1]: True,
        emails[2]: False,
        never_seen: False,
    }
    assert [failure.inputs for failure in opt_outs.failed] == [("nope",)]
