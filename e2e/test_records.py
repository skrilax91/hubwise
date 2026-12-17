from typing import ClassVar, override

import pytest

import hubwise.crm.objects
from hubwise import (
    AsyncClient,
    AuthenticationError,
    BadRequestError,
    Bucket,
    Client,
    Company,
    Contact,
    InMemoryRateLimiter,
    NotFoundError,
    Quota,
    Ticket,
)

from .conftest import Retry, Trash


def test_invalid_token() -> None:
    with Client("not-a-token") as hs, pytest.raises(AuthenticationError):
        hs.objects(Contact).get("1")


def test_lifecycle(hs: Client, trash: Trash, unique: str) -> None:
    contacts = hs.objects(Contact)
    contact = trash.add(Contact(email=f"{unique}@example.com", firstname="Jane", phone="0102030405"))
    contacts.create(contact)
    assert contact.id
    assert contact.created_at
    assert not contact.changes

    contact.firstname = "Joan"
    contact.phone = None
    contacts.update(contact)
    assert not contact.changes

    stored = contacts.get(f"{unique}@example.com", key=Contact.email)
    assert (stored.id, stored.firstname, stored.phone) == (contact.id, "Joan", None)

    contacts.archive(contact)
    with pytest.raises(NotFoundError):
        contacts.get(contact.id)


def test_create_many_tells_which_input_failed(hs: Client, trash: Trash, unique: str) -> None:
    good, bad = Contact(email=f"{unique}@example.com"), Contact(email="not an email")
    trash.add(good)
    result = hs.objects(Contact).create_many([good, bad])
    assert result.succeeded == [good]
    assert good.id
    assert [failure.inputs for failure in result.failed] == [(bad,)]


def test_update_many_tells_which_record_is_missing(hs: Client, trash: Trash, unique: str) -> None:
    good, missing = trash.add(Contact(email=f"{unique}@example.com")), Contact(id="1", firstname="Nobody")
    hs.objects(Contact).create(good)
    good.firstname = "Jane"
    result = hs.objects(Contact).update_many([good, missing])
    assert result.succeeded == [good]
    assert [failure.inputs for failure in result.failed] == [(missing,)]


def test_update_many_isolates_invalid_values(hs: Client, trash: Trash, unique: str) -> None:
    contacts = hs.objects(Contact)
    created = [Contact(email=f"{unique}{i}@example.com") for i in range(100)]
    trash.add(*created)
    contacts.create_many(created).raise_for_failures()
    for contact in created:
        contact.firstname = "Jane"
    bad = created[42]
    bad.email = "not an email"

    result = contacts.update_many(created)
    assert [failure.inputs for failure in result.failed] == [(bad,)]
    assert len(result.succeeded) == 99
    assert bad.changes == {"firstname": "Jane", "email": "not an email"}

    stored = contacts.get_many(str(contact.id) for contact in created)
    assert [contact.id for contact in stored.succeeded if contact.firstname != "Jane"] == [bad.id]


def test_upsert_many_tells_which_input_failed(hs: Client, trash: Trash, unique: str) -> None:
    good, bad = trash.add(Contact(email=f"{unique}@example.com")), Contact(email="not an email")
    result = hs.objects(Contact).upsert_many([good, bad], key=Contact.email)
    assert result.succeeded == [good]
    assert [failure.inputs for failure in result.failed] == [(bad,)]


def test_upsert_many(hs: Client, trash: Trash, unique: str) -> None:
    contacts = hs.objects(Contact)
    first = trash.add(Contact(email=f"{unique}1@example.com", firstname="One"))
    contacts.create(first)
    again = Contact(email=f"{unique}1@example.com", firstname="Uno")
    second = trash.add(Contact(email=f"{unique}2@example.com", firstname="Two"))
    result = contacts.upsert_many([again, second], key=Contact.email)
    result.raise_for_failures()
    assert again.id == first.id
    assert second.id
    assert contacts.get(str(first.id)).firstname == "Uno"


