# Lists

Read the lists of an account, and choose the records they hold. HubSpot also calls them segments.

```python
from hubwise import Client, Contact

with Client("token") as hs:
    for item in hs.lists.list(object_type=Contact):
        print(item.id, item.name, item.processing_type)

    vip = hs.lists.get_by_name(Contact, "VIP customers")
```

The ID of a list differs from one account to another. In a script that runs on both a sandbox and a production account, find the list by name.

The token needs the `crm.lists.read` scope, and `crm.lists.write` to change the members.

## Types of lists

`processing_type` tells how a list gets its members:

| Type | Members | Can you change them? |
| --- | --- | --- |
| `MANUAL` | The ones you add. The list has no filters. | Yes |
| `DYNAMIC` | HubSpot applies filters all the time: records enter and leave as their data changes. | No |
| `SNAPSHOT` | HubSpot applies filters once, when the list is created. | Yes |

In HubSpot's interface, `DYNAMIC` lists are called active, and the other two static.

## Read the members

`members` iterates over record IDs. Pass them to `get_many` to fetch the records:

```python
from hubwise import Client, Contact

with Client("token") as hs:
    vip = hs.lists.get_by_name(Contact, "VIP customers")
    result = hs.objects(Contact).get_many(hs.lists.members(vip.id))
    for contact in result.succeeded:
        print(contact.email)
```

With `AsyncClient`, collect the IDs first: `[id async for id in hs.lists.members(vip.id)]`.

To get all the members in a file, see [exports](imports-exports.md#export-records).

## Add and remove members

```python
from hubwise import Client, Contact

with Client("token") as hs:
    vip = hs.lists.get_by_name(Contact, "VIP customers")
    jane = hs.objects(Contact).get("jane@example.com", key=Contact.email)

    hs.lists.add_members(vip.id, [jane, "12345"]).raise_for_failures()
    hs.lists.remove_members(vip.id, [jane]).raise_for_failures()
```

Both methods take objects or IDs, any number of them, and work like the other [batch methods](batches.md): check the result. A record that does not exist is in `result.failed`. Adding a member twice, or removing a record that is not a member, is not an error.

- The records must be of the type of the list. An ID alone does not tell its type: if you pass a company to a list of contacts, HubSpot looks for a contact with the same ID.
- HubSpot refuses to change the members of a `DYNAMIC` list.

## Create, change or delete a list

There is no dedicated method. Use [`request`](raw-requests.md):

```python
from hubwise import Client

with Client("token") as hs:
    body = {"name": "VIP customers", "objectTypeId": "0-1", "processingType": "MANUAL"}
    created = hs.request("POST", f"/crm/lists/{hs.api_version}", json=body)["list"]
    hs.request("DELETE", f"/crm/lists/{hs.api_version}/{created['listId']}")
```

A new list takes a few seconds to appear in `hs.lists.list()`, but `get` and `get_by_name` find it at once. `get` still returns a deleted list, with `deleted_at` set. See HubSpot's [guide](https://developers.hubspot.com/docs/api-reference/latest/crm/lists/guide) for filters and folders.
