# Batches

Every batch method takes any number of inputs and splits them into requests.

| Method | Input |
| --- | --- |
| `get_many(ids)` | IDs, or values of a unique property with `key=Contact.email` |
| `history_many(objects_or_ids, Contact.email)` | objects or IDs, to read the [past values](records.md#property-history) of a property |
| `create_many(objects)` | new objects, with their [links](associations.md#create-a-record-with-its-links) if needed |
| `update_many(objects)` | objects with an ID, the unchanged ones are skipped |
| `upsert_many(objects, key=Contact.email)` | objects to create or update, matched on a unique property |
| `archive_many(objects_or_ids)` | objects or IDs |

`hs.associations` has its own: [`create_many`, `list_many` and `delete_many`](associations.md#many-links). So does [`hs.email.subscriptions`](email-subscriptions.md#batches).

## Handle failures

In a batch, some inputs can be saved while others are rejected. API errors are therefore **returned, not raised**:

```python
from hubwise import Client, Contact

contacts = [Contact(email="jane@example.com"), Contact(email="not an email")]

with Client("token") as hs:
    result = hs.objects(Contact).create_many(contacts)

    for contact in result.succeeded:
        print(contact.id)
    for failure in result.failed:
        print(failure.message, failure.inputs)

    result.raise_for_failures()  # if you prefer an exception
```

Always check `result.ok`, `result.failed` or call `raise_for_failures()`.

A failure holds:

- `inputs`: the objects or IDs concerned. It is empty if HubSpot does not tell which ones.
- `message`, `category` and `context`: the explanation given by HubSpot.
- `unanswered`: set when HubSpot accepted the request, but said nothing about these inputs. See below.
- `exception`: set when a whole request failed. If it is an `APIConnectionError` or a `ServerError` on `create_many`, HubSpot may have saved the records anyway: check before you send them again, or use `upsert_many`.

### When HubSpot does not answer

HubSpot can accept a request without saying what it did with some of the inputs, mostly when their records were merged into others. `update_many`, `create_many`, `upsert_many` and `associations.create_many` never count such inputs as saved: they are in `result.failed`, and `result.unanswered` lists them.

```python
from hubwise import Client, Contact

with Client("token") as hs:
    contacts = hs.objects(Contact)
    result = contacts.update_many([Contact(id="123", firstname="Jane")])
    for contact in result.unanswered:
        current = contacts.get(contact.ref.id)  # HubSpot finds a merged record by its old ID
        print(contact.id, "is now", current.id)
```

- Updated objects keep their changes, so you can give them the new ID and send them again.
- HubSpot may have processed the input anyway. It does create a link with a merged record, for example, but confirms it under the new ID.
- When HubSpot does follow the merge, the object succeeds and receives the new ID: compare it with yours if you store IDs.

### When one input rejects the others

HubSpot does not always sort the good inputs from the bad. A malformed email in `update_many`, for example, makes it reject the whole request, up to 100 objects, without saying which one is wrong.

hubwise then looks for the invalid input by sending half of the request, then half of what remains suspect, until it is alone. Inputs that are not suspect any more go back in the queue and leave in full requests. The valid inputs are saved, and you get one failure per invalid input.

- One invalid object costs about 8 more requests. Nothing is added when all inputs are valid.
- If HubSpot accepts nothing during a search, hubwise tries 3 other inputs of the request alone. If they are rejected too, the problem most likely concerns every object, such as a property that does not exist. hubwise stops there, after about 11 requests, and reports the remaining inputs of that request in a single failure.
- `create_many` is never split, because sending a creation twice could make duplicates. HubSpot already sorts invalid values for this one, but not invalid [links](associations.md#create-a-record-with-its-links): a single one rejects its whole request, and nothing is created.

## After a batch

Objects that succeed receive their ID, and their changes are marked as saved.

## Speed

`AsyncClient` sends 5 requests at a time. Change it with `max_concurrency`. The limit is usually your HubSpot quota: see [Reliability](reliability.md).
