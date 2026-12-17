"""Files, imports and exports."""

import re
import time
from pathlib import Path
from typing import Any

import httpx
import msgspec
import pytest

from hubwise import (
    AssociationType,
    AsyncClient,
    Client,
    Company,
    Contact,
    CrmObject,
    Export,
    HubwiseError,
    Import,
    ImportFile,
    LinkTo,
    Prop,
)

from .conftest import FakeHubSpot, reply

FILE = {"id": "7", "name": "cat", "path": "/pets/cat.png", "access": "PRIVATE", "expiresAt": 1797589676272}
FOLDER = {"id": "3", "name": "pets", "path": "/pets"}
PRIVATE = {"access": "PRIVATE", "overwrite": False}
LINKS = {"results": [
    {"category": "HUBSPOT_DEFINED", "typeId": 1, "label": "Primary"},
    {"category": "HUBSPOT_DEFINED", "typeId": 280, "label": None},
]}  # fmt: skip
FAILURE = {
    "id": "e1",
    "errorType": "INVALID_EMAIL",
    "errorMessage": "not valid",
    "invalidValueToDisplay": "nope",
    "objectTypeId": "0-1",
    "sourceData": {"lineNumber": 4, "rowData": ["nope", None]},
}


def job(state: str, **counters: int) -> dict[str, Any]:
    lists = [{"objectType": "0-1", "listId": "30"}]
    return {"id": "9", "importName": "x", "state": state, "metadata": {"counters": counters, "objectLists": lists}}


def export(state: str) -> dict[str, Any]:
    return {"id": "5", "exportState": state, "objectType": "0-1", "recordCount": 2}


def part(request: httpx.Request, name: str) -> Any:
    """Read one JSON field of a multipart body."""
    match = re.search(rb'name="' + name.encode() + rb'"\r\n\r\n(.*?)\r\n--', request.content, re.DOTALL)
    assert match, f"no field {name}"
    return msgspec.json.decode(match[1])


def columns(hubspot: FakeHubSpot, file: int = 0) -> list[dict[str, Any]]:
    mappings: list[dict[str, Any]] = part(hubspot.requests[-1], "importRequest")["files"][file]["fileImportPage"][
        "columnMappings"
    ]
    return mappings


# Files


def test_upload(client: Client, hubspot: FakeHubSpot, tmp_path: Path) -> None:
    path = tmp_path / "cat.png"
    path.write_bytes(b"meow")
    hubspot.script(reply(201, FILE), reply(201, FILE))
    file = client.files.upload(path, folder_path="/pets")
    assert (file.id, file.expires_at and file.expires_at.year) == ("7", 2026)
    assert part(hubspot.requests[-1], "options") == PRIVATE
    assert b'filename="cat.png"' in hubspot.requests[-1].content
    client.files.upload(b"meow", name="cat.png", folder_id="3", access="PUBLIC_INDEXABLE", expires_in_days=2)
    assert part(hubspot.requests[-1], "options")["ttl"] == "P2D"
    assert b"fileName" in hubspot.requests[-1].content


def test_upload_mistakes(client: Client) -> None:
    with pytest.raises(TypeError, match="folder_path or folder_id"):
        client.files.upload(b"", name="a")
    with pytest.raises(TypeError, match="needs a name"):
        client.files.upload(b"", folder_id="1")
    with pytest.raises(ValueError, match="between 1 and 365"):
        client.files.upload(b"", name="a", folder_id="1", expires_in_days=0)
    with pytest.raises(TypeError, match="nothing to update"):
        client.files.update("1")


def test_upload_from_url(client: Client, hubspot: FakeHubSpot, sleeps: list[float]) -> None:
    failed = {"status": "COMPLETE", "numErrors": 1, "errors": [{"message": "FAILED_TO_DOWNLOAD"}]}
    hubspot.script(
        reply(202, {"id": "t"}), reply(json={"status": "PENDING"}), reply(json={"status": "COMPLETE", "result": FILE}),
        reply(202, {"id": "t"}), reply(json=failed),
    )  # fmt: skip
    assert client.files.upload_from_url("https://example.com/cat.png", folder_path="/pets", name="cat").id == "7"
    assert hubspot.body(0) == {**PRIVATE, "url": "https://example.com/cat.png", "folderPath": "/pets", "name": "cat"}
    with pytest.raises(HubwiseError, match="FAILED_TO_DOWNLOAD"):
        client.files.upload_from_url("https://example.com/no.png", folder_path="/pets", expires_in_days=1)
    assert sleeps == [1.0]


