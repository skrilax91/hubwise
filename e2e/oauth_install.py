"""Runs the whole OAuth flow on the test account. A person has to accept the installation in a browser.

uv run --env-file .env python e2e/oauth_install.py
"""

import asyncio
import os
import secrets
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlsplit

from hubwise import (
    AsyncClient,
    AsyncOAuthApp,
    AuthenticationError,
    BadRequestError,
    Client,
    Contact,
    OAuthApp,
    OAuthTokens,
)

REDIRECT_URI = "http://localhost:3000/callback"
SCOPES = ["oauth", "crm.objects.contacts.read"]


def wait_for_code(state: str) -> str:
    """Serve ``REDIRECT_URI`` until HubSpot sends the user back with the right state."""
    codes: list[str] = []

    class Callback(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            query = parse_qs(urlsplit(self.path).query)
            accepted = "code" in query and secrets.compare_digest(query.get("state", [""])[0], state)
            if accepted:
                codes.append(query["code"][0])
            self.send_response(200 if accepted else 400)
            self.end_headers()
            self.wfile.write(b"Done, you can close this page." if accepted else b"Unexpected request.")

        def log_message(self, format: str, *args: object) -> None:
            """Stay silent: the default log would show the code."""

    with HTTPServer(("localhost", 3000), Callback) as server:
        while not codes:
            server.handle_request()
    return codes[0]


def check(label: str, condition: bool) -> None:
    print("ok  " if condition else "FAIL", label)
    if not condition:
        raise SystemExit(1)


def check_client(app: OAuthApp, tokens: OAuthTokens) -> OAuthTokens:
    """Use the tokens, then make HubSpot refuse one to see it renewed. Return the last tokens."""
    with Client(auth=app.auth(tokens)) as hs:
        hs.objects(Contact).count()
        check("the client works with the first access token", True)

    saved: list[OAuthTokens] = []
    broken = OAuthTokens(access_token="not-a-token", refresh_token=tokens.refresh_token, expires_at=tokens.expires_at)
    with Client(auth=app.auth(broken, on_refresh=saved.append)) as hs:
        hs.objects(Contact).count()
    check("a token refused by HubSpot is renewed once", len(saved) == 1)
    print("    the refresh token changed:", saved[0].refresh_token != tokens.refresh_token)
    return saved[0]


async def check_async_client(client_id: str, client_secret: str, tokens: OAuthTokens) -> None:
    async with (
        AsyncOAuthApp(client_id, client_secret, redirect_uri=REDIRECT_URI) as app,
        AsyncClient(auth=app.auth(tokens.refresh_token)) as hs,
    ):
        await asyncio.gather(*(hs.request("GET", "/crm/objects/2026-09/contacts") for _ in range(5)))
    check("the async client works from a refresh token", True)


def main() -> None:
    client_id, client_secret = os.environ["HUBSPOT_CLIENT_ID"], os.environ["HUBSPOT_CLIENT_SECRET"]
    expected = os.environ["HUBSPOT_TEST_ACCOUNT_ID"]
    with OAuthApp(client_id, client_secret, redirect_uri=REDIRECT_URI) as app:
        state = secrets.token_urlsafe()
        url = app.authorization_url(SCOPES, state=state)
        print(f"Install the app in account {expected}:\n{url}\n")
        webbrowser.open(url)
        code = wait_for_code(state)
        tokens = app.exchange(code)
        try:
            check(f"the app is installed in account {expected}", tokens.account_id == expected)
            check("the requested scopes are granted", set(SCOPES) <= set(tokens.scopes))
            try:
                app.exchange(code)
            except BadRequestError as error:
                check(f"a code only works once ({error.category})", True)
            else:
                check("a code only works once", False)
            for token, kind in ((tokens.access_token, "access_token"), (tokens.refresh_token, "refresh_token")):
                info = app.introspect(token, kind="access_token" if kind == "access_token" else "refresh_token")
                check(f"introspect knows the {kind}", info.active and info.account_id == expected)
            tokens = check_client(app, tokens)
            asyncio.run(check_async_client(client_id, client_secret, tokens))
        finally:
            app.revoke(tokens.refresh_token)
        try:
            app.auth(tokens.refresh_token)()
        except AuthenticationError as error:
            check(f"a revoked token cannot be renewed ({error.category})", True)
        else:
            check("a revoked token cannot be renewed", False)


if __name__ == "__main__":
    main()
