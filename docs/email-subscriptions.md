# Email subscriptions

Read and record which emails people accept to receive. HubSpot calls this API "communication preferences".

```python
from hubwise import Client, SubscriptionChange

with Client("token") as hs:
    subscriptions = hs.email.subscriptions
    newsletter = next(item for item in subscriptions.types() if item.name == "Newsletter")

    subscriptions.update(
        SubscriptionChange(
            "jane@example.com",
            newsletter,
            "SUBSCRIBED",
            legal_basis="CONSENT_WITH_NOTICE",
            explanation="Ticked the box of the contact form",
        )
    )
    for status in subscriptions.get("jane@example.com").statuses:
        print(status.subscription_name, status.status, status.updated_at)
```

- A choice belongs to an email address, not to a contact. Recording one does not create a contact.
- The ID of a subscription type differs from one account to another. In a script that runs on both a sandbox and a production account, find the type by name.

## Scopes

| Methods | Scope |
| --- | --- |
| `types`, `get`, `opt_out_status` | `communication_preferences.read` |
| `update`, `unsubscribe_from_all` | `communication_preferences.write` |
| `get_many`, `opt_out_status_many` | `communication_preferences.statuses.batch.read` |
| `update_many`, `unsubscribe_from_all_many` | `communication_preferences.statuses.batch.write` |

The scopes of the batch methods need Marketing Hub Enterprise.

## Subscribe and unsubscribe

`SubscriptionChange` takes an email, a subscription type or its ID, and a status: `SUBSCRIBED`, `UNSUBSCRIBED` or `NOT_SPECIFIED`. HubSpot requires `legal_basis` and `explanation` if data privacy is turned on in the account.

`update` records one change, and `update_many` any number of them:

```python
from hubwise import Client, SubscriptionChange

with Client("token") as hs:
    changes = [
        SubscriptionChange("jane@example.com", "39644612", "SUBSCRIBED"),
        SubscriptionChange("joe@example.com", "39644612", "UNSUBSCRIBED"),
    ]
    result = hs.email.subscriptions.update_many(changes)
    for failure in result.failed:
        print(failure.message, failure.inputs)
```

If several changes are about the same email and the same type, only the last one is sent.

:::warning

Subscribing someone who opted out of all emails cancels this opt-out, and HubSpot does not refuse it. Check [who opted out](#opt-out-of-all-emails) first if your data may be older than their choice. When it happens, the `outcome` of the result is `RESUBSCRIBE_OCCURRED`.

:::

## Read the choices of people

`get` returns a `Subscriber`, with one status per subscription type. `get_many` does the same for many emails:

```python
from hubwise import Client

with Client("token") as hs:
    result = hs.email.subscriptions.get_many(["jane@example.com", "joe@example.com"])
    for person in result.succeeded:
        print(person.email, [status.status for status in person.statuses])
```

`statuses` is empty if HubSpot has no choice for this email. An invalid email is in `result.failed`.

## Opt out of all emails

```python
from hubwise import Client

with Client("token") as hs:
    subscriptions = hs.email.subscriptions
    subscriptions.unsubscribe_from_all("jane@example.com")
    subscriptions.unsubscribe_from_all_many(["joe@example.com", "ann@example.com"]).raise_for_failures()

    if subscriptions.opt_out_status("jane@example.com").opted_out:
        print("Jane does not want any email")

    result = subscriptions.opt_out_status_many(["jane@example.com", "joe@example.com"])
    print([person.email for person in result.succeeded if person.opted_out])
```

`unsubscribe_from_all` returns the statuses that it changed: there are none if the person had already opted out.

## Batches

The methods that end with `_many` send up to 100 people per request, and work like the other [batch methods](batches.md): check the result. Emails are compared without regard to case. Results of the methods that take emails hold them as you wrote them.

## Brands

With HubSpot's Brands add-on, pass `brand_id` to look at one brand, or to opt someone out of its emails only. Without it, `opted_out` is true if the person opted out of one brand at least, and `opt_outs` tells which. The changes of `update` do not need it, as a subscription type belongs to a brand.
