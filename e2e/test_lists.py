"""Lists and their members."""

import pytest

from hubwise import Client, Contact, NotFoundError

from .conftest import Retry, Trash


def test_members(hs: Client, unique: str, trash: Trash, eventually: Retry) -> None:
    contacts = [Contact(email=f"{unique}-{i}@example.com") for i in range(3)]
    hs.objects(Contact).create_many(contacts).raise_for_failures()
    trash.add(*contacts)
    ids = {contact.id for contact in contacts}

    body = {"name": unique, "objectTypeId": "0-1", "processingType": "MANUAL"}
    created = hs.request("POST", "/crm/lists/2026-09", json=body)["list"]
    id = created["listId"]
    trash.call(lambda: hs.request("DELETE", f"/crm/lists/2026-09/{id}"))

    assert hs.lists.get(id).name == unique
    assert hs.lists.get_by_name(Contact, unique).id == id
    eventually(lambda: id in {item.id for item in hs.lists.list(object_type=Contact)})

    result = hs.lists.add_members(id, [*contacts, "1"])
    assert set(result.succeeded) == ids
    assert [failure.inputs for failure in result.failed] == [("1",)]
    eventually(lambda: set(hs.lists.members(id)) == ids)

    hs.lists.remove_members(id, contacts[:2]).raise_for_failures()
    eventually(lambda: list(hs.lists.members(id)) == [contacts[2].id])


def test_unknown_list(hs: Client) -> None:
    with pytest.raises(NotFoundError):
        hs.lists.get("999999999")
