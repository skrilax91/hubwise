# Batches

Every batch method takes any number of inputs and splits them into requests.

| Method | Input |
| --- | --- |
| `get_many(ids)` | IDs, or values of a unique property with `key=Contact.email` |
| `create_many(objects)` | new objects |
| `update_many(objects)` | objects with an ID, the unchanged ones are skipped |
| `upsert_many(objects, key=Contact.email)` | objects to create or update, matched on a unique property |
| `archive_many(objects_or_ids)` | objects or IDs |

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
- `exception`: set when a whole request failed. If it is an `APIConnectionError` or a `ServerError` on `create_many`, HubSpot may have saved the records anyway: check before you send them again, or use `upsert_many`.

### When one input rejects the others

HubSpot does not always sort the good inputs from the bad. A malformed email in `update_many`, for example, makes it reject the whole request, up to 100 objects, without saying which one is wrong.

hubwise then splits the request in two, again and again, until the invalid inputs are alone. The others are saved, and you get one failure per invalid input.

- One invalid object in a full request costs about 14 more requests. Nothing is added when all inputs are valid.
- If 3 successive splits save nothing, the problem most likely concerns every object, such as a property that does not exist. hubwise stops there, after 15 requests. Each failure then covers several inputs, and some of them may be valid.
- `create_many` is never split, because sending a creation twice could make duplicates. HubSpot already sorts invalid values for this one.

## After a batch

Objects that succeed receive their ID, and their changes are marked as saved.

## Speed

`AsyncClient` sends 5 requests at a time. Change it with `max_concurrency`. The limit is usually your HubSpot quota: see [Reliability](reliability.md).
