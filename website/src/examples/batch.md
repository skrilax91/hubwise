```python
leads = hs.objects(Lead)
result = leads.upsert_many(
    [
        Lead(email="jane@example.com", score=80),
        Lead(email="joe@example.com", score=35),
    ],
    key=Lead.email,
)
for failure in result.failed:
    print(failure.message, failure.inputs)
```

```json title="What HubSpot receives"
POST /crm/objects/2026-09/contacts/batch/upsert

{
  "inputs": [
    {
      "id": "jane@example.com",
      "idProperty": "email",
      "properties": {
        "email": "jane@example.com",
        "lead_score": "80"
      },
      "objectWriteTraceId": "42a497e5…"
    },
    …
  ]
}
```
