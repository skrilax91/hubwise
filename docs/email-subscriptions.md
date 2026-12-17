# Email subscriptions

Read and record which emails people accept to receive. HubSpot calls this API "communication preferences". A choice belongs to an email address, not to a contact.

The token needs `communication_preferences.read` and `communication_preferences.write`. The methods that end with `_many` also need `communication_preferences.statuses.batch.read` or `.write`, which only Marketing Hub Enterprise offers.

## Subscribe and unsubscribe

Find the subscription type by name, as its ID differs from one account to another. Then record the choice. HubSpot requires a legal basis and an explanation if data privacy is turned on in the account:

```python
from hubwise import Client, SubscriptionChange

with Client("token") as hs:
    subscriptions = hs.email.subscriptions
    newsletter = next(item for item in subscriptions.types() if item.name == "Newsletter")

    subscriptions.update(
        SubscriptionChange("jane@example.com", newsletter, "SUBSCRIBED", "CONSENT_WITH_NOTICE", "Contact form")
    )
```

The status and the legal basis are checked by type checkers. To annotate your own code, import `SubscriptionState` and `LegalBasis` from `hubwise`.

`update_many` records any number of changes, 100 per request, and works like the other [batch methods](batches.md). If you pass two different changes for the same email and type, hubwise cannot know which one is right: neither is sent, and both are in `result.failed`.

```python
from hubwise import Client, SubscriptionChange

with Client("token") as hs:
    result = hs.email.subscriptions.update_many(
        [
            SubscriptionChange("jane@example.com", "39644612", "SUBSCRIBED"),
            SubscriptionChange("joe@example.com", "39644612", "UNSUBSCRIBED"),
        ]
    )
    result.raise_for_failures()
```

:::warning

Subscribing someone who opted out of all emails cancels the opt-out, and HubSpot does not refuse it. The result then has `outcome == "RESUBSCRIBE_OCCURRED"`.

:::

## Read the choices

`get` returns the status of each subscription type for one email. It raises `NotFoundError` if HubSpot has no choice for this email. `get_many` reports such emails in `result.failed`, with the category `OBJECT_NOT_FOUND`:

```python
from hubwise import Client

with Client("token") as hs:
    for status in hs.email.subscriptions.get("jane@example.com").statuses:
        print(status.subscription_name, status.status)

    result = hs.email.subscriptions.get_many(["jane@example.com", "joe@example.com"])
    for person in result.succeeded:
        print(person.email, len(person.statuses))
```

## Opt out of all emails

`unsubscribe_from_all` refuses every email for someone, and returns the statuses it changed. `opt_out_status` tells whether someone did. Their `_many` versions take many emails. HubSpot says nothing about the emails it does not know: `opt_out_status_many` lists them in `result.unanswered`.

```python
from hubwise import Client

with Client("token") as hs:
    subscriptions = hs.email.subscriptions
    subscriptions.unsubscribe_from_all("jane@example.com")

    if subscriptions.opt_out_status("jane@example.com").opted_out:
        print("Jane does not want any email")
```

With HubSpot's Brands add-on, pass `brand_id` to work on one brand only.