def test_manage_files(client: Client, hubspot: FakeHubSpot) -> None:
    hubspot.script(
        reply(json={"results": [FILE], "paging": {"next": {"after": "a"}}}), reply(json={"results": []}),
        reply(json=FILE), httpx.Response(200, content=b"meow"), reply(json={"url": "https://cdn/x"}),
        reply(json=FILE), reply(json=FILE), reply(204), reply(204),
    )  # fmt: skip
    files = client.files
    assert [file.id for file in files.list(folder_id="3", extension="png")] == ["7"]
    assert dict(hubspot.requests[1].url.params) == {
        "limit": "100", "parentFolderIds": "3", "extension": "png", "after": "a"
    }  # fmt: skip
    assert files.get("7").name == "cat"
    assert files.download("7") == b"meow"
    assert files.signed_url("7", expires_in=60) == "https://cdn/x"
    files.update("7", name="dog", parent_folder_id="4")
    assert hubspot.body() == {"name": "dog", "parentFolderId": "4"}
    files.replace("7", b"woof")
    assert hubspot.requests[-1].method == "PUT"
    files.delete("7")
    files.purge("7")
    assert hubspot.path() == "/files/2026-09/files/7/gdpr-delete"


def test_folders(client: Client, hubspot: FakeHubSpot) -> None:
    hubspot.script(
        reply(json={"results": [FOLDER], "paging": {"next": {"after": "a"}}}), reply(json={"results": []}),
        reply(json=FOLDER), reply(201, FOLDER), reply(201, FOLDER), reply(json=FOLDER), reply(204),
    )  # fmt: skip
    files = client.files
    assert [folder.name for folder in files.list_folders(name="pets")] == ["pets"]
    files.get_folder("/pets/cats")
    assert hubspot.path() == "/files/2026-09/folders/pets%2Fcats"
    files.create_folder("pets")
    files.create_folder("cats", parent_id="3")
    assert hubspot.body() == {"name": "cats", "parentFolderId": "3"}
    files.update_folder("3", name="animals")
    files.delete_folder("3")


# Imports


def test_import_reads_the_header(client: Client, hubspot: FakeHubSpot, sleeps: list[float], tmp_path: Path) -> None:
    path = tmp_path / "people.csv"
    path.write_text('﻿"First; name";Junk;E-mail\nAnn;x;a@b.c\n', encoding="utf-8")
    hubspot.script(reply(json=job("PROCESSING")), reply(json=job("PROCESSING")), reply(json=job("DONE", ERRORS=1)))
    states: list[Import] = []
    result = client.imports.run(
        ImportFile(path, Contact, {"E-mail": Contact.email, "First; name": "firstname"}),
        on_update=states.append,
        create_list=True,
        marketing=False,
    )
    assert [state.state for state in states] == ["PROCESSING", "DONE"]
    assert (result.finished, result.ok, result.list_id, result.counters["ERRORS"]) == (True, False, "30", 1)
    body = part(hubspot.requests[0], "importRequest")
    files = body.pop("files")
    assert body == {
        "name": "people.csv",
        "importOperations": {"contacts": "UPSERT"},
        "dateFormat": "YEAR_MONTH_DAY",
        "createContactListFromImport": True,
        "marketableContactImport": False,
    }
    assert (files[0]["fileName"], files[0]["fileFormat"]) == ("people.csv", "CSV")
    assert files[0]["fileImportPage"]["columnMappings"] == [
        {"columnName": "First; name", "columnObjectTypeId": "contacts", "propertyName": "firstname"},
        {"columnName": "Junk", "ignored": True},
        {
            "columnName": "E-mail",
            "columnObjectTypeId": "contacts",
            "propertyName": "email",
            "columnType": "HUBSPOT_ALTERNATE_ID",
        },
    ]


class Customer(Contact):
    reference: Prop[str]
    record_id: Prop[str] = Prop("hs_object_id")


