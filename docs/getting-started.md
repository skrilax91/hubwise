# Getting started

Install hubwise, get a token, and create your first contact.

## Install

hubwise requires Python 3.14 or later.

```sh
pip install hubwise
```

## Get a token

Create a private app or a service key in HubSpot, with the scopes of the objects you use, such as `crm.objects.contacts.read`. Keep the token out of your code, for example in an environment variable.

If your token expires, as OAuth tokens do, see [Authentication](authentication.md).

## First request

```python
import os

from hubwise import Client, Contact

with Client(os.environ["HUBSPOT_TOKEN"]) as hs:
    contacts = hs.objects(Contact)

    contact = contacts.create(Contact(email="jane@example.com", firstname="Jane"))
    print(contact.id)

    contact.lastname = "Doe"
    contacts.update(contact)

    same = contacts.get("jane@example.com", key=Contact.email)
    contacts.archive(same)
```

## Async

`AsyncClient` has the same methods, to use with `await` and `async for`. It also sends batches concurrently.

```python
import os

from hubwise import AsyncClient, Contact

async with AsyncClient(os.environ["HUBSPOT_TOKEN"]) as hs:
    async for contact in hs.objects(Contact).list(limit=10):
        print(contact.email)
```

Create one client and reuse it: it holds the connections and keeps track of your quotas.

## API version

Each release of hubwise targets one HubSpot version by default, currently `2026-09`. You can choose another one:

```python
from hubwise import Client

hs = Client("token", api_version="2026-03")
```

Next: [declare your own models](models.md), then [read and write records](records.md).
