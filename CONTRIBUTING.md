# Contributing to hubwise

Thank you for helping! Questions are welcome too: open a [discussion](https://github.com/skrilax91/hubwise/discussions).

## Set up

You need [uv](https://docs.astral.sh/uv/getting-started/installation/), which also installs the right Python version.

```sh
git clone https://github.com/skrilax91/hubwise && cd hubwise
uv sync
uv run pytest
```

Tests run in memory: you need neither a HubSpot account nor a token.

## Before you open a pull request

1. For anything larger than a fix, open an issue first so that we agree on the design.
2. Read [the architecture](docs/architecture.md): it tells where each kind of code goes.
3. Run the same checks as the CI:

   ```sh
   uv run ruff format
   uv run ruff check
   uv run mypy
   uv run pytest --cov
   ```

4. Update the documentation in `docs/` and add a line under "Unreleased" in `CHANGELOG.md` if users will notice the change.

## Preview the documentation

The pages are the Markdown files of `docs/`, and `website/` turns them into [the site](https://skrilax91.github.io/hubwise/) with [Docusaurus](https://docusaurus.io). With Node.js 24 or later:

```sh
cd website
npm ci
npm start
```

A new page also goes in `website/sidebars.ts`. `npm run build` fails on broken links. The site is published at each merge on `main`.

## Test against HubSpot

The tests in `e2e/` check our assumptions on a real account. They are optional, and **create and delete data: never use an account you care about**.

1. In a HubSpot test account, create a service key under Development > Keys > Service keys, with the read and write scopes of contacts, companies, deals and custom objects, for both `crm.objects` and `crm.schemas`, plus `tickets`, `crm.objects.owners.read`, `crm.lists.read`, `crm.lists.write`, `files`, `crm.import`, `crm.export`, `settings.users.read`, `settings.users.write`, `settings.users.teams.read`, `communication_preferences.read`, `communication_preferences.write`, `communication_preferences.statuses.batch.read` and `communication_preferences.statuses.batch.write`. The last two need Marketing Hub Enterprise. The account also needs a role and a team, made in its settings. HubSpot allows 30 exports a day, and each run makes two.
2. Put the key and the account ID in a `.env` file, which Git ignores:

   ```sh
   HUBSPOT_TOKEN=...
   HUBSPOT_TEST_ACCOUNT_ID=...
   ```

3. Run `uv run --env-file .env pytest e2e`. Nothing runs if the key belongs to another account.

The OAuth flow has its own check, as someone has to accept the installation in a browser. Run it when you change `oauth.py`:

1. Deploy the app of `e2e/oauth-app` with the [HubSpot CLI](https://developers.hubspot.com/docs/developer-tooling/local-development/hubspot-cli/install-the-cli): run `hs project upload --account <test account ID>` in that folder.
2. Copy the client ID and secret from the Auth tab of the app to `.env`, as `HUBSPOT_CLIENT_ID` and `HUBSPOT_CLIENT_SECRET`.
3. Run `uv run --env-file .env python e2e/oauth_install.py`, and accept the installation in the test account.

## Conventions

- **Both clients, always.** A method added to `Client` or its resources must exist in the async version with the same parameters. A test checks it.
- **The public API is recorded.** `tests/public_api.txt` lists every public name and signature, and a test compares it with the code. After an intended change, run `uv run python tests/test_public_api.py` and say it in the changelog. From 1.0, a line that is removed or changed is a breaking change: see [Versions and stability](docs/versioning.md).
- **No hidden requests.** Reading an attribute never calls HubSpot.
- **No silent failure.** If something was not saved, the caller must be able to tell.
- **Everything is typed.** mypy runs in strict mode.
- **Tests describe behavior.** Script HubSpot's answers with the `hubspot` fixture, then check what was sent and what comes out.
- **HubSpot's OpenAPI files stay out of the repository.** Their license does not allow redistribution. Rely on the [public documentation](https://developers.hubspot.com/docs/api-reference/overview).

Never paste a token or real customer data in an issue, a test or a pull request.

## Releasing (maintainers)

1. Set the version in `pyproject.toml`, run `uv lock`, and move the "Unreleased" entries of `CHANGELOG.md` under that version.
2. Merge, then push a tag with the same version: `git tag v0.1.0 && git push origin v0.1.0`.
3. The release workflow checks the tag, publishes to PyPI and creates the GitHub release.

By contributing, you agree that your work is released under the [Apache 2.0 license](LICENSE).