class Mixin(CrmObject):
    note: Prop[str]


def test_import_several_types_from_one_file(client: Client, hubspot: FakeHubSpot) -> None:
    hubspot.script(reply(json=job("STARTED")))
    client.imports.start(
        ImportFile(
            b"Ref,Mail,Site,Note,ID\n",
            Customer,
            {
                "Ref": Customer.reference,
                "Mail": Contact.email,
                "Site": Company.domain,
                "Note": Mixin.note,
                "ID": Customer.record_id,
            },
            key=Customer.reference,
            name="all.csv",
        ),
        name="All",
        operation="CREATE",
    )
    body = part(hubspot.requests[0], "importRequest")
    assert (body["name"], body["importOperations"]) == ("All", {"companies": "CREATE", "contacts": "CREATE"})
    assert [
        (column["columnObjectTypeId"], column["propertyName"], column.get("columnType")) for column in columns(hubspot)
    ] == [
        ("contacts", "reference", "HUBSPOT_ALTERNATE_ID"),
        ("contacts", "email", "HUBSPOT_ALTERNATE_ID"),
        ("companies", "domain", "HUBSPOT_ALTERNATE_ID"),
        ("contacts", "note", None),
        ("contacts", None, "HUBSPOT_OBJECT_ID"),
    ]


def test_import_linked_files(client: Client, hubspot: FakeHubSpot) -> None:
    people = ImportFile(b"Email\n", Contact, {"Email": Contact.email}, name="people.csv")

    def firms(link: LinkTo) -> ImportFile:
        return ImportFile(b"Domain,Contact\n", Company, {"Domain": Company.domain, "Contact": link}, name="firms.csv")

    hubspot.script(reply(json=LINKS), reply(json=job("STARTED")), reply(json=job("STARTED")))
    client.imports.start(people, firms(LinkTo(Contact.email)))
    assert hubspot.path(0) == "/crm/associations/2026-09/companies/contacts/labels"
    assert columns(hubspot, 0)[0]["associationIdentifierColumn"] is True
    assert columns(hubspot, 1)[1] == {
        "columnName": "Contact",
        "columnObjectTypeId": "companies",
        "toColumnObjectTypeId": "contacts",
        "propertyName": None,
        "foreignKeyType": {"associationCategory": "HUBSPOT_DEFINED", "associationTypeId": 280},
    }
    client.imports.start(people, firms(LinkTo(Contact.email, type=AssociationType(42, "USER_DEFINED"))))
    assert columns(hubspot, 1)[1]["foreignKeyType"]["associationTypeId"] == 42


def test_import_without_a_default_link(client: Client, hubspot: FakeHubSpot) -> None:
    hubspot.script(reply(json={"results": []}))
    with pytest.raises(ValueError, match="no default link"):
        client.imports.start(
            ImportFile(b"Email\n", Contact, {"Email": Contact.email}, name="people.csv"),
            ImportFile(b"Contact\n", "2-1", {"Contact": LinkTo(Contact.email)}, name="cars.csv"),
        )


def test_import_spreadsheet(client: Client, hubspot: FakeHubSpot) -> None:
    hubspot.script(reply(json=job("STARTED")))
    client.imports.start(ImportFile(b"PK", Contact, {"Junk": None, "Email": Contact.email}, name="people.xlsx"))
    assert part(hubspot.requests[0], "importRequest")["files"][0]["fileFormat"] == "SPREADSHEET"
    assert [column["columnName"] for column in columns(hubspot)] == ["Junk", "Email"]


def test_import_mistakes(client: Client) -> None:
    people = ImportFile(b"Email\n", Contact, {"Email": Contact.email}, name="people.csv")
    with pytest.raises(TypeError, match="at least one file"):
        client.imports.start()
    with pytest.raises(ValueError, match="different names"):
        client.imports.start(people, people)
    with pytest.raises(ValueError, match=r"no column 'Mail'\. Its columns are: Email, Name"):
        client.imports.start(ImportFile(b"Email,Name\n", Contact, {"Mail": Contact.email}, name="a.csv"))
    with pytest.raises(ValueError, match="key 'reference'"):
        client.imports.start(ImportFile(b"Email\n", Contact, {"Email": Contact.email}, key="reference", name="a.csv"))
    with pytest.raises(ValueError, match=r"not 'a\.txt'"):
        client.imports.start(ImportFile(b"", Contact, {}, name="a.txt"))
    with pytest.raises(ValueError, match="map the column to the property itself"):
        client.imports.start(ImportFile(b"Who\n", Company, {"Who": LinkTo(Contact.email)}, name="a.csv"))


