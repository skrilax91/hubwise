"""Files, imports and exports."""

import asyncio
import csv
import time
from collections.abc import Iterator
from io import StringIO
from pathlib import Path

import httpx
import pytest

from hubwise import (
    AsyncClient,
    Client,
    Company,
    Contact,
    Export,
    Folder,
    HubwiseError,
    Import,
    ImportFile,
    LinkTo,
    NotFoundError,
)

from .conftest import Retry, Trash


@pytest.fixture
def folder(hs: Client, unique: str) -> Iterator[Folder]:
    folder = hs.files.create_folder(unique)
    yield folder
    for file in hs.files.list(folder_id=folder.id):
        hs.files.purge(file.id)
    hs.files.delete_folder(folder.id)


def test_files(hs: Client, unique: str, folder: Folder, tmp_path: Path, eventually: Retry) -> None:
    path = tmp_path / "cat.txt"
    path.write_text("meow")
    file = hs.files.upload(path, folder_id=folder.id)
    assert (file.name, file.access, file.expires_at) == ("cat", "PRIVATE", None)
    assert hs.files.download(file.id) == b"meow"

    again = hs.files.upload(b"purr", name="cat.txt", folder_path=f"/{unique}", overwrite=True, expires_in_days=2)
    assert (again.path, again.expires_at is not None) == (file.path, True)
    other = hs.files.upload(b"purr", name="cat.txt", folder_id=folder.id)
    assert other.path != file.path

    replaced = hs.files.replace(other.id, b"woof")
    assert (replaced.path, replaced.access) == (other.path, "PRIVATE")
    assert hs.files.download(other.id) == b"woof"
    assert httpx.get(hs.files.signed_url(other.id, expires_in=60)).content == b"woof"

    sub = hs.files.create_folder("sub", parent_id=folder.id)
    assert hs.files.get_folder(f"/{unique}/sub").id == sub.id
    assert hs.files.update_folder(sub.id, name="dogs").name == "dogs"
    moved = hs.files.update(other.id, name="dog", parent_folder_id=sub.id, access="PUBLIC_NOT_INDEXABLE")
    assert moved.path == f"/{unique}/dogs/dog.txt"
    eventually(lambda: [item.id for item in hs.files.list(folder_id=sub.id)] == [other.id])
    eventually(lambda: [item.id for item in hs.files.list_folders(parent_id=folder.id)] == [sub.id])

    hs.files.purge(other.id)
    with pytest.raises(NotFoundError):
        hs.files.get(other.id)


def test_upload_from_url(hs: Client, folder: Folder) -> None:
    file = hs.files.upload_from_url("https://developers.hubspot.com/docs/llms.txt", folder_id=folder.id, name="docs")
    assert (file.name, file.extension) == ("docs", "txt")
    with pytest.raises(HubwiseError, match="could not import"):
        hs.files.upload_from_url("https://example.com/nothing-here.png", folder_id=folder.id)


def archive_test_records(hs: Client, unique: str) -> None:
    time.sleep(10)  # New records take a few seconds to be listed.
    contacts = [item for item in hs.objects(Contact).list() if unique in (item.email or "")]
    companies = [item for item in hs.objects(Company).list() if unique in (item.domain or "")]
    hs.objects(Contact).archive_many(contacts)
    hs.objects(Company).archive_many(companies)


def test_import_then_export(hs: Client, unique: str, trash: Trash, tmp_path: Path, eventually: Retry) -> None:
    trash.call(lambda: archive_test_records(hs, unique))
    people = tmp_path / "people.csv"
    people.write_text(f"Name;Junk;Email\nÉlo;x;ann-{unique}@example.com\nBob;y;nope\n", encoding="utf-8-sig")
    firms = f"Domain,Contact\n{unique}.example.com,ann-{unique}@example.com\n".encode()
    files = [
        ImportFile(people, Contact, {"Email": Contact.email, "Name": Contact.firstname}),
        ImportFile(firms, Company, {"Domain": Company.domain, "Contact": LinkTo(Contact.email)}, name="firms.csv"),
    ]
    states: list[Import] = []
    result = hs.imports.run(*files, on_update=states.append, timeout=300)
    assert (result.state, result.ok, states[-1]) == ("DONE", False, result)
    assert result.counters["CREATED_OBJECTS"] == 2
    [failure] = hs.imports.failures(result.id)
    assert (failure.type, failure.value, failure.line) == ("INVALID_EMAIL", "nope", 3)
    assert hs.imports.get(result.id).counters == result.counters
    assert result.id in {item.id for item in hs.imports.list()}

    # The second time, the records exist: nothing is created.
    assert "CREATED_OBJECTS" not in hs.imports.run(*files, timeout=300).counters

    eventually(lambda: hs.objects(Contact).count(Contact.email == f"ann-{unique}@example.com") == 1)
    [contact] = hs.objects(Contact).search(Contact.email == f"ann-{unique}@example.com")
    [link] = hs.associations.list(contact, Company)
    assert hs.objects(Company).get(link.to.id).domain == f"{unique}.example.com"

    # By record ID, the same contact is updated.
    content = f"ID,Name\n{contact.id},Ann\n".encode()
    by_id = ImportFile(content, Contact, {"ID": "hs_object_id", "Name": "firstname"}, name="a.csv")
    assert hs.imports.run(by_id, operation="UPDATE", timeout=300).counters["UPDATED_OBJECTS"] == 1

    export = hs.exports.run(
        Contact,
        Contact.email == f"ann-{unique}@example.com",
        properties=[Contact.email],
        associated=[Company],
        timeout=300,
    )
    assert (export.ok, export.record_count) == (True, 1)
    [row] = csv.DictReader(StringIO(hs.exports.download(export.id).decode()))
    assert (row["hs_object_id"], row["email"]) == (contact.id, contact.email)


async def test_async(token: str, unique: str, hs: Client, trash: Trash) -> None:
    trash.call(lambda: archive_test_records(hs, unique))
    states: list[str] = []

    async def follow(state: Import | Export) -> None:
        states.append(state.state)

    content = f"Email\nzoe-{unique}@example.com\n".encode()
    async with AsyncClient(token) as client, asyncio.TaskGroup() as group:
        file = ImportFile(content, Contact, {"Email": Contact.email}, name="people.csv")
        imported = group.create_task(client.imports.run(file, on_update=follow, timeout=300))
        exported = group.create_task(client.exports.run(Contact, properties=["email"], on_update=follow, timeout=300))
        await asyncio.gather(imported, exported)
        assert b"email" in await client.exports.download(exported.result().id)
    assert imported.result().ok
    assert states.count("DONE") == 2