def test_get_many_reports_missing_records(hs: Client, trash: Trash, unique: str) -> None:
    contact = trash.add(Contact(email=f"{unique}@example.com"))
    hs.objects(Contact).create(contact)
    result = hs.objects(Contact).get_many([str(contact.id), "1"])
    assert [found.id for found in result.succeeded] == [contact.id]
    assert [failure.inputs for failure in result.failed] == [("1",)]


def test_search_pages_by_id(
    hs: Client, trash: Trash, unique: str, eventually: Retry, monkeypatch: pytest.MonkeyPatch
) -> None:
    contacts = hs.objects(Contact)
    created = [Contact(email=f"{unique}{i}@example.com", lastname=unique) for i in range(5)]
    trash.add(*created)
    contacts.create_many(created).raise_for_failures()
    monkeypatch.setattr(hubwise.crm.objects, "MAX_PAGE_SIZE", 2)
    named = Contact.lastname == unique

    # Right after a creation, two identical searches can give different results: wait for each one.
    ids = sorted(int(str(contact.id)) for contact in created)
    eventually(lambda: [int(str(contact.id)) for contact in contacts.search(named)] == ids)

    emails = [f"{unique}{i}@example.com" for i in range(4, -1, -1)]
    eventually(lambda: [found.email for found in contacts.search(named, sort=Contact.email.desc())] == emails)

    either = (Contact.email == emails[0]) | (Contact.email == emails[1])
    eventually(lambda: contacts.count(named, either) == 2)


async def test_async_batches(token: str, unique: str) -> None:
    async with AsyncClient(token) as hs:
        contacts = hs.objects(Contact)
        created = await contacts.create_many(Contact(email=f"{unique}{i}@example.com") for i in range(250))
        archived = await contacts.archive_many(created.succeeded)
    created.raise_for_failures()
    archived.raise_for_failures()
    assert len(created.succeeded) == len(archived.succeeded) == 250


def test_merged_records(hs: Client, trash: Trash, unique: str) -> None:
    contacts = hs.objects(Contact)
    kept, merged = [trash.add(Contact(email=f"{unique}{i}@example.com")) for i in range(2)]
    contacts.create_many([kept, merged]).raise_for_failures()
    acme = trash.add(hs.objects(Company).create(Company(name=unique)))
    body = {"primaryObjectId": kept.id, "objectIdToMerge": merged.id}
    survivor = hs.request("POST", f"/crm/objects/{hs.api_version}/contacts/merge", json=body)["id"]
    trash.add(Contact(id=survivor))
    old = merged.ref

    links = hs.associations.create_many([(old, acme)])
    assert links.unanswered == [(old, acme)]

    kept.firstname = merged.firstname = "Jane"
    result = contacts.update_many([kept, merged])
    assert len(result.succeeded) == len(result.failed) == 1
    assert result.succeeded[0].id == survivor


def test_properties_chosen_at_runtime(hs: Client, trash: Trash, unique: str) -> None:
    jane = trash.add(Contact(email=f"{unique}@example.com", firstname="Jane"))
    hs.objects(Contact).create(jane)
    assert jane.id
    contacts = hs.objects(Contact, properties=["hs_email_domain"])
    for found in (contacts.get(jane.id), contacts.get_many([jane.id]).succeeded[0]):
        assert found["hs_email_domain"] == "example.com"
        assert found.firstname is None


def test_errors_keep_the_whole_answer(hs: Client, trash: Trash, unique: str) -> None:
    jane = trash.add(Contact(email=f"{unique}@example.com"))
    hs.objects(Contact).create(jane)
    jane["lifecyclestage"] = "nope"
    with pytest.raises(BadRequestError) as caught:
        hs.objects(Contact).update(jane)
    assert caught.value.body["errors"][0]["context"] == {"propertyName": ["lifecyclestage"]}


def test_quotas_given_by_hubspot(token: str) -> None:
    class Observer(InMemoryRateLimiter):
        seen: ClassVar[list[Quota | None]] = []

        @override
        def completed(self, bucket: Bucket, quota: Quota | None) -> None:
            self.seen.append(quota)

    with Client(token, rate_limiter=Observer()) as hs:
        next(hs.objects(Contact).list(limit=1), None)
        hs.objects(Contact).count()
    window, search = Observer.seen
    assert window is not None
    assert window.limit
    assert window.interval == 10
    assert search is not None
    assert search.daily_remaining


