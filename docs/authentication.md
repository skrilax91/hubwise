# Authentication

## One account

Private apps and service keys have a token that does not expire. Pass it to the client:

```python
import os

from hubwise import Client

hs = Client(os.environ["HUBSPOT_TOKEN"])
```

## OAuth

Use OAuth when several HubSpot accounts install your app. Create one `OAuthApp` with the settings of the app, and keep it for the life of your program:

```python
import os

from hubwise import OAuthApp

app = OAuthApp(
    os.environ["HUBSPOT_CLIENT_ID"],
    os.environ["HUBSPOT_CLIENT_SECRET"],
    redirect_uri="https://example.com/hubspot/callback",
)
```

### Install the app

Send the user to HubSpot, with a random `state` that you keep in their session:

```python
import secrets

session["state"] = secrets.token_urlsafe()
url = app.authorization_url(
    ["oauth", "crm.objects.contacts.read"],
    optional_scopes=["crm.objects.deals.read"],
    state=session["state"],
)
```

HubSpot then redirects to your `redirect_uri` with a `code` and the same `state`. Check the state, or someone could link their own HubSpot account to your user. Then exchange the code, which only works once:

```python
if not secrets.compare_digest(query["state"], session["state"]):
    raise PermissionError("this answer does not come from the user we sent to HubSpot")
tokens = app.exchange(query["code"])
save_tokens(tokens.account_id, tokens)  # your code, see below
```

The refresh token gives access to the account: store it like a password. Token sizes vary, so do not limit the length of the column. `tokens.scopes` lists what was granted, as HubSpot drops the optional scopes that an account cannot have.

### Store the tokens

hubwise does not store anything: you choose where the tokens go. Here is an example with a SQL database, where `db` is your connection:

```python
from datetime import datetime

from hubwise import OAuthTokens


def save_tokens(account_id: str, tokens: OAuthTokens) -> None:
    db.execute(
        "INSERT INTO hubspot_tokens (account_id, access_token, refresh_token, expires_at) VALUES (?, ?, ?, ?) "
        "ON CONFLICT (account_id) DO UPDATE SET access_token = excluded.access_token, "
        "refresh_token = excluded.refresh_token, expires_at = excluded.expires_at",
        (account_id, tokens.access_token, tokens.refresh_token, tokens.expires_at.isoformat()),
    )
    db.commit()


def load_tokens(account_id: str) -> OAuthTokens:
    access_token, refresh_token, expires_at = db.execute(
        "SELECT access_token, refresh_token, expires_at FROM hubspot_tokens WHERE account_id = ?", (account_id,)
    ).fetchone()
    return OAuthTokens(
        access_token=access_token, refresh_token=refresh_token, expires_at=datetime.fromisoformat(expires_at)
    )
```

### Use the account

```python
from functools import partial

from hubwise import Client

hs = Client(auth=app.auth(load_tokens(account_id), on_refresh=partial(save_tokens, account_id)))
```

Access tokens last 30 minutes. They are renewed a minute before they expire, or as soon as HubSpot refuses them, once for all the threads or tasks that share the client.

- `on_refresh` receives the new tokens each time they change. HubSpot currently keeps the same refresh token, but may send another one. If your function raises an exception, the request that needed the token fails with it.
- If you only stored the refresh token, `app.auth(refresh_token)` works too. A new access token is then requested each time your program starts.
- If HubSpot refuses to renew the token, for example because the app was uninstalled, you get an `AuthenticationError`. Ask the user to install the app again.

### Other calls

```python
info = app.introspect(tokens.access_token)
print(info.active, info.account_id, info.user_email, info.scopes)

app.revoke(tokens.refresh_token)
```

When the token, the client ID or the secret is wrong, HubSpot does not report an error: `introspect` gives `active=False`, and `revoke` seems to succeed.

`AsyncOAuthApp` has the same methods for `AsyncClient`. They are asynchronous, `on_refresh` included, except `authorization_url` and `auth`.

## Your own source of tokens

If another service manages your tokens, pass a function that returns a valid one:

```python
from hubwise import Client


def current_token() -> str:
    return read_token_from_my_vault()  # your code


hs = Client(auth=current_token)
```

- The function is called before **every** request, retries included. Keep the token in memory until it is about to expire.
- If HubSpot answers 401, the function is called again. When it returns a different token, the request is sent once more.
- If you share the client between threads, protect the renewal with a lock. The same goes for concurrent tasks with `AsyncClient`.
- An exception raised by your function reaches the caller unchanged.

With `AsyncClient`, the function must be asynchronous.

## Several accounts

Create one client per HubSpot account. Quotas are counted per account, so do not share a rate limiter between them.
