# Files

Store files in HubSpot, to attach them to records or use them in content. The token needs the `files` scope.

```python
from hubwise import Client

with Client("token") as hs:
    file = hs.files.upload("contract.pdf", folder_path="/contracts/2026")
    content = hs.files.download(file.id)
```

- Give the folder by path or by ID (`folder_id`). A path that does not exist is created.
- Files are **private** by default. Pass `access="PUBLIC_NOT_INDEXABLE"` to open them to anyone who has the address, and `"PUBLIC_INDEXABLE"` to let search engines find them too.
- If the name is taken, HubSpot picks another one. Pass `overwrite=True` to replace the file.
- `expires_in_days=30` deletes the file later, for good.
- To send a content that is not on disk, pass `bytes` with a name: `hs.files.upload(content, name="contract.pdf", folder_path="/contracts")`.

`upload_from_url` lets HubSpot fetch the file itself, and waits for it. With `AsyncClient`, send several files at once with `asyncio.gather`.

## Share a private file

```python
from hubwise import Client

with Client("token") as hs:
    print(hs.files.signed_url("123", expires_in=3600))
```

Anyone can open this address until it expires, here in an hour.

## Find and change files

```python
from hubwise import Client

with Client("token") as hs:
    folder = hs.files.get_folder("/contracts/2026")
    for file in hs.files.list(folder_id=folder.id, extension="pdf"):
        print(file.name, file.size)

    hs.files.update("123", name="signed contract", parent_folder_id=folder.id)
    hs.files.replace("123", "signed.pdf")
    hs.files.delete("123")
```

- `replace` keeps the ID, the address and the access, and needs a file with the same extension. It also cancels `expires_in_days`.
- `delete` hides the file, but HubSpot keeps the content. `purge` deletes it for good, as the GDPR requires.

## Folders

`list_folders`, `get_folder`, `create_folder`, `update_folder` and `delete_folder`.

:::warning

`delete_folder` also deletes the files and folders inside.

:::

## Attach a file to a record

In HubSpot, an attachment is a note that holds the file:

```python
from datetime import UTC, datetime

from hubwise import Client, Contact, CrmObject, Prop


class Note(CrmObject, object_type="notes"):
    body: Prop[str] = Prop("hs_note_body")
    date: Prop[datetime] = Prop("hs_timestamp")
    files: Prop[str] = Prop("hs_attachment_ids")


with Client("token") as hs:
    contact = hs.objects(Contact).get("jane@example.com", key=Contact.email)
    file = hs.files.upload("contract.pdf", folder_path="/contracts")
    note = hs.objects(Note).create(Note(body="Signed contract", date=datetime.now(UTC), files=file.id))
    hs.associations.create(note, contact)
```
