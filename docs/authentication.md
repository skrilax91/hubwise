# Authentication

## One account

Private apps and service keys have a token that does not expire. Pass it to the client:

```python
import os

from hubwise import Client

hs = Client(os.environ["HUBSPOT_TOKEN"])
```

## Tokens that expire

OAuth access tokens last 30 minutes. Instead of a token, pass a function that returns a valid one:

```python
import time

from hubwise import Client


class Tokens:
    def __init__(self) -> None:
        self._token = ""
        self._expires_at = 0.0

    def __call__(self) -> str:
        if time.monotonic() > self._expires_at - 60:
            self._token, lifetime = renew_my_token()  # your code
            self._expires_at = time.monotonic() + lifetime
        return self._token


hs = Client(auth=Tokens())
```

- The function is called before **every** request, retries included. Keep the token in memory until it is about to expire.
- If HubSpot answers 401, the function is called again. When it returns a different token, the request is sent once more.
- If you share the client between threads, protect the renewal with a lock. The same goes for concurrent tasks with `AsyncClient`.
- An exception raised by your function reaches the caller unchanged.

With `AsyncClient`, the function must be asynchronous:

```python
from hubwise import AsyncClient


async def current_token() -> str:
    return await read_token_from_my_database()  # your code


hs = AsyncClient(auth=current_token)
```

hubwise does not run the OAuth flow for you yet: it is on the [roadmap](../README.md#roadmap).

## Several accounts

Create one client per HubSpot account. Quotas are counted per account, so do not share a rate limiter between them.
