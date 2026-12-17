# Migrating from hubspot-api-client

## Deadlines

| APIs | No longer supported from |
| --- | --- |
| v4 | March 30, 2027 |
| v1, v2, v3 | September 2027 |

"No longer supported" means no fixes and no stability guarantee. HubSpot has not announced a shutdown on those dates. Sources: [v4 announcement](https://community.hubspot.com/t/deprecating-support-for-hubspot-v4-apis/149567), [legacy APIs](https://developers.hubspot.com/changelog/legacy-apis-and-legacy-apps-whats-going-unsupported-and-when).

Both libraries can be installed side by side, so you can migrate one call at a time. Start with associations, which use v4.

## Equivalents

With `contacts = hs.objects(Contact)`:

| hubspot-api-client | hubwise |
| --- | --- |
| `HubSpot(access_token=...)` | `Client(...)` |
| `crm.contacts.basic_api.get_by_id(id)` | `contacts.get(id)` |
| `crm.contacts.basic_api.create(...)` | `contacts.create(Contact(...))`, with `links=[...]` for its associations |
| `crm.contacts.basic_api.update(id, ...)` | `contacts.update(contact)` |
| `crm.contacts.basic_api.archive(id)` | `contacts.archive(id)` |
| `crm.contacts.basic_api.merge(...)` | `contacts.merge(duplicate, into=contact)` |
| `crm.contacts.get_all()` | `contacts.list()` |
| `crm.contacts.search_api.do_search(...)` | `contacts.search(...)` |
| `crm.contacts.batch_api.create(...)` | `contacts.create_many(...)` |
| `crm.contacts.batch_api.read(...)` | `contacts.get_many(...)` |
| `crm.contacts.batch_api.update(...)` | `contacts.update_many(...)` |
| `crm.contacts.batch_api.upsert(...)` | `contacts.upsert_many(...)` |
| `crm.contacts.batch_api.archive(...)` | `contacts.archive_many(...)` |
| `properties_with_history=["email"]` | `contacts.history(id, Contact.email)`, or `history_many(ids, ...)` |
| `archived=True` | the same, on `get`, `list` and `get_many` |
| `crm.associations.v4.basic_api.create_default(...)` | `associations.create(...)` |
| `crm.associations.v4.basic_api.get_page(...)` | `associations.list(...)` |
| `crm.associations.v4.batch_api.create(...)` | `associations.create_many(...)` |
| `crm.associations.v4.batch_api.get_page(...)` | `associations.list_many(...)` |
| `crm.associations.v4.batch_api.archive(...)` | `associations.delete_many(...)` |
| `crm.properties.core_api.get_all(type)` | `properties.list(type)` |
| `crm.pipelines.pipelines_api.get_all(type)` | `pipelines.list(type)` |
| `crm.owners.owners_api.get_page()`, `crm.owners.get_all()` | `owners.list()` |
| `api_request({...})` | `request(...)` |

## What changes

- Properties are typed. `deal.amount` is a `Decimal`, not a string.
- Only the properties declared on the model are fetched, unless you [choose others](models.md#choose-the-properties-at-runtime).
- Errors have a `status_code` instead of `status`, and their `body` is already decoded.
- To update a record you have not loaded, build it with its ID: `contacts.update(Contact(id="123", firstname="Jane"))`.
- Batch methods split their inputs, and return errors instead of raising them. See [Batches](batches.md).
