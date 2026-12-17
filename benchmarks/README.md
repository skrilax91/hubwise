# Benchmarks

`compare.py` runs the same work with hubwise and with [hubspot-api-client](https://pypi.org/project/hubspot-api-client/), HubSpot's official library, against a fake HubSpot server on the same machine. No request reaches HubSpot.

```sh
uv run --with hubspot-api-client python benchmarks/compare.py
```

Each scenario handles 10,000 contacts with 8 properties, in requests of 100, and reads two properties of every record. The fake server runs in another process, so the client CPU time only counts the library. hubwise gets unlimited quotas, as the fake server has none.

## Results

On an Apple M4 Pro, with Python 3.14, hubwise 0.10, hubspot-api-client 13.0, httpx 0.29 and msgspec 0.23. Medians of 5 runs, 3 with latency.

When the server answers at once, only the libraries are measured. hubwise is 4 to 6 times faster:

| Scenario | hubspot-api-client | hubwise | hubwise async |
| --- | ---: | ---: | ---: |
| `list` | 0.36 s | 0.06 s | 0.09 s |
| `get_many` | 0.34 s | 0.06 s | 0.09 s |
| `update_many` | 0.36 s | 0.09 s | 0.11 s |

With 50 ms per request, closer to HubSpot, waiting dominates. `AsyncClient` sends 5 requests at a time, so its batches are 5 times faster:

| Scenario | hubspot-api-client | hubwise | hubwise async |
| --- | ---: | ---: | ---: |
| `list` | 6.37 s | 5.56 s | 5.65 s |
| `get_many` | 6.38 s | 5.54 s | 1.25 s |
| `update_many` | 6.40 s | 5.62 s | 1.28 s |

## What the numbers do not say

- `list` gains nothing from async: each page gives the cursor of the next one, so pages are read one after the other.
- Without latency, async is a little slower than sync: the event loop has a cost.
- Memory is about the same for both libraries, 11 to 12 MB for 10,000 records. `update_many` takes 16 MB with hubwise, as each object keeps track of its changes.
- Against HubSpot, quotas usually set the pace: 190 requests per 10 seconds on Professional and Enterprise accounts. See [Reliability](../docs/reliability.md).
