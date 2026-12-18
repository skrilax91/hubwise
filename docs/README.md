# Introduction

hubwise is an unofficial Python SDK for HubSpot's date-based APIs. Your CRM records are typed Python objects, and the library takes care of batches, quotas and retries.

New here? Start with [Getting started](getting-started.md). Coming from `hubspot-api-client`? Read the [migration guide](migrating.md).

**First steps**

- [Getting started](getting-started.md): install, authenticate, make a first request
- [Models](models.md): declare the properties you need, or generate them from your account
- [Migrating from hubspot-api-client](migrating.md): deadlines and equivalents

**Work with records**

- [Records](records.md): read, create, update, archive and merge them, and see their past values
- [Searching](search.md): filters, sorting, large result sets
- [Batches](batches.md): write many records and handle partial failures
- [Associations](associations.md): link records together
- [Lists](lists.md): read lists, add and remove their members
- [Imports and exports](imports-exports.md): move large volumes of records with files

**Email**

- [Email subscriptions](email-subscriptions.md): read and record which emails people accept to receive

**Manage an account**

- [Properties, custom objects, pipelines and owners](account-settings.md): read and change the settings of an account
- [Files](files.md): store files in HubSpot
- [Users and teams](users.md): invite users, give them roles and teams

**Run in production**

- [Authentication](authentication.md): OAuth, your own source of tokens, several accounts
- [Reliability](reliability.md): quotas, retries, errors and timeouts
- [Webhooks](webhooks.md): check that requests come from HubSpot, and read their events
- [Any endpoint](raw-requests.md): call what has no dedicated method yet
- [Testing your code](testing.md): write tests that do not need a HubSpot account
- [Versions and stability](versioning.md): what an update can change, and how HubSpot versions are followed

**Contribute**

- [Architecture](architecture.md): how the code is organized

These pages follow the `main` branch. What is not released yet is listed under "Unreleased" in the [changelog](https://skrilax91.github.io/hubwise/changelog).
