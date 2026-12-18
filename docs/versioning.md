# Versions and stability

From 1.0, hubwise follows [semantic versioning](https://semver.org): an update that does not change the first number never breaks your code. Until then, a minor version can still break it, and the [changelog](https://skrilax91.github.io/hubwise/changelog) says how to adapt.

## What the promise covers

It covers what you import from `hubwise`, and what you reach from a client, such as `hs.objects(Contact)` or `hs.lists`. It also covers the commands and options of the `hubwise` command line.

```python
from hubwise import BatchResult, Contact


def report(result: BatchResult[Contact, Contact]) -> None:
    for failure in result.failed:
        print(failure.message, failure.inputs)
```

Modules such as `hubwise.crm` are internal, even when their names have no underscore. They can change in any version. The models that `hubwise generate` writes can also improve from one version to the next.

Fields that HubSpot fills, such as `Import.state` or `SubscriptionStatus.status`, are plain strings. HubSpot can add a value without breaking your code. Arguments that you send use precise types, so that your type checker catches a misspelled value.

## Deprecations

Nothing public is removed before 2.0. When a name is replaced, the old one keeps working and raises a `DeprecationWarning` that names the new one.

To find these calls before they are removed, turn the warnings into errors in your tests:

```toml
[tool.pytest.ini_options]
filterwarnings = ["error::DeprecationWarning"]
```

## HubSpot versions

hubwise sends the HubSpot version given by `DEFAULT_API_VERSION`, today `2026-09`. Pin it to keep the same one through updates:

```python
from hubwise import Client

hs = Client("pat-...", api_version="2026-09")
```

When HubSpot releases a stable version, a minor version of hubwise supports it. The default moves to it in a later minor version, announced in the changelog, and never in a patch. A HubSpot version stays supported as long as HubSpot supports it, which is 18 months after its release.

Beta versions, such as `2027-03-beta`, are accepted but not covered by the promise.

## Python versions

hubwise needs Python 3.14 or later. Support for a Python version ends in a minor version, never before the end of life of that version.
