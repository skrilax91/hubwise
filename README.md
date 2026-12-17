<p align="center">
  <a href="https://skrilax91.github.io/hubwise/"><img src="https://raw.githubusercontent.com/skrilax91/hubwise/main/docs/assets/banner.svg" alt="hubwise, a community-built Python SDK for HubSpot" width="100%"></a>
</p>

<p align="center">
  <a href="https://github.com/skrilax91/hubwise/actions/workflows/ci.yml"><img src="https://github.com/skrilax91/hubwise/actions/workflows/ci.yml/badge.svg" alt="CI status"></a>
  <a href="https://pypi.org/project/hubwise/"><img src="https://img.shields.io/pypi/v/hubwise?color=0d9488" alt="Version on PyPI"></a>
  <a href="https://skrilax91.github.io/hubwise/docs"><img src="https://img.shields.io/badge/docs-online-0d9488" alt="Documentation"></a>
  <img src="https://img.shields.io/badge/python-3.14+-3776ab?logo=python&logoColor=white" alt="Python 3.14+">
  <img src="https://img.shields.io/badge/HubSpot_API-2026--09-0d9488" alt="HubSpot API version 2026-09">
  <img src="https://img.shields.io/badge/mypy-strict-6366f1" alt="Checked with mypy in strict mode">
  <a href="https://github.com/skrilax91/hubwise/blob/main/LICENSE"><img src="https://img.shields.io/github/license/skrilax91/hubwise?color=6366f1" alt="Apache 2.0 license"></a>
  <a href="https://github.com/skrilax91/hubwise/blob/main/CONTRIBUTING.md"><img src="https://img.shields.io/badge/PRs-welcome-fbbf24" alt="Pull requests welcome"></a>
</p>

<p align="center">
  <a href="https://skrilax91.github.io/hubwise/docs/getting-started"><b>Get started</b></a> ·
  <a href="https://skrilax91.github.io/hubwise/docs"><b>Documentation</b></a> ·
  <a href="#roadmap"><b>Roadmap</b></a> ·
  <a href="https://github.com/skrilax91/hubwise/discussions"><b>Discussions</b></a> ·
  <a href="https://github.com/skrilax91/hubwise/blob/main/CONTRIBUTING.md"><b>Contribute</b></a>
</p>

HubSpot is retiring its v1 to v4 APIs in favor of [date-based versions](https://developers.hubspot.com/docs/developer-tooling/platform/versioning). **hubwise** is a Python SDK designed for the new ones: your CRM records are typed Python objects, and the library takes care of batches, quotas and retries.

```python
from hubwise import AsyncClient, Contact, Prop


class Lead(Contact):
    score: Prop[int] = Prop("lead_score")


async with AsyncClient(token) as hs:
    leads = hs.objects(Lead)

    async for lead in leads.search(Lead.score > 50, Lead.email.is_known()):
        lead.score = (lead.score or 0) + 1
        await leads.update(lead)  # sends the score, and nothing else

    result = await leads.upsert_many(new_leads, key=Lead.email)
    print(len(result.succeeded), "saved,", len(result.failed), "rejected")
```

> [!NOTE]
> hubwise is in **alpha**: the API may still change between versions. It is the right time to [tell us what you need](https://github.com/skrilax91/hubwise/discussions).

## Why hubwise

| | |
| --- | --- |
| 🎯 **Typed properties** | `lead.score` is an `int`, not a string. Your editor knows it, and so does mypy. |
| 🪄 **Generated models** | `hubwise models` writes the classes from the properties of your account. |
| 🔎 **Searches in Python** | Write `Lead.score > 50`. Results are not capped at 10,000. |
| 📦 **Batches without surprises** | Inputs are split for you, and one invalid record does not block the others. |
| ✏️ **Minimal updates** | Only the properties you changed are sent. |
| 🚦 **Quotas respected** | Requests are paced before HubSpot answers 429, and retried only when it is safe. |
| 🔁 **Sync and async** | `Client` and `AsyncClient` have the same methods, and tests enforce it. |
| 🚪 **No dead end** | `hs.request(...)` reaches any endpoint that has no dedicated method yet. |

## Installation

hubwise requires Python 3.14 or later.

```sh
pip install hubwise
```

Then follow the [getting started guide](https://skrilax91.github.io/hubwise/docs/getting-started). Coming from `hubspot-api-client`? Read the [migration guide](https://skrilax91.github.io/hubwise/docs/migrating).

## Roadmap

- [x] CRM objects, standard and custom: read, write, search, merge, batches, property history
- [x] Associations, with labels
- [x] Access to any endpoint
- [x] Properties, pipelines and owners
- [x] OAuth: installation and renewal of the tokens
- [x] Command line tool that generates your models from your HubSpot account
- [x] Webhooks: signatures and events
- [x] Custom objects: create and change them
- [x] Lists and their members
- [x] Files, imports and exports

Something missing? [Open an issue](https://github.com/skrilax91/hubwise/issues/new/choose) or vote for an existing one with 👍.

## Join in

hubwise is built by people who integrate with HubSpot, and every contribution helps:

- 💬 [Ask a question or share an idea](https://github.com/skrilax91/hubwise/discussions)
- 🐛 [Report a bug](https://github.com/skrilax91/hubwise/issues/new/choose)
- 🌱 [Pick a good first issue](https://github.com/skrilax91/hubwise/labels/good%20first%20issue)
- 🛠️ [Read the contributing guide](https://github.com/skrilax91/hubwise/blob/main/CONTRIBUTING.md): you need one tool and three commands
- ⭐ Star the repository, so that others can find it

<a href="https://github.com/skrilax91/hubwise/graphs/contributors">
  <img src="https://contrib.rocks/image?repo=skrilax91/hubwise" alt="Contributors">
</a>

## License

[Apache 2.0](https://github.com/skrilax91/hubwise/blob/main/LICENSE). hubwise is an independent project, not affiliated with or endorsed by HubSpot, Inc. HubSpot is a trademark of HubSpot, Inc.
