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
from hubwise import Client, ObjectRef

pairs = [(ObjectRef("contacts", str(i)), ObjectRef("companies", "2")) for i in range(1000)]

with Client("token") as hs:
    hs.associations.create_many(pairs).raise_for_failures()
```

You can mix object types. The result works like any other [batch](batches.md).
