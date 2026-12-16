# Models

A model lists the HubSpot properties you work with. They are the only ones requested, so responses stay small.

```python
from datetime import date
from enum import StrEnum

from hubwise import Contact, CrmObject, Prop


class Fuel(StrEnum):
    PETROL = "petrol"
    ELECTRIC = "electric"


class Car(CrmObject, object_type="cars"):
    plate: Prop[str]
    built_on: Prop[date]
    fuel: Prop[Fuel]
    seats: Prop[int] = Prop("number_of_seats")


class Lead(Contact):
    score: Prop[int] = Prop("lead_score")
```

- `object_type` is the name of the object in the API, or its ID such as `2-1234567` for a custom object.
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
- The ID of a custom object differs between accounts, sandboxes included: generate one file per account.
- `--all` asks HubSpot for hundreds of properties in each request. Prefer `--include`.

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

## Undeclared properties

Use the HubSpot name between brackets to read or write the raw text of any property:

```python
from hubwise import Contact

contact = Contact(id="123")
contact["favorite_color"] = "blue"
```