def test_follow_imports(client: Client, hubspot: FakeHubSpot) -> None:
    hubspot.script(
        reply(json={"results": [job("DONE")], "paging": {"next": {"after": "a"}}}), reply(json={"results": []}),
        reply(json={"results": [FAILURE], "paging": {"next": {"after": "b"}}}), reply(json={"results": []}),
        reply(json={"status": "COMPLETE"}),
    )  # fmt: skip
    assert [item.ok for item in client.imports.list()] == [True]
    [failure] = client.imports.failures("9")
    assert (failure.type, failure.message, failure.value) == ("INVALID_EMAIL", "not valid", "nope")
    assert (failure.line, failure.row) == (4, ("nope", None))
    client.imports.cancel("9")
    assert (hubspot.requests[-1].method, hubspot.path()) == ("POST", "/crm/imports/2026-09/9/cancel")


def test_timeout(client: Client, hubspot: FakeHubSpot, monkeypatch: pytest.MonkeyPatch) -> None:
    now = [0.0]
    monkeypatch.setattr("time.monotonic", lambda: now[0])
    monkeypatch.setattr("time.sleep", lambda delay: now.__setitem__(0, now[0] + delay))
    hubspot.script(*[reply(json=job("PROCESSING")) for _ in range(3)])
    with pytest.raises(TimeoutError, match=r"2\.5 seconds"):
        client.imports.wait("9", timeout=2.5)


# Exports


def test_export(client: Client, hubspot: FakeHubSpot, sleeps: list[float]) -> None:
    ready = {"status": "COMPLETE", "result": "https://cdn.example.com/x.csv?Signature=s"}
    hubspot.script(
        reply(202, {"id": "5"}), reply(json=export("PROCESSING")), reply(json=export("PROCESSING")),
        reply(json=export("DONE")), reply(json=ready), httpx.Response(200, content=b"email\n"),
    )  # fmt: skip
    states: list[Export] = []
    result = client.exports.run(
        Contact,
        Contact.email.contains("*@b.c"),
        Contact.firstname.is_known(),
        sort=Contact.email.desc(),
        query="ann",
        associated=[Company],
        on_update=states.append,
    )
    assert (result.ok, result.record_count, len(states)) == (True, 2, 2)
    body = hubspot.body(0)
    assert body["objectProperties"] == list(Contact.property_names())
    assert (body["exportType"], body["associatedObjectType"]) == ("VIEW", ["companies"])
    assert body["exportInternalValuesOptions"] == ["NAMES", "VALUES"]
    search = body["publicCrmSearchRequest"]
    assert (len(search["filterGroups"][0]["filters"]), search["query"]) == (2, "ann")
    assert search["sorts"] == [{"propertyName": "email", "order": "DESC"}]
    assert client.exports.download("5") == b"email\n"
    assert str(hubspot.requests[-1].url) == ready["result"]
    assert "Authorization" not in hubspot.requests[-1].headers


def test_export_a_list(client: Client, hubspot: FakeHubSpot) -> None:
    hubspot.script(reply(202, {"id": "5"}), reply(json=export("ENQUEUED")))
    started = client.exports.start("contacts", list_id="12", properties=[Contact.email, "phone"], labels=True)
    assert not started.finished
    body = hubspot.body(0)
    assert (body["exportType"], body["listId"], body["objectProperties"]) == ("LIST", "12", ["email", "phone"])
    assert body["exportInternalValuesOptions"] == []
    with pytest.raises(TypeError, match="cannot be filtered"):
        client.exports.start(Contact, Contact.email.is_known(), list_id="12")


