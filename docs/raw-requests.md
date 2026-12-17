# Any endpoint

`request` calls any HubSpot endpoint and returns the decoded JSON. You keep authentication, quotas, retries and errors.

```python
from hubwise import Client

with Client("token") as hs:
    account = hs.request("GET", "/account-info/2026-03/details")
    print(account["portalId"])
```

Look up the path in the [HubSpot reference](https://developers.hubspot.com/docs/api-reference/overview): the place of the version varies from one API to another.

- A `POST` is not retried after a server error. If repeating it is harmless, pass `idempotent=True`.
- Pass `bucket="search"` for search endpoints and `bucket="associations"` for association endpoints, which have their own quotas.

To send files, pass `files`, as pairs of a field name and a path, and the other fields as `form`. Files are read while they are sent, so a large one does not fill the memory:

```python
from hubwise import Client

with Client("token") as hs:
    hs.request(
        "POST", "/cms/hubdb/2026-09/tables/cars/draft/import", form={"config": "{}"}, files=[("file", "cars.csv")]
    )
```

If you use an endpoint often, [tell us](https://github.com/skrilax91/hubwise/issues/new/choose): it may deserve its own method.
