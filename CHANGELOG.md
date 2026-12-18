# Changelog

This project follows [semantic versioning](https://semver.org). Before 1.0, minor versions may contain breaking changes.

## Unreleased

## 0.12.0 (2026-12-18)

- `hs.users`: list, invite, change and remove the users of the account, and read their roles and teams. See the [guide](https://skrilax91.github.io/hubwise/docs/users).
- **`Import.metadata` and `ImportFailure.source` are no longer public.** Use `Import.counters`, `Import.list_id`, `ImportFailure.line` and `ImportFailure.row`, which give the same values.
- `hs.email.subscriptions.types()` returns a `Sequence`, like the other methods that read a whole collection.
- New page: [versions and stability](https://skrilax91.github.io/hubwise/docs/versioning), the rules that apply from 1.0.

## 0.11.0 (2026-12-18)

- `hs.email.subscriptions`: read and record which emails people accept to receive, for one person or in batches, and opt them out of all emails. See the [guide](https://skrilax91.github.io/hubwise/docs/email-subscriptions).
- New pages: [testing code that uses hubwise](https://skrilax91.github.io/hubwise/docs/testing), and a [speed comparison](https://github.com/skrilax91/hubwise/tree/main/benchmarks) with hubspot-api-client.

## 0.10.0 (2026-12-17)

- **Assigning an attribute that the model does not declare raises an `AttributeError`**, so that a misspelled property is no longer left out silently. If your subclasses store data of their own, declare it with a type, such as `source: str`.
- `hs.associations.list_many` and `delete_many`: read and remove the links of many records in batches.
- `create` and `create_many` take `links`: create records already associated with others, in the same request.
- `get`, `list` and `get_many` take `archived=True` to read the records in the recycle bin, and `archived_at` tells when a record was archived. A model cannot declare a property under this name any more: use `other_name: Prop[...] = Prop("archived_at")`.
- `hs.objects(Contact).history("123", Contact.firstname)` and `history_many`: read every value that a property had, when it changed and what changed it.
- `hs.objects(Contact).merge(duplicate, into=contact)`: merge two records.

## 0.9.0 (2026-12-17)

- `APIStatusError.body`: the whole answer of HubSpot, to read the details that have no attribute.
- Batch writes report the inputs that HubSpot did not answer about, in `result.failed` and `result.unanswered`. They were silently left out, with `result.ok` still true.
- `hs.objects(model, properties=...)`: choose at runtime the properties to read.
- A `Retry-After` header that holds a date is honored.
- `QuotaObserver` and `AsyncQuotaObserver`: a rate limiter can be told when each request ends, with the quotas that HubSpot gives in its response.
- The default limiter follows the general limit of the account: 190 requests per 10 seconds instead of 100 on Professional and Enterprise accounts. Limits given with `RateLimits` are kept. **If several processes share a token, divide the quota between them with `RateLimits(default=...)`.**

## 0.8.0 (2026-12-17)

- `hs.files`: upload, download, list, change and delete files, and manage their folders.
- `hs.imports`: import one or several CSV or Excel files, linked or not, and follow the progress.
- `hs.exports`: export the records that match filters, or the members of a list.
- `hs.request` sends files, with `form` and `files`.

## 0.7.0 (2026-12-17)

- `hs.lists`: read lists and their members, add and remove members.

## 0.6.0 (2026-12-17)

- `hs.schemas.add_association` and `remove_association`: relate a custom object to another type after its creation.

## 0.5.0 (2026-12-17)

- `hs.schemas`: list, create, change and delete custom objects.

## 0.4.0 (2026-12-16)

- `read_webhook` and `verify_request`: check that a request comes from HubSpot, and read the events of webhooks.

## 0.3.0 (2026-12-16)

- `hubwise models`: a command that writes your models from the properties of your HubSpot account.

## 0.2.0 (2026-12-16)

- `OAuthApp` and `AsyncOAuthApp`: install an app in HubSpot accounts, and renew their tokens automatically.

## 0.1.0 (2026-12-16)

First version:

- Typed models with change tracking, for standard and custom objects.
- Read, create, update, upsert, archive and search CRM records, one by one or in batches. Invalid inputs of a batch are isolated so that the others are saved.
- Associations between records, with labels.
- Properties, property groups, pipelines and owners.
- Rate limiting and safe retries.
- Synchronous and asynchronous clients.
- Fixed access tokens, or a token provider for tokens that expire.