def test_tickets(hs: Client, trash: Trash, unique: str, eventually: Retry) -> None:
    tickets = hs.objects(Ticket)
    ticket = trash.add(Ticket(subject=unique, content="Help", pipeline="0", stage="1", priority="HIGH"))
    tickets.create(ticket)
    ticket.stage = "2"
    tickets.update(ticket)
    found = tickets.get(ticket.ref.id)
    assert (found.subject, found.content, found.stage, found.priority) == (unique, "Help", "2", "HIGH")
    eventually(lambda: tickets.count(Ticket.subject == unique) == 1)


def test_archived_records(hs: Client, trash: Trash, unique: str, eventually: Retry) -> None:
    companies = hs.objects(Company)
    gone, kept = [trash.add(Company(name=unique)) for _ in range(2)]
    companies.create_many([gone, kept]).raise_for_failures()
    companies.archive(gone)
    ids = [gone.ref.id, kept.ref.id]

    stored = companies.get(ids[0], archived=True)
    assert stored.archived
    assert stored.archived_at
    assert stored.name == unique

    found = companies.get_many(ids, archived=True)
    assert {company.id: company.archived for company in found.succeeded} == {ids[0]: True, ids[1]: False}

    def listed() -> set[str | None]:
        return {company.id for company in companies.list(archived=True) if company.archived}

    eventually(lambda: ids[0] in listed())
    assert ids[1] not in listed()


def test_history(hs: Client, trash: Trash, unique: str) -> None:
    contacts = hs.objects(Contact)
    contact = trash.add(Contact(email=f"{unique}@example.com", firstname="Jane"))
    contacts.create(contact)
    for name in ("Joan", None):
        contact.firstname = name
        contacts.update(contact)

    result = contacts.history_many([contact, "1"], Contact.firstname)
    assert [failure.inputs for failure in result.failed] == [("1",)]
    [(id, listed)] = result.succeeded
    assert id == contact.id
    for versions in (contacts.history(contact, Contact.firstname), listed):
        assert [version.value for version in versions] == [None, "Joan", "Jane"]
        assert versions[0].changed_at > versions[-1].changed_at
        assert versions[0].source == "INTEGRATION"
    assert contacts.history(contact, "lastname") == ()


def test_history_is_sent_for_full_batches(hs: Client, trash: Trash, unique: str) -> None:
    created = [Contact(email=f"{unique}{i}@example.com") for i in range(60)]
    trash.add(*created)
    hs.objects(Contact).create_many(created).raise_for_failures()
    result = hs.objects(Contact).history_many(created, Contact.email)
    assert result.ok
    assert {id: versions[0].value for id, versions in result.succeeded} == {c.id: c.email for c in created}


def test_merge(hs: Client, trash: Trash, unique: str, eventually: Retry) -> None:
    contacts = hs.objects(Contact)
    jane = trash.add(Contact(email=f"{unique}@example.com", firstname="Jane"))
    other = trash.add(Contact(email=f"{unique}b@example.com", firstname="Joan", phone="0102030405"))
    contacts.create_many([jane, other]).raise_for_failures()

    merged = contacts.merge(other, into=jane)
    trash.add(Contact(id=merged.id))

    def values() -> tuple[str | None, ...]:
        record = contacts.get(merged.id)
        return record.email, record.firstname, record.phone

    eventually(lambda: values() == (jane.email, "Jane", "0102030405"))
    assert {contacts.get(old).id for old in (jane.ref.id, other.ref.id)} == {merged.id}
    with pytest.raises(BadRequestError):
        contacts.merge(other, into=jane)


def test_merge_companies(hs: Client, trash: Trash, unique: str, eventually: Retry) -> None:
    companies = hs.objects(Company)
    acme, other = [trash.add(Company(name=f"{unique}{i}")) for i in range(2)]
    companies.create_many([acme, other]).raise_for_failures()
    merged = companies.merge(other.ref.id, into=acme.ref.id)
    trash.add(Company(id=merged.id))
    eventually(lambda: companies.get(merged.id).name == acme.name)
