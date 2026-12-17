# Records

Pass a [model](models.md) to `hs.objects` to read and write its records. `contacts` below works the same way for every object type.

```python
from hubwise import Client, Contact

with Client("token") as hs:
    contacts = hs.objects(Contact)

    jane = contacts.create(Contact(email="jane@example.com", firstname="Jane"))

    jane.lastname = "Doe"
    contacts.update(jane)  # sends the last name, and nothing else

    contacts.archive(jane)
```

| To | Use |
| --- | --- |
| read one record | `get(id)`, or `get(value, key=Contact.email)` with a unique property |
| read all of them | `list()`, with an optional `limit`. Pages are fetched as you iterate |
| read those that match filters | [`search(...)`](search.md) |
| write one record | `create(contact)`, `update(contact)`, `archive(contact)` |
| read or write many | the [batch methods](batches.md), such as `get_many` and `upsert_many` |

- `create` fills the object you pass with its ID, and returns it. To link it to other records at once, see [associations](associations.md#create-a-record-with-its-links).
- `update` sends nothing when the object has no [changes](models.md#changes).
- To update a record without reading it first, build it with its ID: `contacts.update(Contact(id="123", firstname="Jane"))`.
- `archive` also takes an ID. The record goes to the recycle bin.

## Update from another source

When your data comes from a file or another system, you do not need to find out what changed. Read the records, assign every value, and hubwise sends only the differences:

```python
from hubwise import Client, Contact

# Your data, by HubSpot ID
rows = {
    "123": {"first_name": "Jane", "mobile": "0102030405"},
    "456": {"first_name": "Joe", "mobile": "0607080910"},
}

with Client("token") as hs:
    contacts = hs.objects(Contact)
    found = contacts.get_many(rows)
    for contact in found.succeeded:
        row = rows[contact.ref.id]
        contact.firstname = row["first_name"]
        contact.phone = row["mobile"]

    result = contacts.update_many(found.succeeded)  # skips the unchanged ones
```

- Check `found.failed` and `result.failed`, as for any [batch](batches.md#handle-failures).
- **`None` clears the value in HubSpot.** If a value missing from your data must not erase anything, do not assign it.
- A merged record comes back with its current ID. If that can happen, use `rows.get(contact.ref.id)` and handle the missing ones.
- To see what is about to change, read `contact.changes`.

If you only know the names of the properties at runtime, request them and assign them between brackets, as text:

```python
from hubwise import Client, Contact

values = {"firstname": "Jane", "favorite_color": "blue"}

with Client("token") as hs:
    contacts = hs.objects(Contact, properties=values)
    contact = contacts.get("123")
    for name, value in values.items():
        contact[name] = value
    contacts.update(contact)
```

A property that was not requested always counts as changed. Brackets accept any name, so HubSpot is the one that refuses a misspelled property.

Reading first costs a request for 100 records. Skip it if most records change, or if you already know what did: build the objects with their ID and give them to `update_many`. To match on a unique property instead, and create the missing records, use [`upsert_many`](batches.md). Both send every value you set.

## Archived records

HubSpot keeps archived records in its recycle bin for 90 days. Read them with `archived=True`:

```python
from datetime import UTC, datetime, timedelta

from hubwise import Client, Contact

with Client("token") as hs:
    contacts = hs.objects(Contact)
    since = datetime.now(UTC) - timedelta(days=1)
    for contact in contacts.list(archived=True):
        if contact.archived_at and contact.archived_at >= since:
            print(contact.id, "was archived")

    contact = contacts.get("123", archived=True)
    print(contact.archived, contact.archived_at)
```

- `list` gives **only** the archived records. HubSpot cannot filter or sort them by date, so read them all to find the recent ones. A record appears about 10 seconds after it was archived: if you look for new ones regularly, go back a few minutes before your last run.
- `get` and `get_many` find **both** the archived records and the others: check `archived`. They take IDs only, not a `key`.
- A merged record is not archived: it is not in `list(archived=True)`, and `get` returns the record it was merged into.
- `search` never finds archived records.

## Property history

Read every value that a property had, the latest one first:

```python
from hubwise import Client, Deal

with Client("token") as hs:
    deals = hs.objects(Deal)
    for version in deals.history("123", Deal.stage):
        print(version.changed_at, version.value, version.source, version.user_id)

    result = deals.history_many(["123", "456"], Deal.stage)
    for deal_id, versions in result.succeeded:
        print(deal_id, len(versions))
```

- Give objects or IDs. `history_many` works like any other [batch](batches.md), with 50 records per request.
- `value` has the type of the property, and is `None` when it was cleared. It is decoded when you read it: an old choice that your enum does not have raises `PropertyDecodeError`, but `raw` always gives the text.
- `source` tells what made the change, such as `CRM_UI`, `INTEGRATION` or `MERGE_OBJECTS`. `user_id` is the user, if HubSpot gives it. It matches `owner.user_id`, not `owner.id`.
- The history is empty if the property never had a value, and also if it does not exist.
- For a merged record, `history_many` gives its current ID, not the old one you passed.

## Merge duplicates

```python
from hubwise import Client, Contact

with Client("token") as hs:
    contacts = hs.objects(Contact)
    merged = contacts.merge("456", into="123")  # IDs or objects
    print(merged.id)
    jane = contacts.get(merged.id)
```

**A merge cannot be undone.** HubSpot mostly keeps the values of `into`, and takes those of the duplicate where it has none. [Some properties have their own rules](https://knowledge.hubspot.com/records/merge-records), such as the lifecycle stage.

- **Always store the ID that `merge` returns.** It is a new one until March 1, 2027. From then on, HubSpot [keeps the ID of `into`](https://developers.hubspot.com/changelog/breaking-change-primary-record-id-now-preserved-after-merge).
- Reading or updating an old ID still works, but [its associations do not follow](associations.md#many-links).
- `merge` returns a reference and not the record, because HubSpot can answer with values that are not final. Objects you pass are left as they are, and their unsent changes are not sent.
- A record that was already merged into another is refused with a `BadRequestError`: use its current ID.
