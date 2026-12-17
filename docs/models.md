# Models

A model lists the HubSpot properties you work with. They are the only ones requested, so responses stay small.

```python
from datetime import date
from enum import StrEnum

from hubwise import Contact, CrmObject, Prop


class Fuel(StrEnum):
    PETROL = "petrol"
    ELECTRIC = "electric"


class Car(CrmObject, object_type="2-1234567"):
    plate: Prop[str]
    built_on: Prop[date]
    fuel: Prop[Fuel]
    seats: Prop[int] = Prop("number_of_seats")


class Lead(Contact):
    score: Prop[int] = Prop("lead_score")
```

- `object_type` is the name of the object in the API. For a custom object, it is its ID, such as `2-1234567`.
- An attribute has the name of its property, unless you pass another one to `Prop`.
- `Contact`, `Company`, `Deal` and `Ticket` come with common properties. Subclass them to add yours.

## Generate them from your account

Instead of writing the models by hand, let hubwise read the properties of your account:

```sh
export HUBSPOT_TOKEN=...
hubwise models --output hubspot_models.py
```

The file has a class for contacts, companies, deals, tickets and each custom object, with your custom properties and an enum for each list of choices:

```python
from enum import StrEnum

import hubwise
from hubwise import Prop


class ContactFavoriteColor(StrEnum):
    RED = "red"
    DARK_BLUE = "blue_2"  # Dark blue


class Contact(hubwise.Contact):
    """The contacts of the account."""

    favorite_color: Prop[ContactFavoriteColor]
```

| To | Run |
| --- | --- |
| choose the object types | `hubwise models contacts deals line_items` |
| choose the name of a class | `hubwise models Car=2-1234567` |
| add properties that HubSpot created | `hubwise models --include hs_lead_status --include jobtitle` |
| add all of them, except hidden ones | `hubwise models contacts --all` |
| use `str` instead of enums | `hubwise models --no-enums` |

- The token is only used to read. It needs read access to each object type, with scopes such as `crm.schemas.contacts.read`, and `crm.schemas.custom.read` for custom objects. Without arguments, objects it cannot read are skipped with a warning.
- Do not edit the file. Run the command again when your properties change, and put your own code in subclasses, in another file.
- A choice added in HubSpot afterwards raises `PropertyDecodeError` when you read it, until you generate the file again. Use `--no-enums` if your choices change often.
- `--all` asks HubSpot for hundreds of properties in each request. Prefer `--include`.

## Sandbox and production

The same models work on both accounts, except for custom objects: their ID, such as `2-1234567`, differs between accounts. Read it from your configuration, next to the token:

```python
import os

import hubspot_models  # the generated file
from hubwise import Client


class Car(hubspot_models.Car, object_type=os.environ["HUBSPOT_CAR_TYPE"]):
    """Our cars, in the sandbox or in production."""


with Client(os.environ["HUBSPOT_TOKEN"]) as hs:
    cars = hs.objects(Car).list(limit=10)
```

Use your own class everywhere, not the generated one. The ID of each object is in the generated file, so run `hubwise models` once with the token of each account to find it.

The content of the accounts can still differ:

- **Properties:** create them in both accounts before you write to them. [Copy them](account-settings.md#copy-properties-to-another-account) if some are missing.
- **Choices:** generate the models from the account that has them all, or use `--no-enums`.
- **Pipelines, stages and owners:** their IDs may differ. Find them by label or email instead of writing IDs in your code:

```python
from hubwise import Client, Deal

with Client("sandbox or production token") as hs:
    sales = next(pipeline for pipeline in hs.pipelines.list(Deal) if pipeline.label == "Sales")
    won = sales.stage("Closed won")
    owner = next(hs.owners.list(email="jane@example.com"))
    hs.objects(Deal).create(Deal(name="Renewal", pipeline=sales.id, stage=won.id, owner_id=owner.id))
```

## Types

| Python | HubSpot property |
| --- | --- |
| `str` | text, or an enumeration you do not want to type |
| `int`, `float`, `Decimal` | number |
| `bool` | checkbox |
| `date`, `datetime` | date, date and time (timezone-aware only) |
| an `Enum` | dropdown, radio |
| `list[str]`, `list[MyEnum]` | multiple checkboxes |

Any property can be empty, so reading one gives a value or `None`. A value that does not match its type raises `PropertyDecodeError`.

## Changes

Nothing is sent until you call the client. The object remembers what changed:

```python
from hubwise import Contact

contact = Contact(id="123")
contact.firstname = "Jane"
contact.phone = None  # clears the property

assert contact.changes == {"firstname": "Jane", "phone": None}
```

After a successful update, `changes` is empty again. After a failed one, it is untouched and you can retry.

Values inside a list are not tracked: assign a new list instead of using `append`.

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

## Undeclared properties

Use the HubSpot name between brackets to read or write the raw text of any property:

```python
from hubwise import Contact

contact = Contact(id="123")
contact["favorite_color"] = "blue"
```

## Choose the properties at runtime

Reads request the properties of the model. When you only know them at runtime, from a configuration for example, pass `properties`:

```python
from hubwise import Client, Contact

with Client("token") as hs:
    contacts = hs.objects(Contact, properties=[Contact.email, "favorite_color"])
    for contact in contacts.list():
        print(contact.email, contact["favorite_color"])
```

They replace those of the model, for every read made with `contacts`. A property of the model that is not in the list is `None`, even if it has a value in HubSpot. To add some instead, pass `[*Contact.property_names(), "favorite_color"]`.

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
