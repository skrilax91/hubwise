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
