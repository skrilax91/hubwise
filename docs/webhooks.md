# Webhooks

HubSpot can call your server when something changes in an account. Anyone who knows the address of your server can call it too, so check the signature of each request before you use it.

hubwise checks the signature and reads the events. Receiving requests and processing events in the background stay the job of your web framework and your task queue.

## Receive events

With FastAPI, for example:

```python
import os

from fastapi import FastAPI, Request, Response
from hubwise import InvalidSignatureError, read_webhook

WEBHOOK_URL = "https://example.com/hubspot"  # as configured in your HubSpot app

app = FastAPI()


@app.post("/hubspot")
async def hubspot(request: Request) -> Response:
    try:
        events = read_webhook(
            os.environ["HUBSPOT_CLIENT_SECRET"],
            url=WEBHOOK_URL,
            headers=request.headers,
            body=await request.body(),
        )
    except InvalidSignatureError:
        return Response(status_code=401)
    for event in events:
        print(event.type, event.object_type, event.object_id)
    return Response(status_code=204)
```

- The secret is the **client secret of your app**, not an access token.
- `url` is the address that HubSpot called, with its query string if it has one. Behind a proxy, the URL that your framework sees often differs, for example with `http` instead of `https`: prefer the one from your configuration.
- `body` is the body as received, in `bytes`. JSON that was parsed then written again has another signature.
- `read_webhook` raises `InvalidSignatureError` if the request was not signed by HubSpot, or was signed more than 5 minutes ago. Keep the clock of your server synchronized.

## Use an event

| Attribute | Content |
| --- | --- |
| `type` | `object.creation`, `object.propertyChange`… or `contact.creation` in the older format |
| `object_type`, `object_id` | the record. The type is an ID such as `0-1`, or a name such as `contact` in the older format |
| `property_name`, `property_value` | for property changes. The value is text, empty if the property was cleared |
| `account_id`, `app_id` | where it happened, and for which app |
| `occurred_at` | when it happened |
| `id`, `attempt` | ID of the event, and number of earlier deliveries |
| `raw` | the event as HubSpot sent it, with the fields that only exist for some types |

Association events have no `object_id`. Their records are in `raw`: `fromObjectId`, `toObjectId`, and `associationRemoved` to know if they were linked or unlinked. Merges have `primaryObjectId`, `mergedObjectIds` and `newObjectId`.

An event says what changed, not what the record contains. Read the record to get its current state:

```python
from hubwise import Client, Contact, WebhookEvent


def process(hs: Client, event: WebhookEvent) -> None:
    if event.type == "object.propertyChange" and event.object_type == "0-1" and event.object_id:
        contact = hs.objects(Contact).get(event.object_id)
```

## What HubSpot does not guarantee

- **Speed matters.** HubSpot waits 5 seconds for your answer. Put the events in a queue, answer, then process them.
- **Events may arrive twice**, and their ID is not always unique. Make sure that processing an event again is harmless.
- **Events may arrive in another order.** Compare `occurred_at`, or read the record again.
- **Failed deliveries are sent again**, up to 10 times over 24 hours, whatever the error code of your answer.

## Other signed requests

HubSpot signs other requests in the same way, with the `X-HubSpot-Signature-v3` header. `verify_request` only checks the signature, and accepts any method:

```python
from hubwise import verify_request

verify_request(client_secret, method="GET", url=url, headers=headers, body=b"")
```

It raises `InvalidSignatureError` if the request must be refused. The older signatures, v1 and v2, are not supported: they do not protect against requests that are recorded and sent again.
