# Associations

Associations link records together, such as a contact and the company they work for.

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

## Create a record with its links

Pass `links` to create a record and associate it in the same request:

```python
from hubwise import Association, Client, Company, Contact, ObjectRef

with Client("token") as hs:
    contacts = hs.objects(Contact)
    acme = ObjectRef("companies", "123")
    contacts.create(Contact(email="jane@example.com"), links=[acme])

    # With a label
    manager = next(type_ for type_ in hs.associations.types(Contact, Company) if type_.label == "Manager")
    contacts.create(Contact(email="joe@example.com"), links=[Association(acme, (manager,))])

    # In batches, with the links of each object
    ann, bob = Contact(email="ann@example.com"), Contact(email="bob@example.com")
    contacts.create_many([ann, bob], links={ann: [acme]}).raise_for_failures()
```

- A link is an object, an `ObjectRef`, or an `Association` to choose its types. The linked records must already exist.
- If a link is invalid, the record is not created. **In `create_many`, HubSpot then rejects the whole request, up to 100 objects.** The others are not created either, so you can send them again. `failure.exception.errors` tells which record is not valid.
- HubSpot needs the type of each link. For the default one, the client looks it up once for each pair of object types, then remembers it.
- `upsert_many` has no `links`, because HubSpot ignores them. Use `hs.associations.create_many` afterwards.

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
