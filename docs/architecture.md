# Architecture

For contributors. The library separates **what to ask HubSpot** from **how to send it**.

```mermaid
flowchart LR
    U([Your code]) --> R["Resources<br><i>Objects, AsyncObjects…</i>"]
    R --> O["Operations<br><i>build requests, read responses</i>"]
    R --> T["Transports<br><i>sync and async</i>"]
    O --> M["Models<br><i>CrmObject, Prop, Filter</i>"]
    T --> L[Rate limiter]
    T --> P[Retry policy]
    T --> H([HubSpot])
```

An **operation** is a request and the function that reads its response. Building one does no I/O, so all the logic is written once and shared by both clients. **Resources** are the public methods. They come in pairs, and only do what differs between sync and async: execute and loop.

## Where things are

| Path in `src/hubwise` | Role |
| --- | --- |
| `client.py` | `Client` and `AsyncClient` |
| `crm/` | one module per CRM resource: its operations, then its sync and async classes |
| `crm/batch.py` | splitting, concurrency, partial failures, isolation of invalid inputs |
| `crm/search.py` | paging strategy |
| `crm/imports.py`, `crm/exports.py` | files of records, and waiting for HubSpot to process them |
| `email/` | one module per email resource, which can use `crm/batch.py` |
| `files.py` | files stored in HubSpot |
| `users.py` | users of the account, their roles and their teams |
| `models/` | typed records, conversions, filters |
| `models/schema.py` | properties, custom objects, pipelines and owners, as HubSpot describes them |
| `auth.py` | where tokens come from |
| `cli.py`, `codegen.py` | the `hubwise models` command, and the code it writes |
| `oauth.py` | OAuth flow and renewal of the tokens |
| `ratelimit.py`, `retry.py` | decisions only: they return a delay and never sleep |
| `webhooks.py` | signature of the requests sent by HubSpot, and their events |
| `errors.py` | every exception |
| `_core/` | private: transports, operations, shapes of HubSpot's JSON |

Dependencies go one way: `client` → `email` → `crm` → `models` and `_core`. `files` and `oauth` only use `_core`, and `webhooks` stands alone: it does no I/O.

## Add a resource

1. Describe the responses in `_core/wire.py`. Give a default to every field HubSpot may omit.
2. Create a module in `crm/` with an operations class. Set `idempotent=True` on a `POST` only if sending it twice is harmless.
3. Add the sync and async classes, expose them on both clients, and add the pair to `test_both_clients_expose_the_same_api`.
4. Test and document.

## Design decisions

**One generic class for all objects.** HubSpot gives nearly every object type the same routes, so contacts and custom objects share the same code.

**No `contact.save()`.** Network calls are visible where they happen, which prevents accidental loops of requests.

**Batch errors are returned.** Raising would hide what was saved in the other requests.

**The API version is a parameter.** Most routes are the same from one version to the next. Handle an exception where it occurs instead of duplicating a module per version.

**msgspec for decoding, httpx for transport.** They are the only two dependencies, and we intend to keep it that way.
