# Reliability

## Quotas

The client spaces out its requests to stay within your quotas. The default values suit every HubSpot plan. On Professional and Enterprise accounts, private apps can go faster:

```python
from hubwise import Client, InMemoryRateLimiter, RateLimits

hs = Client("token", rate_limiter=InMemoryRateLimiter(RateLimits.professional()))
```

| | Default | `professional()` |
| --- | --- | --- |
| Requests per 10 seconds | 100 | 190 |
| Association requests per 10 seconds | 100 | 150 |
| Searches per second | 5 | 5 |

See [HubSpot's usage guidelines](https://developers.hubspot.com/docs/developer-tooling/platform/usage-guidelines) for your exact limits.

The limiter works within one process. If several clients use the same token in a process, give them the same limiter.

### Several processes

If several processes use the same token, the simplest solution is to divide the quota between them, with `RateLimits(default=...)`.

To share the quota instead, use a library made for that. `rate_limiter` accepts any object with a `reserve` method (`areserve` for `AsyncClient`). It receives the quota to use, `"default"`, `"associations"` or `"search"`, and returns the number of seconds to wait, or `0` if it has already waited.

For example, with [pyrate-limiter](https://pypi.org/project/pyrate-limiter/) and Redis (`pip install pyrate-limiter redis`):

```python
from hubwise import Client
from pyrate_limiter import Duration, Limiter, Rate, RedisBucket
from redis import Redis

RATES = {
    "default": Rate(100, Duration.SECOND * 10),
    "associations": Rate(100, Duration.SECOND * 10),
    "search": Rate(5, Duration.SECOND),
}


class SharedLimiter:
    def __init__(self, redis: Redis, key: str) -> None:
        self._limiters = {
            bucket: Limiter(RedisBucket.init([rate], redis, f"{key}:{bucket}")) for bucket, rate in RATES.items()
        }

    def reserve(self, bucket: str) -> float:
        self._limiters[bucket].try_acquire(bucket)  # waits for its turn
        return 0


hs = Client("token", rate_limiter=SharedLimiter(Redis(), "hubspot:my-account"))
```

Use one key per HubSpot account, and the same one in all the processes.

With `AsyncClient`, the limiter is created in an `async` function:

```python
from hubwise import AsyncClient
from redis.asyncio import Redis as AsyncRedis


class AsyncSharedLimiter:
    def __init__(self, limiters: dict[str, Limiter]) -> None:
        self._limiters = limiters

    @classmethod
    async def create(cls, redis: AsyncRedis, key: str) -> "AsyncSharedLimiter":
        return cls(
            {
                bucket: Limiter(await RedisBucket.init([rate], redis, f"{key}:{bucket}"))
                for bucket, rate in RATES.items()
            }
        )

    async def areserve(self, bucket: str) -> float:
        await self._limiters[bucket].try_acquire_async(bucket)
        return 0


async def main() -> None:
    limiter = await AsyncSharedLimiter.create(AsyncRedis(), "hubspot:my-account")
    async with AsyncClient("token", rate_limiter=limiter) as hs:
        ...
```

pyrate-limiter relies on the clock of each machine: keep them synchronized. If a quota is exceeded anyway, the retries below take over.

## Retries

A failed request is sent again up to 4 times, with increasing delays, but only when that cannot create duplicates:

| Failure | Reads, updates, upserts, archives | Creations |
| --- | --- | --- |
| Quota reached, record locked (429, 423, 477) | retried | retried |
| HubSpot unreachable | retried | retried |
| Server error, response lost | retried | **not retried** |

hubwise does not wait when the daily quota is exhausted, or when HubSpot asks for more than `max_delay`: it raises the error immediately.

```python
from hubwise import Client, RetryPolicy

hs = Client("token", timeout=10, retry=RetryPolicy(max_retries=2, max_delay=10))
```

## Errors

```text
HubwiseError
├── APIError
│   ├── APIConnectionError       no response
│   ├── ResponseDecodeError      unexpected response
│   └── APIStatusError           error response
│       ├── BadRequestError      400
│       ├── AuthenticationError  401
│       ├── PermissionDeniedError 403
│       ├── NotFoundError        404
│       ├── ConflictError        409
│       ├── RateLimitError       429
│       └── ServerError          5xx
├── BatchError                   from raise_for_failures()
├── InvalidSignatureError        webhook that HubSpot did not sign
├── WebhookDecodeError           unexpected webhook body
├── PropertyDecodeError          value that does not match the model
└── SearchLimitError             more than 10,000 results
```

An `APIStatusError` has a `status_code`, `category`, `errors` and the `correlation_id` that HubSpot support asks for. Its `body` is the whole answer of HubSpot, for the details that have no attribute:

```python
from hubwise import BadRequestError, Client, Contact

with Client("token") as hs:
    try:
        hs.objects(Contact).update(Contact(id="123", email="not an email"))
    except BadRequestError as error:
        for detail in error.body.get("errors", []):
            print(detail["message"], detail.get("context"))
```

`body` is the decoded JSON, or the text when the answer is not JSON, as a proxy may send. When a whole request of a batch fails, find it in `failure.exception.body`.

## Proxies, certificates, HTTP/2

Pass your own [httpx](https://www.python-httpx.org) client as `http_client`. You are then responsible for closing it.
