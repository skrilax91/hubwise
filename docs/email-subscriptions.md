# Email subscriptions

Which emails people accept to receive. HubSpot calls this API "communication preferences".

```python
from hubwise import Client, SubscriptionChange

with Client("token") as hs:
    subscriptions = hs.email.subscriptions
    newsletter = next(item for item in subscriptions.types() if item.name == "Newsletter")

    subscriptions.update(
        SubscriptionChange("jane@example.com", newsletter, "SUBSCRIBED", "CONSENT_WITH_NOTICE", "Contact form")
    )
    for status in subscriptions.get("jane@example.com").statuses:
        print(status.subscription_name, status.status)

    if subscriptions.opt_out_status("jane@example.com").opted_out:
        print("Jane does not want any email")
```

| One person | Many people | Does | Scope |
| --- | --- | --- | --- |
| `types()` | | lists the subscription types | `communication_preferences.read` |
| `get` | `get_many` | reads the choices | `communication_preferences.read` |
| `update` | `update_many` | subscribes or unsubscribes | `communication_preferences.write` |
| `opt_out_status` | `opt_out_status_many` | tells who refused every email | `communication_preferences.read` |
| `unsubscribe_from_all` | `unsubscribe_from_all_many` | refuses every email for them | `communication_preferences.write` |

Methods for many people need Marketing Hub Enterprise and the scopes `communication_preferences.statuses.batch.read` or `.write`. They send 100 people per request and work like the other [batch methods](batches.md).

- A choice belongs to an email address, not to a contact.
- The ID of a subscription type differs from one account to another: find it by name.
- HubSpot requires a legal basis and an explanation if data privacy is turned on in the account.
- With the Brands add-on, pass `brand_id`.

:::warning

Subscribing someone who opted out of all emails cancels the opt-out, without any error. The result then has `outcome == "RESUBSCRIBE_OCCURRED"`.

:::

## Errors in batches

| Case | Where |
| --- | --- |
| Invalid email | `result.failed` |
| Email HubSpot has no choice for, in `get_many` | `result.failed`, with the category `OBJECT_NOT_FOUND` |
| Email HubSpot does not know, in `opt_out_status_many` | `result.unanswered` |
| Different changes for the same email and type in `update_many` | `result.failed`, none of them is sent |

`get` raises `NotFoundError` for an email that HubSpot has no choice for.
