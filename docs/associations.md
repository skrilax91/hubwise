# Associations

```python
from hubwise import AssociationType, Client, Company, Contact, ObjectRef

with Client("token") as hs:
    jane = hs.objects(Contact).get("jane@example.com", key=Contact.email)
    acme = ObjectRef("companies", "123")  # no need to load the company

    hs.associations.create(jane, acme)

    for link in hs.associations.list(jane, Company):
        print(link.to.id, [type_.label for type_ in link.types])

    hs.associations.delete(jane, acme)  # removes every link between the two
```

## Labels

List the types available between two objects, then use them:

```python
from hubwise import Client, Company, Contact, ObjectRef

with Client("token") as hs:
    types = hs.associations.types(Contact, Company)
    manager = next(type_ for type_ in types if type_.label == "Manager")

    hs.associations.create(ObjectRef("contacts", "1"), ObjectRef("companies", "2"), types=[manager])
```

Type IDs depend on the direction: contact to company and company to contact have different ones.

## Many links

```python
from hubwise import Client, Company, Contact, ObjectRef

with Client("token") as hs:
    contacts = list(hs.objects(Contact).list(limit=1000))
    acme = ObjectRef("companies", "2")

    hs.associations.create_many((contact, acme) for contact in contacts).raise_for_failures()

    result = hs.associations.list_many(contacts, Company)
    for contact, links in result.succeeded:
        print(contact.email, [link.to.id for link in links])

    hs.associations.delete_many((contact, acme) for contact in contacts).raise_for_failures()
```

- The results work like any other [batch](batches.md). You can mix object types.
- `list_many` fetches the links of up to 1,000 records per request, instead of one. `links` is empty when a record has none.
- `delete_many` removes every link between the two records of a pair. Removing a link that does not exist is not an error.

**Keep your IDs up to date after a merge.** For the old ID of a merged record, or an ID that does not exist, HubSpot answers that there is no link, and that the deletion worked, without removing anything. Fetch the record to get its current ID.
