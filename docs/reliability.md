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

The limiter works within one process. If several clients use the same token in a process, give them the same limiter. If several processes do, divide the quota between them with `RateLimits(default=...)`, or write your own limiter: it is a class with one method, `reserve` (or `areserve` for `AsyncClient`), that returns how long to wait.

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
├── PropertyDecodeError          value that does not match the model
└── SearchLimitError             more than 10,000 results
```

An `APIStatusError` has a `status_code`, `category`, `errors` and the `correlation_id` that HubSpot support asks for.

## Proxies, certificates, HTTP/2

Pass your own [httpx](https://www.python-httpx.org) client as `http_client`. You are then responsible for closing it.
