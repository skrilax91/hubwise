from hubwise import AssociationType, Client, Company, Contact, ObjectRef, Ticket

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

    for types in ([], [AssociationType(CONTACT_TO_COMPANY)]):
        result = hs.associations.create_many(pairs, types=types)
        assert result.succeeded == pairs[:1]
        assert [failure.inputs for failure in result.failed] == [tuple(pairs[1:])]


def test_list_and_delete_many(hs: Client, trash: Trash, unique: str, eventually: Retry) -> None:
    jane, joe = [trash.add(Contact(email=f"{unique}{i}@example.com")) for i in range(2)]
    hs.objects(Contact).create_many([jane, joe]).raise_for_failures()
    tickets = [trash.add(Ticket(subject=unique, pipeline="0", stage="1")) for _ in range(2)]
    hs.objects(Ticket).create_many(tickets).raise_for_failures()
    pairs = [(jane, ticket) for ticket in tickets]
    hs.associations.create_many(pairs).raise_for_failures()

    def linked() -> dict[Contact, set[str]]:
        result = hs.associations.list_many([jane, joe], Ticket)
        result.raise_for_failures()
        return {contact: {link.to.id for link in links} for contact, links in result.succeeded}

    eventually(lambda: linked() == {jane: {ticket.ref.id for ticket in tickets}, joe: set()})
    unknown = ObjectRef("contacts", "abc")
    sources: list[Contact | ObjectRef] = [jane, unknown]
    assert [failure.inputs for failure in hs.associations.list_many(sources, Ticket).failed] == [(unknown,)]

    result = hs.associations.delete_many([*pairs, (unknown, tickets[0])])
    assert result.succeeded == pairs
    assert [failure.inputs for failure in result.failed] == [((unknown, tickets[0]),)]
    eventually(lambda: linked() == {jane: set(), joe: set()})