def test_exports_have_different_names(client: Client, hubspot: FakeHubSpot) -> None:
    hubspot.script(*[reply(202, {"id": "5"}), reply(json=export("DEFERRED"))] * 2)
    client.exports.start(Contact)
    time.sleep(0.002)
    client.exports.start(Contact)
    assert hubspot.body(0)["exportName"] != hubspot.body(2)["exportName"]


def test_export_without_a_file(client: Client, hubspot: FakeHubSpot) -> None:
    hubspot.script(reply(json={"status": "PROCESSING"}))
    with pytest.raises(HubwiseError, match="PROCESSING"):
        client.exports.download("5")


def test_signed_urls_stay_out_of_errors(client: Client, hubspot: FakeHubSpot, sleeps: list[float]) -> None:
    ready = {"status": "COMPLETE", "result": "https://cdn.example.com/x.csv?Signature=secret"}
    hubspot.script(reply(json=ready), *[httpx.ReadTimeout("slow") for _ in range(10)])
    with pytest.raises(HubwiseError) as caught:
        client.exports.download("5")
    assert "secret" not in str(caught.value)
    hubspot.replies.clear()


# Async


async def test_async_files(aclient: AsyncClient, hubspot: FakeHubSpot, sleeps: list[float]) -> None:
    page = {"paging": {"next": {"after": "a"}}}
    hubspot.script(
        reply(201, FILE), reply(202, {"id": "t"}), reply(json={"status": "PENDING"}),
        reply(json={"status": "COMPLETE", "result": FILE}),
        reply(json={"results": [FILE], **page}), reply(json={"results": []}),
        reply(json=FILE), httpx.Response(200, content=b"meow"), reply(json={"url": "https://cdn/x"}),
        reply(json=FILE), reply(json=FILE), reply(204), reply(204),
        reply(json={"results": [FOLDER], **page}), reply(json={"results": []}),
        reply(json=FOLDER), reply(201, FOLDER), reply(json=FOLDER), reply(204),
    )  # fmt: skip
    files = aclient.files
    assert (await files.upload(b"", name="a", folder_id="3")).id == "7"
    assert (await files.upload_from_url("https://example.com/a", folder_id="3")).id == "7"
    assert [file.id async for file in files.list()] == ["7"]
    await files.get("7")
    assert await files.download("7") == b"meow"
    assert await files.signed_url("7") == "https://cdn/x"
    await files.update("7", access="PRIVATE")
    await files.replace("7", b"")
    await files.delete("7")
    await files.purge("7")
    assert [folder.id async for folder in files.list_folders()] == ["3"]
    await files.get_folder("3")
    await files.create_folder("pets")
    await files.update_folder("3", name="x")
    await files.delete_folder("3")


async def test_async_imports_and_exports(aclient: AsyncClient, hubspot: FakeHubSpot, sleeps: list[float]) -> None:
    hubspot.script(
        reply(json=LINKS), reply(json=job("STARTED")), reply(json=job("PROCESSING")), reply(json=job("DONE")),
        reply(json={"results": [job("DONE")], "paging": {"next": {"after": "a"}}}), reply(json={"results": []}),
        reply(json={"results": [FAILURE], "paging": {"next": {"after": "a"}}}), reply(json={"results": []}),
        reply(json={}),
        reply(202, {"id": "5"}), reply(json=export("PROCESSING")), reply(json=export("DONE")),
        reply(json={"status": "COMPLETE", "result": "https://cdn/x"}), httpx.Response(200, content=b"a"),
    )  # fmt: skip
    seen: list[str] = []

    async def follow(state: Import) -> None:
        seen.append(state.state)

    result = await aclient.imports.run(
        ImportFile(b"Email\n", Contact, {"Email": Contact.email}, name="people.csv"),
        ImportFile(b"Contact\n", Company, {"Contact": LinkTo(Contact.email)}, name="firms.csv"),
        on_update=follow,
    )
    assert result.ok
    assert seen == ["PROCESSING", "DONE"]
    assert [item.id async for item in aclient.imports.list()] == ["9"]
    assert [item.line async for item in aclient.imports.failures("9")] == [4]
    await aclient.imports.cancel("9")
    states: list[Export] = []
    exported = await aclient.exports.run(Contact, on_update=states.append)
    assert [state.state for state in states] == ["DONE"]
    assert await aclient.exports.download(exported.id) == b"a"
