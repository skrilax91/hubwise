# Any endpoint

`request` calls any HubSpot endpoint and returns the decoded JSON. You keep authentication, quotas, retries and errors.

```python
from hubwise import Client

with Client("token") as hs:
    owners = hs.request("GET", f"/crm/owners/{hs.api_version}", params={"limit": "100"})
    for owner in owners["results"]:
        print(owner["email"])
```

Look up the path in the [HubSpot reference](https://developers.hubspot.com/docs/api-reference/overview): the place of the version varies from one API to another.

- A `POST` is not retried after a server error. If repeating it is harmless, pass `idempotent=True`.
- Pass `bucket="search"` for search endpoints and `bucket="associations"` for association endpoints, which have their own quotas.

If you use an endpoint often, [tell us](https://github.com/skrilax91/hubwise/issues/new/choose): it may deserve its own method.
