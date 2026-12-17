# Reliability

hubwise paces its requests, repeats those that failed when it is safe, and raises precise errors for the rest. The default settings suit most projects.

## Quotas

The client spaces out its requests to stay within your quotas. It starts with values that suit every HubSpot plan, then follows the general limit that HubSpot announces in its responses, so there is nothing to set for most projects.

HubSpot does not announce the limits of searches and associations. On Professional and Enterprise accounts, private apps can link records faster:

```python
from hubwise import Client, InMemoryRateLimiter, RateLimits

hs = Client("token", rate_limiter=InMemoryRateLimiter(RateLimits.professional()))
```

| | Default | `professional()` |
| --- | --- | --- |
| Requests per 10 seconds | 100, then the limit of the account | 190 |
| Association requests per 10 seconds | 100 | 150 |
| Searches per second | 5 | 5 |

The limits you give are kept as they are, whatever HubSpot announces. See [HubSpot's usage guidelines](https://developers.hubspot.com/docs/developer-tooling/platform/usage-guidelines) for your exact limits.

During a long burst, HubSpot may still refuse a few requests, as it does not count them exactly like the limiter. They are [sent again](#retries).

The limiter works within one process. If several clients use the same token in a process, give them the same limiter.

### Several processes

If several processes use the same token, the simplest solution is to divide the quota between them, with `RateLimits(default=...)`. Without it, each process follows the limit of the whole account, and HubSpot refuses more requests.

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

### Follow the real quotas

HubSpot tells in most responses what remains of your quotas, calls of other apps included. A limiter that also inherits from `QuotaObserver` receives it at the end of each request. It can then adapt to the account, or limit the number of simultaneous requests:

```python
from threading import Semaphore

from hubwise import Bucket, Client, InMemoryRateLimiter, Quota, QuotaObserver


class CarefulLimiter(QuotaObserver):
    """At most 10 requests at a time, and 1,000 calls a day left to the other apps."""

    def __init__(self) -> None:
        self._limiter = InMemoryRateLimiter()
        self._running = Semaphore(10)
        self._daily_remaining: int | None = None

    def reserve(self, bucket: Bucket) -> float:
        if self._daily_remaining is not None and self._daily_remaining < 1_000:
            raise RuntimeError("the daily quota is almost exhausted")
        self._running.acquire()
        return self._limiter.reserve(bucket)

    def completed(self, bucket: Bucket, quota: Quota | None) -> None:
        self._running.release()
        self._limiter.completed(bucket, quota)
        if quota and quota.daily_remaining is not None:
            self._daily_remaining = quota.daily_remaining


hs = Client("token", rate_limiter=CarefulLimiter())
```

- `completed` is called once for each `reserve` that returned, even if the request failed. Each retry is a new request.
- `limit`, `remaining` and `interval` describe the short window, `daily_limit` and `daily_remaining` the day. Any of them can be `None`: searches, for example, only give the daily quota.
- `quota` is `None` when there is no response, or when it says nothing about quotas.
- This example stops until you create another limiter: a real one would try again the next day.

With `AsyncClient`, inherit from `AsyncQuotaObserver` and write `async def acompleted`. It is called even if the request is cancelled.

## Retries

A failed request is sent again up to 4 times, with increasing delays, but only when that cannot create duplicates:

| Failure | Reads, updates, upserts, archives | Creations, merges |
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

Pass your own [httpx](https://www.python-httpx.org) client as `http_client`. You are then responsible for closing it. It also lets you [test your code](testing.md) without a HubSpot account.
