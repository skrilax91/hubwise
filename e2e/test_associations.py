from hubwise import AssociationType, Client, Company, Contact, ObjectRef

from .conftest import Retry, Trash

CONTACT_TO_COMPANY = 279


def test_links(hs: Client, trash: Trash, unique: str, eventually: Retry) -> None:
    jane = trash.add(Contact(email=f"{unique}@example.com"))
    acme = trash.add(Company(name=unique))
    hs.objects(Contact).create(jane)
    hs.objects(Company).create(acme)

    hs.associations.create(jane, acme)
    eventually(lambda: [link.to for link in hs.associations.list(jane, Company)] == [acme.ref])

    types = hs.associations.types(Contact, Company)
    primary = next(type_ for type_ in types if type_.label == "Primary")
    hs.associations.create(jane, acme, types=[primary])
    eventually(lambda: primary in next(hs.associations.list(jane, Company)).types)

    hs.associations.delete(jane, acme)
    eventually(lambda: not list(hs.associations.list(jane, Company)))


def test_create_many(hs: Client, trash: Trash, unique: str) -> None:
    jane = trash.add(Contact(email=f"{unique}@example.com"))
    acme = trash.add(Company(name=unique))
    hs.objects(Contact).create(jane)
    hs.objects(Company).create(acme)
    pairs: list[tuple[Contact, Company | ObjectRef]] = [(jane, acme), (jane, ObjectRef("companies", "1"))]

    refused = hs.associations.create_many(pairs)
    assert refused.succeeded == []
    assert [failure.inputs for failure in refused.failed] == [tuple(pairs)]

    hs.associations.create_many(pairs[:1]).raise_for_failures()

    partial = hs.associations.create_many(pairs, types=[AssociationType(CONTACT_TO_COMPANY)])
    assert partial.succeeded == pairs[:1]
    assert [failure.inputs for failure in partial.failed] == [tuple(pairs[1:])]
