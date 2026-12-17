# Testing your code

Test the code that uses hubwise without a HubSpot account: replace the network, and keep the real client. Your tests then cover the requests that are really sent, and the way their responses are read.

hubwise has no simulated HubSpot. You write the responses that your code should receive, with the `MockTransport` of [httpx](https://www.python-httpx.org/advanced/transports/#mock-transports), which is already installed with hubwise.

The examples use [pytest](https://docs.pytest.org), but any test framework works.

## First test

Give your functions the client as an argument, so that tests can pass their own:

```python
from hubwise import Client, Contact


def rename(hs: Client, email: str, firstname: str) -> None:
    contacts = hs.objects(Contact)
    contact = contacts.get(email, key=Contact.email)
    contact.firstname = firstname
    contacts.update(contact)
```

In the test, a function receives each request and returns the response:

```python
import json

import httpx
from hubwise import Client, RetryPolicy


def test_rename() -> None:
    requests: list[httpx.Request] = []

    def hubspot(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={"id": "123", "properties": {"firstname": "Jane"}})

    with httpx.Client(transport=httpx.MockTransport(hubspot)) as http:
        hs = Client("token", http_client=http, retry=RetryPolicy(base_delay=0))
        rename(hs, "jane@example.com", "Janet")

    read, update = requests
    assert read.method == "GET"
    assert update.method == "PATCH"
    assert json.loads(update.content) == {"properties": {"firstname": "Janet"}}
```

- `base_delay=0` removes the waiting time between [retries](reliability.md#retries), except when the response has a `Retry-After` header or the status 423.
- If your code makes different requests, choose the response from `request.method` and `request.url.path`.
- Create a client for each test: it remembers the requests already sent, to respect the quotas.

## Async

Use `httpx.AsyncClient` with `AsyncClient`. The function that answers does not change:

```python
import asyncio

import httpx
from hubwise import AsyncClient, Contact


def test_read() -> None:
    def hubspot(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"id": "123", "properties": {"firstname": "Jane"}})

    async def scenario() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(hubspot)) as http:
            hs = AsyncClient("token", http_client=http)
            contact = await hs.objects(Contact).get("123")
            assert contact.firstname == "Jane"

    asyncio.run(scenario())
```

## Errors

Return an error status to check how your code reacts. Here, HubSpot refuses every request because of the quota:

```python
import httpx
import pytest
from hubwise import Client, Contact, RateLimitError, RetryPolicy


def test_quota_reached() -> None:
    def hubspot(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, json={"message": "Too many requests", "category": "RATE_LIMITS"})

    with httpx.Client(transport=httpx.MockTransport(hubspot)) as http:
        hs = Client("token", http_client=http, retry=RetryPolicy(max_retries=0))
        with pytest.raises(RateLimitError):
            hs.objects(Contact).get("123")
```

To simulate a lost connection, raise `httpx.ReadTimeout("too slow")` instead of returning a response. Your code receives an `APIConnectionError`.

## Partial failures of a batch

HubSpot can save some inputs of a [batch](batches.md) and reject others. hubwise gives each input an `objectWriteTraceId`, which the response must repeat:

```python
import json

import httpx
from hubwise import Client, Contact


def test_invalid_email() -> None:
    def hubspot(request: httpx.Request) -> httpx.Response:
        valid, invalid = json.loads(request.content)["inputs"]
        saved = {"id": "1", "properties": valid["properties"], "objectWriteTraceId": valid["objectWriteTraceId"]}
        error = {
            "message": "Email address is invalid",
            "category": "VALIDATION_ERROR",
            "context": {"objectWriteTraceId": [invalid["objectWriteTraceId"]]},
        }
        return httpx.Response(207, json={"results": [saved], "errors": [error]})

    jane, unknown = Contact(email="jane@example.com"), Contact(email="not an email")
    with httpx.Client(transport=httpx.MockTransport(hubspot)) as http:
        result = Client("token", http_client=http).objects(Contact).create_many([jane, unknown])

    assert result.succeeded == [jane]
    assert result.failed[0].inputs == (unknown,)
```

An input that the response does not mention is a failure too: it is in `result.unanswered`.

## Shape of the responses

These are the fields that hubwise reads. HubSpot sends more, and you can leave them out.

| Call | JSON |
| --- | --- |
| `get`, `create`, `update` | `{"id": "123", "properties": {"email": "jane@example.com"}}` |
| `list`, `search` | `{"results": [record, ...], "paging": {"next": {"after": "100"}}}`, without `paging` on the last page |
| `count` | `{"results": [], "total": 42}` |
| `get_many`, `create_many`, `update_many`, `upsert_many` | `{"results": [record, ...], "errors": [error, ...]}` |
| `archive`, `archive_many` | no content, with the status 204 |
| Any error | `{"message": "...", "category": "..."}` |

In the results of `create_many` and `upsert_many`, each record also needs its `objectWriteTraceId`, as in the example above.

Property values are always text, as in HubSpot: `"42"`, `"true"`, or `null` when empty. For the other calls, copy the example of [HubSpot's reference](https://developers.hubspot.com/docs/api-reference/overview).

## Keep a few tests on a real account

These tests check your code, not HubSpot. They cannot tell you that a property does not exist, that a scope is missing, or that a new record takes a few seconds to appear in searches.

Run your most important scenarios on a [test account](https://developers.hubspot.com/docs/getting-started/account-types) too, with its own token. Never use an account you care about.
